#!/usr/bin/env python3
"""Judge one round or all rounds against docs/project/round-lifecycle.md.

One line per round. Exit 0 is consistent or not-yet, 1 is inconsistent or
nonconforming, 2 is unknown, 3 is a broken tool. Several rounds use that
order, not the numeric maximum.
"""

import argparse
from datetime import date
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

LEGAL = ("待开发", "开发中", "待审查", "挂起", "通过")
LEGACY = ("返工", "已提交", "执行中")
LIFE = {"领取", "交付", "闭合", "挂起", "终审", "补注", "轮通过", "轮闭合", "轮挂起"}
ABSENT = {"pre-evidence-institution", "artifact-volatile", "deliberately-kept-out"}
TIME_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2})(?::\d{2})?)?(?: ?(?:\+|-)\d{2}:?\d{2})?$"
)
SUSPEND_RE = re.compile(
    r"挂起原因=(?P<reason>[^；;]+)"
    r"[；;]\s*恢复条件=(?P<resume>[^；;]+)"
    r"[；;]\s*挂起起始=(?P<start>\S+)"
)
ROUND_RE = re.compile(r"R(\d+)-(\d{4}-\d{2}-\d{2})-(.+)")
SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b")


def fail(message):
    print("AUDITOR-ERROR %s" % message)
    return 3


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cells(line):
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def is_separator(row):
    return bool(row) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in row)


def pipe_rows(text):
    lines = text.splitlines()
    rows = []
    index = 0
    while index < len(lines):
        if not lines[index].strip().startswith("|"):
            index += 1
            continue
        block = []
        while index < len(lines) and lines[index].strip().startswith("|"):
            block.append((index + 1, cells(lines[index])))
            index += 1
        if len(block) < 2 or not is_separator(block[1][1]):
            continue
        header = block[0][1]
        if len(header) < 6 or header[2] != "动作":
            continue
        width = len(header)
        for line_no, row in block[2:]:
            if len(row) != width or len(row) < 5:
                continue
            rows.append({
                "line": line_no,
                "time": row[0],
                "role": row[1],
                "action": row[2],
                "result": row[4],
                "pointer": row[5] if len(row) > 5 else "",
            })
    return rows


def parse_index(path):
    rows = {}
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip().startswith("|"):
            continue
        row = cells(line)
        if len(row) != 4 or not re.fullmatch(r"R\d+", row[0]):
            continue
        rows[row[0]] = {"status": row[3], "line": line_no}
    return rows


def directories(collab):
    found = {}
    if not collab.is_dir():
        return found
    for entry in collab.iterdir():
        match = ROUND_RE.fullmatch(entry.name)
        if entry.is_dir() and match:
            found["R" + match.group(1)] = entry
    return found


def load_tsv(path, key):
    if not path.is_file():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        return {}
    header = lines[0].split("\t")
    if key not in header:
        return {}
    records = {}
    for line in lines[1:]:
        if not line.strip():
            continue
        values = line.split("\t")
        row = {name: values[i] if i < len(values) else "" for i, name in enumerate(header)}
        records[row[key]] = row
    return records


def time_ok(value):
    match = TIME_RE.fullmatch(value)
    if not match:
        return False
    try:
        date.fromisoformat(match.group(1))
    except ValueError:
        return False
    return True


def last_life(rows):
    life = [row for row in rows if row["action"] in LIFE]
    return life[-1] if life else None


def is_passed(rows, status):
    """v2 round pass: 轮通过 / 轮闭合, or a 补注 that says 轮通过.

    A historical 闭合 counts only when INDEX is already 通过. 终审 and 收档
    never close a round.
    """
    for row in rows:
        action = row["action"]
        result = row["result"]
        if action in {"轮通过", "轮闭合"}:
            return True
        if action == "补注" and "轮通过" in result:
            return True
        if action == "闭合" and status == "通过":
            return True
    return False


def has_dsh_close(rows):
    return any(
        row["role"] == "dsh" and (
            row["action"] in {"轮通过", "轮闭合", "闭合"}
            or (row["action"] == "补注" and "轮通过" in row["result"])
        )
        for row in rows
    )


def suspend_gaps(rows):
    found = [row for row in rows if row["action"] == "挂起"]
    if not found:
        return ["suspend-fields"]
    match = SUSPEND_RE.search(found[-1]["result"])
    if not match:
        return ["suspend-fields"]
    gaps = []
    if not match.group("reason").strip():
        gaps.append("suspend-reason")
    if not match.group("resume").strip():
        gaps.append("suspend-resume")
    if not time_ok(match.group("start")):
        gaps.append("suspend-start")
    return gaps


def manifest_rounds(path):
    if not path.is_file():
        return {}
    document = json.loads(path.read_text(encoding="utf-8"))
    return {item["id"]: item.get("files", []) for item in document.get("rounds", [])}


def file_problem(root, item):
    path = root / item["path"]
    if not path.is_file():
        return "missing", item["path"]
    if path.stat().st_size != item.get("bytes"):
        return "bytes", item["path"]
    suffix = path.suffix.lower().lstrip(".") or "none"
    if suffix != item.get("type"):
        return "type", item["path"]
    claimed = item.get("sha256")
    if claimed and sha256_file(path) != claimed:
        return "sha256", item["path"]
    absent = item.get("absent")
    if absent is not None and absent not in ABSENT:
        return "absent", item["path"]
    return None


def commit_reachable(root, sha):
    try:
        kind = subprocess.run(
            ["git", "-C", str(root), "cat-file", "-t", sha],
            check=False, capture_output=True, text=True,
        )
    except OSError as exc:
        raise RuntimeError(str(exc))
    if kind.returncode != 0 or kind.stdout.strip() != "commit":
        return None
    ancestor = subprocess.run(
        ["git", "-C", str(root), "merge-base", "--is-ancestor", sha, "HEAD"],
        check=False, capture_output=True, text=True,
    )
    return ancestor.returncode == 0


def archive_ok(root, row, ledger_rows):
    sha = (row or {}).get("archive_commit", "").strip()
    if not sha:
        for item in reversed(ledger_rows):
            if item["action"] not in LIFE:
                continue
            found = SHA_RE.findall(item["pointer"] + " " + item["result"])
            sha = found[0] if found else ""
            break
    if not sha:
        return "missing"
    reached = commit_reachable(root, sha)
    if reached is None:
        return "missing"
    return "ok" if reached else "unreachable"


def emit(label, rid, **fields):
    body = " ".join("%s=%s" % (key, value) for key, value in fields.items() if value is not None)
    print(("ROUND-%s %s %s" % (label, rid, body)).rstrip())


def ruling_for(rulings, rid, reason):
    row = rulings.get(rid)
    if not row or row.get("reason") != reason:
        return "待裁定"
    status = row.get("status", "")
    correction = row.get("correction", "").strip()
    if status == "已裁定" and correction and correction != "-":
        return "已裁定"
    return "待裁定"


def ruled_absent(rulings, rid):
    row = rulings.get(rid)
    if not row or row.get("reason") != "pre-evidence-institution":
        return False
    return ruling_for(rulings, rid, "pre-evidence-institution") == "已裁定"


def judge(root, rid, index_row, directory, manifest, records, rulings):
    status = index_row["status"] if index_row else None
    index_line = index_row["line"] if index_row else None
    report = directory / "report.md" if directory else None
    rows = []
    if report and report.is_file():
        rows = pipe_rows(report.read_text(encoding="utf-8"))
    last = last_life(rows)
    state = "bad-time" if last and not time_ok(last["time"]) else "open"
    listed = manifest.get(rid, [])
    if listed:
        problem = None
        for item in listed:
            problem = file_problem(root, item)
            if problem:
                break
        if problem:
            kind, path = problem
            emit("INCONSISTENT", rid, source="evidence", path=path, check=kind, line=index_line)
            return "inconsistent"

    if status in LEGACY:
        reason = "legacy-index-status"
        emit("NONCONFORMING", rid, reason=reason, ruling=ruling_for(rulings, rid, reason),
             source="index", line=index_line)
        return "nonconforming"
    if status not in LEGAL:
        emit("UNKNOWN", rid, source="index", line=index_line)
        return "unknown"
    if state == "bad-time":
        emit("UNKNOWN", rid, source="ledger-row", line=last["line"])
        return "unknown"
    if status == "通过" and not records.get(rid) and ruled_absent(rulings, rid):
        emit("EXEMPT", rid, reason="pre-evidence-institution", ruling="已裁定",
             source="evidence", line=last["line"] if last else index_line)
        return "exempt"

    closed = is_passed(rows, status)
    if closed and status != "通过":
        emit("INCONSISTENT", rid, source="index", status=status, line=last["line"])
        return "inconsistent"
    if not closed and status == "通过" and last is None:
        emit("UNKNOWN", rid, source="ledger-terminal", line=index_line)
        return "unknown"
    if not closed and status == "通过":
        emit("INCONSISTENT", rid, source="ledger-terminal", line=last["line"])
        return "inconsistent"
    if not closed and status == "挂起":
        gaps = suspend_gaps(rows)
        if gaps:
            suspend_line = next((row["line"] for row in reversed(rows) if row["action"] == "挂起"), index_line)
            emit("UNKNOWN", rid, source=gaps[0], line=suspend_line)
            return "unknown"
        emit("NOT-YET", rid, source="suspend-fields", line=index_line)
        return "not-yet"
    if not closed and status == "待开发":
        if directory and (directory / "request.md").is_file():
            emit("NOT-YET", rid, source="request", line=index_line)
            return "not-yet"
        emit("UNKNOWN", rid, source="request", line=index_line)
        return "unknown"
    if not closed and status == "开发中":
        if any(row["action"] in {"领取", "交付"} for row in rows):
            emit("NOT-YET", rid, source="ledger-row", line=index_line)
            return "not-yet"
        emit("UNKNOWN", rid, source="ledger-row", line=index_line)
        return "unknown"
    if not closed and status == "待审查":
        if any(row["action"] == "交付" for row in rows):
            emit("NOT-YET", rid, source="ledger-row", line=index_line)
            return "not-yet"
        emit("UNKNOWN", rid, source="ledger-row", line=index_line)
        return "unknown"

    record = records.get(rid)
    if not record:
        reason = "pre-evidence-institution"
        emit("NONCONFORMING", rid, reason=reason, ruling=ruling_for(rulings, rid, reason),
             source="evidence", line=last["line"] if last else index_line)
        return "nonconforming"
    if not has_dsh_close(rows):
        emit("INCONSISTENT", rid, source="dsh-close", line=last["line"])
        return "inconsistent"
    try:
        archive = archive_ok(root, record, rows)
    except RuntimeError as exc:
        raise RuntimeError(exc)
    if archive == "missing":
        emit("UNKNOWN", rid, source="archive-commit", line=last["line"])
        return "unknown"
    if archive == "unreachable":
        emit("INCONSISTENT", rid, source="archive-commit", line=last["line"])
        return "inconsistent"
    emit("CONSISTENT", rid, source="archive-commit", line=last["line"])
    return "consistent"


def universe(root):
    collab = root / "collab"
    index_path = collab / "INDEX.md"
    records = load_tsv(root / "docs/project/round-records.tsv", "round_id")
    if not collab.exists() and not records:
        return None, {}, {}, records
    index = parse_index(index_path) if index_path.is_file() else {}
    dirs = directories(collab) if collab.is_dir() else {}
    ids = set(index) | set(dirs) | set(records)
    return ids, index, dirs, records


def process_rc(results):
    if any(item == "inconsistent" or item == "nonconforming" for item in results):
        return 1
    if any(item == "unknown" for item in results):
        return 2
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check",))
    parser.add_argument("round_id", nargs="?")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--root", default=".")
    args = parser.parse_args(argv)
    if args.all == bool(args.round_id):
        return fail("pass --all or one round id")
    root = Path(args.root).resolve()
    try:
        ids, index, dirs, records = universe(root)
        manifest = manifest_rounds(root / "docs/project/rounds/rounds-manifest.json")
        rulings = load_tsv(root / "docs/project/round-lifecycle-rulings.tsv", "round_id")
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError) as exc:
        return fail(str(exc))
    if ids is None:
        print("rounds=0 source=collab-absent")
        return 0
    wanted = sorted(ids, key=lambda item: int(item[1:])) if args.all else [args.round_id]
    if not args.all and not re.fullmatch(r"R\d+", args.round_id):
        return fail("round id must look like R74")
    results = []
    try:
        for rid in wanted:
            results.append(judge(
                root, rid, index.get(rid), dirs.get(rid), manifest, records, rulings,
            ))
    except RuntimeError as exc:
        return fail(str(exc))
    if args.all:
        print("evidence_missing=%d" % results.count("exempt"))
    return process_rc(results)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
