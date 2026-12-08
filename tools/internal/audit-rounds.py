#!/usr/bin/env python3
"""Judge one round or all rounds against docs/project/round-lifecycle.md.

One line per round. Exit 0 is consistent or not-yet, 1 is inconsistent or
nonconforming, 2 is unknown, 3 is a broken tool. Several rounds use that
order, not the numeric maximum.

verify-commit rehashes claims in the manifest at a commit. A matching hash
is not proof the bytes are true. The trust root is the committer.
report reads one commit manifest, records and rulings. It does not read collab.
"""

import argparse
from datetime import date
import hashlib
import io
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
                "files": row[3],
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


def load_tsv_text(text, key):
    lines = text.splitlines() if text else []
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


def load_tsv(path, key):
    if not path.is_file():
        return {}
    return load_tsv_text(path.read_text(encoding="utf-8"), key)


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
        suspend_line = next((row["line"] for row in reversed(rows) if row["action"] == "挂起"), None)
        if gaps:
            emit("UNKNOWN", rid, source=gaps[0], line=suspend_line if suspend_line else index_line,
                 field_line=suspend_line)
            return "unknown"
        emit("NOT-YET", rid, source="suspend-fields", line=index_line, field_line=suspend_line)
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
    # Vacuous truth guard: a closed round with a record must carry at least
    # one evidence item (or an allowed absent word). An empty list is "not
    # checked", never "all passed".
    if not listed:
        emit("UNKNOWN", rid, reason="no-evidence-items", source="evidence",
             line=last["line"] if last else index_line)
        return "unknown"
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


MANIFEST_REL = "docs/project/rounds/rounds-manifest.json"
SCHEMA = "rounds-manifest/2"
SHA_CLAIM = re.compile(r"^[0-9a-f]{64}$")
HONEST = "证据本体不在本地、内容不可核对"


def git_cmd(root, args, text=False):
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            check=False, capture_output=True, text=text,
        )
    except OSError as exc:
        raise RuntimeError(str(exc))


def resolve_commit(root, target):
    rev = target
    round_id = None
    if re.fullmatch(r"R\d+", target):
        round_id = target
        records = load_tsv(root / "docs/project/round-records.tsv", "round_id")
        recorded = (records.get(target) or {}).get("archive_commit", "").strip()
        rev = recorded or "HEAD"
    proc = git_cmd(root, ["rev-parse", "--verify", "%s^{commit}" % rev], text=True)
    if proc.returncode != 0:
        return None, round_id
    return proc.stdout.strip(), round_id


def load_commit_manifest(root, commit):
    proc = git_cmd(root, ["show", "%s:%s" % (commit, MANIFEST_REL)])
    if proc.returncode != 0:
        raise RuntimeError("manifest missing at %s" % commit)
    return json.loads(proc.stdout.decode("utf-8"))


def blob_at(root, commit, path):
    proc = git_cmd(root, ["show", "%s:%s" % (commit, path)])
    if proc.returncode != 0:
        return None
    return proc.stdout


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def iter_files(document, round_id):
    if not isinstance(document, dict):
        return
    if round_id is None:
        evidence = document.get("evidence") or []
        if isinstance(evidence, list):
            for item in evidence:
                yield item
    rounds = document.get("rounds") or []
    if not isinstance(rounds, list):
        return
    for item in rounds:
        if not isinstance(item, dict):
            continue
        if round_id and item.get("id") != round_id:
            continue
        files = item.get("files") or []
        if isinstance(files, list):
            for entry in files:
                yield entry


JUDGE_LABELS = {"consistent", "inconsistent", "unknown", "not-yet", "exempt", "nonconforming"}
SNAPSHOT_BOOLS = ("closed", "has_build_row", "has_archive_row")
SNAPSHOT_INTS = ("rework_hits", "rework_substantive", "rework_p3")


def snapshot_problems(item):
    if not isinstance(item, dict):
        return [("manifest", "round")]
    rid = item.get("id") if isinstance(item.get("id"), str) else "manifest"
    problems = []
    if "status" not in item or (item.get("status") is not None and not isinstance(item.get("status"), str)):
        problems.append((rid, "status"))
    if item.get("judge") not in JUDGE_LABELS:
        problems.append((rid, "judge"))
    for key in SNAPSHOT_BOOLS:
        if type(item.get(key)) is not bool:
            problems.append((rid, key))
    for key in SNAPSHOT_INTS:
        value = item.get(key)
        if type(value) is not int or value < 0:
            problems.append((rid, key))
    for key in ("build_time", "archive_time"):
        if key not in item:
            problems.append((rid, key))
            continue
        value = item.get(key)
        if value is not None and (not isinstance(value, str) or not TIME_RE.fullmatch(value)):
            problems.append((rid, key))
    return problems


def structure_problems(document, round_id):
    """Return (problems, schema_state).

    schema_state: "ok" (v2, full checks), "degraded" (v1, run the
    v1-applicable subset), or "unknown:<version>" (anything else).
    """
    if not isinstance(document, dict):
        return [("manifest", "schema")], "unknown"
    version = document.get("schema")
    if version == SCHEMA:
        state = "ok"
    elif version == "rounds-manifest/1":
        state = "degraded"
    elif not isinstance(version, str) or not version:
        return [("manifest", "schema")], "unknown"
    else:
        return [("manifest", "schema")], "unknown:%s" % version
    rounds = document.get("rounds")
    if not isinstance(rounds, list):
        return [("manifest", "rounds")], state
    if round_id and not any(isinstance(item, dict) and item.get("id") == round_id for item in rounds):
        return [(round_id, "missing-round")], state
    problems = []
    for item in rounds:
        if round_id and (not isinstance(item, dict) or item.get("id") != round_id):
            continue
        # v2-only per-round snapshot fields; v1 manifests predate them.
        if state == "ok":
            problems.extend(snapshot_problems(item))
    seen = set()
    for entry in iter_files(document, round_id):
        if not isinstance(entry, dict):
            problems.append(("manifest", "entry"))
            continue
        path = entry.get("path")
        if not isinstance(path, str) or not path or path.startswith("/") or ".." in path.split("/"):
            problems.append((str(path or "manifest"), "path"))
            continue
        if path in seen:
            problems.append((path, "duplicate"))
        seen.add(path)
        if type(entry.get("bytes")) is not int or entry.get("bytes") < 0:
            problems.append((path, "bytes"))
        if not isinstance(entry.get("type"), str) or not entry.get("type"):
            problems.append((path, "type"))
        coverage = entry.get("coverage")
        claimed = entry.get("sha256")
        absent = entry.get("absent")
        private = path == "collab" or path.startswith("collab/")
        if private and claimed:
            problems.append((path, "private-hash"))
        if coverage == "sha256":
            if not isinstance(claimed, str) or not SHA_CLAIM.fullmatch(claimed) or absent is not None:
                problems.append((path, "sha256"))
        elif coverage == "absent":
            if absent not in ABSENT or claimed is not None:
                problems.append((path, "absent"))
        elif coverage is None and claimed:
            if not isinstance(claimed, str) or not SHA_CLAIM.fullmatch(claimed):
                problems.append((path, "sha256"))
        elif coverage is not None:
            problems.append((path, "coverage"))
    return problems, state


def hash_mismatches(entries, read_blob):
    mismatches = []
    hashed = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        claimed = entry.get("sha256")
        if not isinstance(claimed, str) or not claimed:
            continue
        path = entry.get("path") or "manifest"
        hashed += 1
        blob = read_blob(path)
        measured = sha256_bytes(blob) if blob is not None else "absent"
        if measured != claimed:
            mismatches.append((path, claimed, measured))
    return hashed, mismatches


def worktree_hash_rc(root):
    path = root / MANIFEST_REL
    if not (root / "collab").is_dir() or not path.is_file():
        return 0
    document = json.loads(path.read_text(encoding="utf-8"))

    def read_blob(rel):
        live = root / rel
        if not live.is_file():
            return None
        return live.read_bytes()

    _hashed, mismatches = hash_mismatches(iter_files(document, None), read_blob)
    for item_path, claimed, measured in mismatches:
        print("HASH-MISMATCH path=%s claimed=%s measured=%s" % (item_path, claimed, measured))
    return 1 if mismatches else 0


def verify_commit(root, target):
    local = (root / "collab").is_dir()
    try:
        commit, round_id = resolve_commit(root, target)
        if not commit:
            return fail("commit not found: %s" % target)
        document = load_commit_manifest(root, commit)
    except (RuntimeError, UnicodeError, json.JSONDecodeError) as exc:
        return fail(str(exc))
    if not local:
        print("verify-commit mode=degraded commit=%s" % commit)
        print(HONEST)
        problems, schema_state = structure_problems(document, round_id)
        if schema_state.startswith("unknown"):
            print("manifest_schema=unknown version=%s" % schema_state.split(":", 1)[-1])
            return 2
        if schema_state == "degraded":
            print("degraded schema=1")
            print("degraded_note=v1 predates per-round snapshot fields; structure checks that do not need them still run, snapshot checks are skipped")
        for item_path, check in problems:
            print("manifest_structure=FAIL path=%s check=%s" % (item_path, check))
        print("manifest_structure=PASS" if not problems else "manifest_structure=FAIL")
        # Existence for entries a clone can check: tracked paths via the
        # commit tree; collab/ is private and counts as skipped, never as
        # silently verified.
        checked = 0
        skipped = 0
        missing = []
        for entry in iter_files(document, round_id):
            if not isinstance(entry, dict):
                continue
            path = entry.get("path") or "manifest"
            if path == "collab" or path.startswith("collab/"):
                skipped += 1
                continue
            if blob_at(root, commit, path) is not None:
                checked += 1
            else:
                missing.append(path)
        for path in missing:
            print("EVIDENCE-MISSING path=%s" % path)
        print("checked=%d skipped=%d scope=%s" % (checked, skipped, round_id or "all"))
        print("content_verified=no")
        return 1 if (problems or missing) else 0
    problems, schema_state = structure_problems(document, round_id)
    if schema_state.startswith("unknown"):
        print("manifest_schema=unknown version=%s" % schema_state.split(":", 1)[-1])
        return 2
    if schema_state == "degraded":
        print("degraded schema=1")
        print("degraded_note=v1 predates per-round snapshot fields; structure checks that do not need them still run, snapshot checks are skipped")
    if problems:
        for item_path, check in problems:
            print("manifest_structure=FAIL path=%s check=%s" % (item_path, check))
        return 1

    def read_blob(rel):
        blob = blob_at(root, commit, rel)
        if blob is not None:
            return blob
        live = root / rel
        if rel.startswith("collab/") and live.is_file():
            return live.read_bytes()
        return None

    entries = list(iter_files(document, round_id))
    try:
        hashed, mismatches = hash_mismatches(entries, read_blob)
    except (OSError, RuntimeError) as exc:
        return fail(str(exc))
    # Existence check for entries without a content hash: a recorded path
    # must resolve to a real file (commit blob, or the live work area for
    # collab/). Zero checked items must never mean "all passed".
    checked = hashed
    missing = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("sha256"):
            continue  # already hash-checked above
        path = entry.get("path") or "manifest"
        if read_blob(path) is None:
            missing.append(path)
        else:
            checked += 1
    print("verify-commit mode=local commit=%s hashed=%d checked=%d skipped=0 mismatches=%d missing=%d scope=%s" % (
        commit, hashed, checked, len(mismatches), len(missing), round_id or "all"))
    for item_path, claimed, measured in mismatches:
        print("HASH-MISMATCH path=%s claimed=%s measured=%s" % (item_path, claimed, measured))
    for path in missing:
        print("EVIDENCE-MISSING path=%s" % path)
    return 1 if (mismatches or missing) else 0


VERDICT_WORDS = ("发回修正", "需修改", "有条件通过", "返工", "未通过", "不通过")
# shortcut: P1/P2/P3 are substrings, so P10 would count as P1; upgrade if a ledger uses those tokens.


def verdict_class(result):
    if not any(word in result for word in VERDICT_WORDS):
        return None
    if "P3" in result and "P1" not in result and "P2" not in result and "有条件通过" not in result:
        return "p3"
    if "P1" in result or "P2" in result or "有条件通过" in result:
        return "substantive"
    return "hit"


def is_build_row(row):
    return row["action"] == "建轮" or "建轮" in row["files"] or "建轮" in row["result"]


def is_archive_row(row):
    return row["action"] == "终审" and ("收档" in row["files"] or "收档" in row["result"])


def parse_stamp(value):
    # shortcut: timezone suffix is ignored; upgrade if a ledger mixes zones.
    match = TIME_RE.fullmatch(value.strip())
    if not match:
        return None
    try:
        day = date.fromisoformat(match.group(1))
    except ValueError:
        return None
    return day, match.group(2)


def minute_span(start, end):
    if not start[1] or not end[1]:
        return None
    days = (end[0] - start[0]).days
    start_h, start_m = (int(part) for part in start[1].split(":"))
    end_h, end_m = (int(part) for part in end[1].split(":"))
    return days * 1440 + (end_h * 60 + end_m) - (start_h * 60 + start_m)


def duration_bucket(days):
    if days < 0:
        return "negative"
    if days <= 1:
        return str(days)
    if days <= 7:
        return "2-7"
    if days <= 30:
        return "8-30"
    return "31+"


def judge_label(root, rid, index_row, directory, manifest, records, rulings):
    saved = sys.stdout
    sys.stdout = io.StringIO()
    try:
        return judge(root, rid, index_row, directory, manifest, records, rulings)
    finally:
        sys.stdout = saved


def head_commit(root):
    proc = git_cmd(root, ["rev-parse", "HEAD"], text=True)
    if proc.returncode != 0:
        return "missing"
    return proc.stdout.strip() or "missing"


def hashed_claims_document(document):
    return sum(
        1 for entry in iter_files(document, None)
        if isinstance(entry, dict) and entry.get("sha256")
    )


def commit_text(root, commit, rel):
    blob = blob_at(root, commit, rel)
    if blob is None:
        return None
    return blob.decode("utf-8")


def resolve_report_commit(root, rev):
    proc = git_cmd(root, ["rev-parse", "--verify", "%s^{commit}" % rev], text=True)
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def span_from_snapshot(item):
    start = parse_stamp(item["build_time"]) if item.get("build_time") else None
    end = parse_stamp(item["archive_time"]) if item.get("archive_time") else None
    if not item.get("has_build_row"):
        reason = "no-build-row"
    elif not item.get("has_archive_row"):
        reason = "no-archive-row"
    elif start is None:
        reason = "bad-start"
    elif end is None:
        reason = "bad-end"
    else:
        reason = "ok"
    days = "missing"
    minutes = "missing"
    resolution = "missing"
    if reason == "ok":
        days = (end[0] - start[0]).days
        clock = minute_span(start, end)
        minutes = "missing" if clock is None else clock
        resolution = "minute" if clock is not None else "day"
    return days, minutes, resolution, reason


def report_header(commit, document, records, rulings):
    hashed = hashed_claims_document(document)
    print("predicate=v2")
    print("verdict_table=v1")
    print("generator_commit=%s" % commit)
    print("manifest_schema=%s" % document.get("schema"))
    print("records_in_commit=%d" % len(records))
    print("rulings_in_commit=%d" % len(rulings))
    print("denominator=suspended-excluded,suspended-listed")
    print("denominator_note=both listed; no default; suspended is not folded into passed")
    print("hashed=%d" % hashed)
    if hashed == 0:
        print("hashed_note=阶段4空转：公开清单没有可对的内容哈希，hashed=0不是内容已核")


def report_rounds(root, rev):
    commit = resolve_report_commit(root, rev)
    if not commit:
        return fail("commit not found: %s" % rev)
    try:
        document = load_commit_manifest(root, commit)
        records = load_tsv_text(
            commit_text(root, commit, "docs/project/round-records.tsv") or "", "round_id",
        )
        rulings = load_tsv_text(
            commit_text(root, commit, "docs/project/round-lifecycle-rulings.tsv") or "", "round_id",
        )
    except (OSError, UnicodeError, json.JSONDecodeError, RuntimeError) as exc:
        return fail(str(exc))
    report_header(commit, document, records, rulings)
    rounds = document.get("rounds") if isinstance(document.get("rounds"), list) else []
    schema = document.get("schema")
    if schema != SCHEMA:
        print("report_source=not-snapshotted")
        if schema == "rounds-manifest/1":
            print("degraded schema=1")
        elif isinstance(schema, str) and schema:
            print("manifest_schema=unknown version=%s" % schema)
        print("rounds=%d" % len(rounds))
        print("rework_hits=missing")
        print("rework_substantive=missing")
        print("rework_p3_skipped=missing")
        print("suspended=missing")
        print("evidence_missing=missing")
        print("closed=missing")
        print("index_passed=missing")
        print("passed=missing")
        print("duration_bucket=missing")
        return 0
    print("report_source=commit")
    labels = []
    spans = []
    rework_hits = 0
    rework_substantive = 0
    rework_p3 = 0
    suspended = 0
    closed = 0
    index_passed = 0
    wanted = sorted(
        (item for item in rounds if isinstance(item, dict) and isinstance(item.get("id"), str)),
        key=lambda item: int(item["id"][1:]) if item["id"][1:].isdigit() else 0,
    )
    for item in wanted:
        label = item.get("judge")
        labels.append(label)
        rework_hits += item.get("rework_hits") or 0
        rework_substantive += item.get("rework_substantive") or 0
        rework_p3 += item.get("rework_p3") or 0
        status = item.get("status")
        if status == "挂起":
            suspended += 1
        if status == "通过":
            index_passed += 1
        if item.get("closed"):
            closed += 1
        days, minutes, resolution, reason = span_from_snapshot(item)
        spans.append((
            item["id"], days, minutes, resolution,
            "yes" if item.get("closed") else "no",
            item.get("rework_hits") or 0,
            item.get("rework_substantive") or 0,
            reason,
        ))
    passed = labels.count("consistent")
    print("rounds=%d" % len(wanted))
    print("rework_hits=%d" % rework_hits)
    print("rework_substantive=%d" % rework_substantive)
    print("rework_p3_skipped=%d" % rework_p3)
    print("suspended=%d" % suspended)
    print("evidence_missing=%d" % labels.count("exempt"))
    print("closed=%d" % closed)
    print("index_passed=%d" % index_passed)
    print("closed_note=closed counts INDEX-passed rounds whose ledger carries a round-level pass word; index_passed counts INDEX status only. The difference is exempt rounds whose ledger lacks that word (evidence-face exemption does not supply it), e.g. R71. closed never counts suspended.")
    print("passed=%d" % passed)
    print("passed_note=consistent only; exempt and suspended are not folded into passed")
    print("judge_consistent=%d judge_exempt=%d judge_not_yet=%d judge_unknown=%d judge_inconsistent=%d judge_nonconforming=%d" % (
        passed, labels.count("exempt"), labels.count("not-yet"), labels.count("unknown"),
        labels.count("inconsistent"), labels.count("nonconforming"),
    ))
    print("rate_numerator=consistent")
    print("rate_suspended_excluded=%d/%d" % (passed, closed))
    print("rate_suspended_listed=%d/%d" % (passed, closed + suspended))
    buckets = {"negative": 0, "0": 0, "1": 0, "2-7": 0, "8-30": 0, "31+": 0, "missing": 0}
    for rid, days, minutes, resolution, closed_flag, hits, substantive, reason in spans:
        print("SPAN %s days=%s minutes=%s resolution=%s round_closed=%s rework_hits=%s rework_substantive=%s reason=%s" % (
            rid, days, minutes, resolution, closed_flag, hits, substantive, reason,
        ))
        if reason != "ok":
            buckets["missing"] += 1
        else:
            buckets[duration_bucket(days)] += 1
    print("duration_bucket=negative:%d,0:%d,1:%d,2-7:%d,8-30:%d,31+:%d,missing:%d" % (
        buckets["negative"], buckets["0"], buckets["1"], buckets["2-7"],
        buckets["8-30"], buckets["31+"], buckets["missing"],
    ))
    return 0


def process_rc(results):
    if any(item == "inconsistent" or item == "nonconforming" for item in results):
        return 1
    if any(item == "unknown" for item in results):
        return 2
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "verify-commit", "report"))
    parser.add_argument("target", nargs="?")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--root", default=".")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "report":
        if args.all:
            return fail("report takes no --all")
        return report_rounds(root, args.target or "HEAD")
    if args.command == "verify-commit":
        if args.all or not args.target:
            return fail("verify-commit needs a commit or round id")
        return verify_commit(root, args.target)
    if args.all == bool(args.target):
        return fail("pass --all or one round id")
    try:
        ids, index, dirs, records = universe(root)
        manifest = manifest_rounds(root / "docs/project/rounds/rounds-manifest.json")
        rulings = load_tsv(root / "docs/project/round-lifecycle-rulings.tsv", "round_id")
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError) as exc:
        return fail(str(exc))
    if ids is None:
        print("rounds=0 source=collab-absent")
        return 0
    wanted = sorted(ids, key=lambda item: int(item[1:])) if args.all else [args.target]
    if not args.all and not re.fullmatch(r"R\d+", args.target):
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
    rc = process_rc(results)
    try:
        if worktree_hash_rc(root):
            return 1
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return fail(str(exc))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
