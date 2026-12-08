#!/bin/bash
# Fixtures for tools/internal/rounds-manifest.py. Isolated trees only.

set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TOOL="$ROOT/tools/internal/rounds-manifest.py"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
passed=0
failed=0

mark() {
    local name=$1 ok=$2
    local number=$((passed + failed + 1))
    if [[ $ok -eq 1 ]]; then
        echo "rounds_manifest_t$number=PASS # $name"
        passed=$((passed + 1))
    else
        echo "rounds_manifest_t$number=FAIL # $name"
        failed=$((failed + 1))
    fi
}

table_header() {
    printf '%s\n' '| 时间 | 角色 | 动作 | 涉及文件 | 结果 | 指针 |'
    printf '%s\n' '|---|---|---|---|---|---|'
}

# t1: private short files are absent; ledger prose is not copied.
dir="$WORK/coverage"
mkdir -p "$dir/collab/R01-2026-12-08-topic"
{
    table_header
    printf '%s\n' '| 2026-12-08T14:10+0800 | dsh | 闭合 | spec | 终审收档 | commit |'
} > "$dir/collab/R01-2026-12-08-topic/report.md"
printf '%s\n' 'private ledger prose' > "$dir/collab/R01-2026-12-08-topic/request.md"
out="$(python3 "$TOOL" gen --root "$dir" --stdout)"
ok=0
grep -Fq '"absent": "deliberately-kept-out"' <<<"$out" \
    && grep -Fq '"sha256": null' <<<"$out" \
    && ! grep -Fq 'private ledger prose' <<<"$out" \
    && grep -Fq '"ledger_terminal": "闭合"' <<<"$out" \
    && grep -Fq '"dsh_close": true' <<<"$out" \
    && grep -Fq '"schema": "rounds-manifest/2"' <<<"$out" \
    && ! grep -Fq '终审收档' <<<"$out" \
    && ok=1
mark "private_absent_no_prose" "$ok"

# t2: a public file gets a content hash; a private file never does.
dir="$WORK/public"
mkdir -p "$dir/collab/R01-2026-12-08-topic" "$dir/docs/project/rounds"
printf '%s\n' 'public evidence body' > "$dir/docs/project/rounds/evidence.txt"
printf '%s\n' '# report' > "$dir/collab/R01-2026-12-08-topic/report.md"
out="$(python3 - "$TOOL" "$dir" <<'PY'
import hashlib, json, subprocess, sys
tool, root = sys.argv[1:]
doc = json.loads(subprocess.check_output([sys.executable, tool, "gen", "--root", root, "--stdout"]))
private = doc["rounds"][0]["files"]
assert private and all(item["sha256"] is None for item in private)
assert all(item["private_class"] == "short" for item in private)
public = doc["evidence"]
assert len(public) == 1 and public[0]["coverage"] == "sha256"
want = hashlib.sha256(b"public evidence body\n").hexdigest()
assert public[0]["sha256"] == want
print("ok")
PY
)"
mark "public_hash_private_unhashed" "$([[ $out == ok ]] && echo 1 || echo 0)"

# t3: no collab directory is an empty manifest, not an error.
dir="$WORK/empty"
mkdir -p "$dir"
out="$(python3 "$TOOL" gen --root "$dir" --stdout)"
mark "empty_universe" "$(grep -Fq '"source": "collab-absent"' <<<"$out" && echo 1 || echo 0)"

# t4: a suspend row without the three fields records absence, not the prose.
dir="$WORK/suspend"
mkdir -p "$dir/collab/R02-2026-12-08-topic"
{
    table_header
    printf '%s\n' '| 2026-12-08 +08:00 | dsh | 挂起 | x | 等厂商新对象 | pointer |'
} > "$dir/collab/R02-2026-12-08-topic/report.md"
out="$(python3 "$TOOL" gen --root "$dir" --stdout)"
ok=0
grep -Fq '"present": false' <<<"$out" && ! grep -Fq '等厂商新对象' <<<"$out" && ok=1
mark "suspend_fields_not_copied" "$ok"

# t5: the three suspend fields are recognized, but only as booleans.
dir="$WORK/suspend-ok"
mkdir -p "$dir/collab/R03-2026-12-08-topic"
{
    table_header
    printf '%s\n' '| 2026-12-08 +08:00 | dsh | 挂起 | x | 挂起原因=等待零件；恢复条件=零件到货；挂起起始=2026-12-08 | pointer |'
} > "$dir/collab/R03-2026-12-08-topic/report.md"
out="$(python3 "$TOOL" gen --root "$dir" --stdout)"
ok=0
grep -Fq '"present": true' <<<"$out" \
    && grep -Fq '"start": "2026-12-08"' <<<"$out" \
    && ! grep -Fq '等待零件' <<<"$out" \
    && ! grep -Fq '零件到货' <<<"$out" && ok=1
mark "suspend_fields_redacted" "$ok"

# t6: a broken input is an auditor failure, rc=3, not unknown.
mkdir -p "$WORK/out-is-dir"
python3 "$TOOL" gen --root "$WORK" --out "$WORK/out-is-dir" >/dev/null 2>"$WORK/fail.err"
rc=$?
ok=0
[[ $rc -eq 3 ]] && grep -Fq 'AUDITOR-ERROR' "$WORK/fail.err" && ok=1
mark "unreadable_root_rc3" "$ok"

# t7: snapshot counts are recorded; the result cell is not.
dir="$WORK/snapshot"
mkdir -p "$dir/collab/R01-2026-12-08-topic"
printf '%s\n' '| 轮次 | 日期 | 主题 | 状态 |' '|---|---|---|---|' '| R01 | 2026-12-08 | topic | 待审查 |' > "$dir/collab/INDEX.md"
{
    table_header
    printf '%s\n' '| 2026-12-01 +08:00 | dsh | 领取 | 建轮 | 开始 | p |'
    printf '%s\n' '| 2026-12-01 +08:00 | qoder | 初审 | x | 发回修正。P1 SECRET-SNAPSHOT | p |'
    printf '%s\n' '| 2026-12-03 +08:00 | dsh | 终审 | 阶段收档 | 通过 | p |'
    printf '%s\n' '| 2026-12-03 +08:00 | codex | 交付 | x | 交初审 | p |'
} > "$dir/collab/R01-2026-12-08-topic/report.md"
out="$(python3 "$TOOL" gen --root "$dir" --stdout)"
ok=0
grep -Fq '"judge": "not-yet"' <<<"$out" \
    && grep -Fq '"status": "待审查"' <<<"$out" \
    && grep -Fq '"closed": false' <<<"$out" \
    && grep -Fq '"rework_hits": 1' <<<"$out" \
    && grep -Fq '"rework_substantive": 1' <<<"$out" \
    && grep -Fq '"rework_p3": 0' <<<"$out" \
    && grep -Fq '"has_build_row": true' <<<"$out" \
    && grep -Fq '"has_archive_row": true' <<<"$out" \
    && grep -Fq '"build_time": "2026-12-01 +08:00"' <<<"$out" \
    && ! grep -Fq 'SECRET-SNAPSHOT' <<<"$out" \
    && ok=1
mark "snapshot_fields_no_prose" "$ok"

echo "tests_total=$((passed + failed)) tests_passed=$passed tests_failed=$failed"
[[ $failed -eq 0 ]]
