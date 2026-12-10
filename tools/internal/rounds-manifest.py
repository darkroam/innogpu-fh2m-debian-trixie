#!/usr/bin/env python3
"""Generate the public round manifest from local collab ledgers.

Human authority: docs/project/round-lifecycle.md. This tool only records
paths, hashes, timestamps and facts derived from the ledger. It does not
copy ledger prose. Files under collab/ are private: the manifest stores a
structural summary (relative path, size, type) and never a content hash.

Usage: python3 tools/internal/rounds-manifest.py gen [--root DIR] [--out PATH]
Exit status: 0 = wrote the manifest, 3 = usage or unreadable input.
"""

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

SCHEMA = "rounds-manifest/2"
SHORT_PRIVATE = 4096
ABSENT = (
    "pre-evidence-institution",
    "artifact-volatile",
    "deliberately-kept-out",
)
TIME_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})"
    r"(?:[ T](\d{2}:\d{2})(?::\d{2})?)?"
    r"(?: ?(?:\+|-)\d{2}:?\d{2})?$"
)
SUSPEND_RE = re.compile(
    r"挂起原因=(?P<reason>[^；;]+)"
    r"[；;]\s*恢复条件=(?P<resume>[^；;]+)"
    r"[；;]\s*挂起起始=(?P<start>\S+)"
)
ROUND_RE = re.compile(r"R(\d+)-(\d{4}-\d{2}-\d{2})-(.+)")


def fail(message):
    print("AUDITOR-ERROR %s" % message, file=sys.stderr)
    return 3


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_type(path):
    suffix = path.suffix.lower().lstrip(".")
    return suffix or "none"


def structural(root, path):
    rel = path.relative_to(root).as_posix()
    return {
        "path": rel,
        "bytes": path.stat().st_size,
        "type": file_type(path),
    }


def cells(line):
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def is_separator(row):
    return bool(row) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in row)


def ledger_rows(text):
    """Return data rows of the first pipe table, or [] when there is none."""
    table = []
    for line in text.splitlines():
        if line.strip().startswith("|"):
            table.append(cells(line))
        elif table:
            break
    if len(table) < 2 or not is_separator(table[1]):
        return []
    width = len(table[0])
    return [row for row in table[2:] if len(row) == width]


def normalize_time(value):
    match = TIME_RE.fullmatch(value.strip())
    if not match:
        return None
    return match.group(1) if not match.group(2) else "%sT%s" % match.groups()


def coverage_entry(path, private):
    """Assertion (a): hash a non-private file. Assertion (b): private files
    are absent as content, with an explicit reason from the closed list."""
    if private or "collab/" in Path(path).as_posix().split("/"):
        return {
            "coverage": "absent",
            "absent": "deliberately-kept-out",
            "sha256": None,
        }
    return {"coverage": "sha256", "absent": None, "sha256": sha256_file(Path(path))}


def suspend_facts(rows):
    found = None
    for row in rows:
        if len(row) < 5 or row[2] != "挂起":
            continue
        match = SUSPEND_RE.search(row[4])
        found = {
            "present": bool(match),
            "reason": bool(match and match.group("reason").strip()),
            "resume": bool(match and match.group("resume").strip()),
            "start": normalize_time(match.group("start")) if match else None,
        }
    return found


def close_facts(rows):
    terminal = None
    dsh_close = False
    for row in rows:
        if len(row) < 5:
            continue
        action, role, result = row[2], row[1], row[4]
        if action in {"领取", "交付", "闭合", "挂起", "补注", "轮通过", "轮闭合", "轮挂起"}:
            terminal = action
        if action == "补注" and "轮通过" in result:
            terminal = "轮通过"
        if role == "dsh" and action in {"终审", "闭合"} and "收档" in result:
            dsh_close = True
        if role == "dsh" and action == "补注" and "轮通过" in result:
            dsh_close = True
        if role == "dsh" and action == "闭合" and "收档" in result:
            terminal = "闭合"
    return terminal, dsh_close


def evidence_files(root):
    """Non-private evidence already recorded under docs/project/rounds/.

    The generator does not invent evidence. It only hashes files that are
    already there, and skips the manifest it is about to write.
    """
    folder = root / "docs" / "project" / "rounds"
    if not folder.is_dir():
        return []
    files = []
    for path in sorted(item for item in folder.iterdir() if item.is_file()):
        if path.name == "rounds-manifest.json":
            continue
        entry = structural(root, path)
        entry.update(coverage_entry(path, private=False))
        files.append(entry)
    return files


def round_record(root, collab, directory):
    match = ROUND_RE.fullmatch(directory.name)
    if not match:
        return None
    report = directory / "report.md"
    rows = ledger_rows(report.read_text(encoding="utf-8")) if report.is_file() else []
    terminal, dsh_close = close_facts(rows)
    files = []
    for path in sorted(item for item in directory.iterdir() if item.is_file()):
        # STATUS.md 不是证据、不参与判定、check 不读它。
        if path.name == "STATUS.md":
            continue
        entry = structural(root, path)
        entry.update(coverage_entry(path, private=True))
        if path.stat().st_size <= SHORT_PRIVATE:
            entry["private_class"] = "short"
        else:
            entry["private_class"] = "long"
        files.append(entry)
    timestamps = []
    for row in rows:
        if row and row[0]:
            normalized = normalize_time(row[0])
            if normalized:
                timestamps.append(normalized)
    return {
        "id": "R" + match.group(1),
        "date": match.group(2),
        "topic": match.group(3),
        "ledger_terminal": terminal,
        "dsh_close": dsh_close,
        "suspend": suspend_facts(rows),
        "timestamps": timestamps,
        "files": files,
    }


def auditor():
    cached = getattr(auditor, "mod", None)
    if cached is not None:
        return cached
    path = Path(__file__).with_name("audit-rounds.py")
    spec = importlib.util.spec_from_file_location("audit_rounds_for_manifest", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    auditor.mod = mod
    return mod


def stamp_or_none(mod, row):
    if not row or not mod.parse_stamp(row["time"]):
        return None
    return row["time"]


def attach_snapshot(root, directory, record, index, records, rulings):
    """Snapshot collab facts. judge comes from audit-rounds.judge_label only."""
    mod = auditor()
    rid = record["id"]
    index_row = index.get(rid)
    report = directory / "report.md"
    rows = mod.pipe_rows(report.read_text(encoding="utf-8")) if report.is_file() else []
    classes = [mod.verdict_class(row["result"]) for row in rows]
    builds = [row for row in rows if mod.is_build_row(row)]
    archives = [row for row in rows if mod.is_archive_row(row)]
    status = index_row["status"] if index_row else None
    record.update({
        "status": status,
        "closed": bool(status == "通过" and mod.is_passed(rows, status)),
        "rework_hits": sum(item in {"hit", "substantive"} for item in classes),
        "rework_substantive": sum(item == "substantive" for item in classes),
        "rework_p3": sum(item == "p3" for item in classes),
        "has_build_row": bool(builds),
        "has_archive_row": bool(archives),
        "judge": mod.judge_label(
            root, rid, index_row, directory, {rid: record["files"]}, records, rulings,
        ),
        "build_time": stamp_or_none(mod, builds[0] if builds else None),
        "archive_time": stamp_or_none(mod, archives[-1] if archives else None),
    })


def build(root):
    collab = root / "collab"
    present = collab.is_dir() and not collab.is_symlink()
    rounds = []
    if present:
        mod = auditor()
        index = mod.parse_index(collab / "INDEX.md") if (collab / "INDEX.md").is_file() else {}
        records = mod.load_tsv(root / "docs/project/round-records.tsv", "round_id")
        rulings = mod.load_tsv(root / "docs/project/round-lifecycle-rulings.tsv", "round_id")
        for entry in sorted(collab.iterdir(), key=lambda item: item.name):
            if entry.is_dir() and not entry.is_symlink():
                record = round_record(root, collab, entry)
                if record:
                    attach_snapshot(root, entry, record, index, records, rulings)
                    rounds.append(record)
    return {
        "schema": SCHEMA,
        "source": "collab" if rounds or present else "collab-absent",
        "evidence": evidence_files(root),
        "rounds": rounds,
    }


def render(document):
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("gen",))
    parser.add_argument("--root", default=".")
    parser.add_argument("--out", default="docs/project/rounds/rounds-manifest.json")
    parser.add_argument("--stdout", action="store_true")
    parser.add_argument("--timestamp", default=None, help="UTC timestamp to record; omit for a stable manifest")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        document = build(root)
        if args.timestamp:
            document["generated_at"] = args.timestamp
        text = render(document)
    except (OSError, UnicodeError, RuntimeError) as exc:
        return fail(str(exc))
    if args.stdout:
        sys.stdout.write(text)
        return 0
    out = Path(args.out)
    if not out.is_absolute():
        out = root / out
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    except OSError as exc:
        return fail(str(exc))
    shown = out.relative_to(root) if out.is_relative_to(root) else Path(args.out)
    print("rounds=%d source=%s out=%s" % (len(document["rounds"]), document["source"], shown.as_posix()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
