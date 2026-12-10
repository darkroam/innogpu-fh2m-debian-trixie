#!/bin/bash
# Fixtures for tools/internal/audit-rounds.py. Isolated trees only.
# Each negative case must fail with the named source. No device, no repo git.

set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TOOL="$ROOT/tools/internal/audit-rounds.py"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
passed=0
failed=0

mark() {
    local name=$1 ok=$2
    local number=$((passed + failed + 1))
    if [[ $ok -eq 1 ]]; then
        echo "audit_rounds_t$number=PASS # $name"
        passed=$((passed + 1))
    else
        echo "audit_rounds_t$number=FAIL # $name"
        failed=$((failed + 1))
    fi
}

index_of() {
    local dir=$1
    mkdir -p "$dir/collab/R01-2026-12-08-topic"
    printf '%s\n' '| 轮次 | 日期 | 主题 | 状态 |' '|---|---|---|---|' "$2" > "$dir/collab/INDEX.md"
}

ledger() {
    local dir=$1
    {
        printf '%s\n' '| 时间 | 角色 | 动作 | 涉及文件 | 结果 | 指针 |'
        printf '%s\n' '|---|---|---|---|---|---|'
        printf '%s\n' "$2"
    } > "$dir/collab/R01-2026-12-08-topic/report.md"
    printf '%s\n' '# request' > "$dir/collab/R01-2026-12-08-topic/request.md"
}

run_check() {
    python3 "$TOOL" check --all --root "$1" >"$1.out" 2>"$1.err"
    echo $?
}

# 1. suspend fields complete: not-yet.
dir="$WORK/suspend-ok"
index_of "$dir" '| R01 | 2026-12-08 | topic | 挂起 |'
ledger "$dir" '| 2026-12-08 +08:00 | dsh | 挂起 | x | 挂起原因=等待零件；恢复条件=零件到货；挂起起始=2026-12-08 | pointer |'
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 0 ]] && grep -Fq 'ROUND-NOT-YET R01 source=suspend-fields' "$dir.out" && ok=1
mark "suspend_complete" "$ok"

# 2. suspend fields missing: unknown.
dir="$WORK/suspend-bad"
index_of "$dir" '| R01 | 2026-12-08 | topic | 挂起 |'
ledger "$dir" '| 2026-12-08 +08:00 | dsh | 挂起 | x | 等零件 | pointer |'
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 2 ]] && grep -Fq 'ROUND-UNKNOWN R01 source=suspend-fields' "$dir.out" && ok=1
mark "suspend_missing" "$ok"

# 3. closed ledger, INDEX fell back to 开发中: inconsistent.
dir="$WORK/regress"
index_of "$dir" '| R01 | 2026-12-08 | topic | 开发中 |'
ledger "$dir" '| 2026-12-08T14:10+0800 | dsh | 轮闭合 | x | 终审收档 | pointer |'
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 1 ]] && grep -Fq 'ROUND-INCONSISTENT R01 source=index status=开发中' "$dir.out" && ok=1
mark "closed_index_regressed" "$ok"

# 4. one dsh 闭合 row carries 收档, plus a reachable commit: consistent.
dir="$WORK/dual"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
git -C "$dir" init -q
git -C "$dir" -c user.email=t@example.com -c user.name=t add collab
sha="$(git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m fixture && git -C "$dir" rev-parse HEAD)"
ledger "$dir" "| 2026-12-08T14:10+0800 | dsh | 闭合 | x | 终审收档 | $sha |"
mkdir -p "$dir/docs/project/rounds"
printf '%s\n' $'round_id\tarchive_commit' "R01	$sha" > "$dir/docs/project/round-records.tsv"
printf '%s\n' '{"rounds":[{"id":"R01","files":[{"path":"collab/R01-2026-12-08-topic/request.md","bytes":10,"type":"md","sha256":null,"absent":null}]}]}' \
    > "$dir/docs/project/rounds/rounds-manifest.json"
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 0 ]] && grep -Fq 'ROUND-CONSISTENT R01 source=archive-commit' "$dir.out" && ok=1
mark "dual_role_consistent" "$ok"

# 4b. closed round with a record but an empty evidence list: unknown, not
# consistent (vacuous truth must not pass).
dir="$WORK/vacuous"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
git -C "$dir" init -q
git -C "$dir" -c user.email=t@example.com -c user.name=t add collab
sha="$(git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m fixture && git -C "$dir" rev-parse HEAD)"
ledger "$dir" "| 2026-12-08T14:10+0800 | dsh | 闭合 | x | 终审收档 | $sha |"
mkdir -p "$dir/docs/project/rounds"
printf '%s\n' $'round_id\tarchive_commit' "R01	$sha" > "$dir/docs/project/round-records.tsv"
printf '%s\n' '{"rounds":[{"id":"R01","files":[]}]}' \
    > "$dir/docs/project/rounds/rounds-manifest.json"
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 2 ]] && grep -Fq 'ROUND-UNKNOWN R01' "$dir.out" && grep -Fq 'reason=no-evidence-items' "$dir.out" && ok=1
mark "vacuous_evidence_unknown" "$ok"

# 5. closed before the evidence institution: nonconforming, not unknown.
dir="$WORK/historical"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
ledger "$dir" '| 2026-12-08 +08:00 | dsh | 闭合 | x | 本轮结束 | pointer |'
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 1 ]] && grep -Fq 'ROUND-NONCONFORMING R01 reason=pre-evidence-institution ruling=待裁定' "$dir.out" && ok=1
mark "historical_nonconforming" "$ok"

# 6. no collab and no records.
dir="$WORK/empty"
mkdir -p "$dir"
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 0 ]] && grep -Fq 'rounds=0 source=collab-absent' "$dir.out" && ok=1
mark "empty_universe" "$ok"

# 7. evidence path deleted.
dir="$WORK/deleted"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
git -C "$dir" init -q
git -C "$dir" -c user.email=t@example.com -c user.name=t add collab
sha="$(git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m fixture && git -C "$dir" rev-parse HEAD)"
ledger "$dir" "| 2026-12-08T14:10+0800 | dsh | 闭合 | x | 终审收档 | $sha |"
mkdir -p "$dir/docs/project/rounds"
printf '%s\n' $'round_id\tarchive_commit' "R01	$sha" > "$dir/docs/project/round-records.tsv"
printf '%s\n' '{"rounds":[{"id":"R01","files":[{"path":"docs/project/rounds/gone.txt","bytes":1,"type":"txt","sha256":null,"absent":null}]}]}' \
    > "$dir/docs/project/rounds/rounds-manifest.json"
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 1 ]] && grep -Fq 'source=evidence' "$dir.out" && grep -Fq 'check=missing' "$dir.out" && ok=1
mark "evidence_deleted" "$ok"

# 8. evidence bytes changed.
dir="$WORK/changed"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
mkdir -p "$dir/docs/project/rounds"
printf '%s\n' 'real body' > "$dir/docs/project/rounds/note.txt"
git -C "$dir" init -q
git -C "$dir" -c user.email=t@example.com -c user.name=t add collab docs
sha="$(git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m fixture && git -C "$dir" rev-parse HEAD)"
ledger "$dir" "| 2026-12-08T14:10+0800 | dsh | 闭合 | x | 终审收档 | $sha |"
printf '%s\n' $'round_id\tarchive_commit' "R01	$sha" > "$dir/docs/project/round-records.tsv"
printf '%s\n' '{"rounds":[{"id":"R01","files":[{"path":"docs/project/rounds/note.txt","bytes":1,"type":"txt","sha256":null,"absent":null}]}]}' \
    > "$dir/docs/project/rounds/rounds-manifest.json"
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 1 ]] && grep -Fq 'source=evidence' "$dir.out" && grep -Fq 'check=bytes' "$dir.out" && ok=1
mark "evidence_changed" "$ok"

# 9. timestamp outside the accepted forms.
dir="$WORK/time"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
ledger "$dir" '| 2026-13-40 | dsh | 闭合 | x | 终审收档 | pointer |'
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 2 ]] && grep -Fq 'ROUND-UNKNOWN R01 source=ledger-row' "$dir.out" && ok=1
mark "timestamp_rejected" "$ok"

# 10. INDEX says 通过, ledger is still 交付.
dir="$WORK/swapped"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
ledger "$dir" '| 2026-12-08 +08:00 | codex | 交付 | x | 交付说明 | pointer |'
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 1 ]] && grep -Fq 'ROUND-INCONSISTENT R01 source=ledger-terminal' "$dir.out" && ok=1
mark "index_ledger_swapped" "$ok"

# 11. recorded sha256 does not match the file.
dir="$WORK/hash"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
mkdir -p "$dir/docs/project/rounds"
printf '%s\n' 'public evidence body' > "$dir/docs/project/rounds/note.txt"
git -C "$dir" init -q
git -C "$dir" -c user.email=t@example.com -c user.name=t add collab docs
sha="$(git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m fixture && git -C "$dir" rev-parse HEAD)"
ledger "$dir" "| 2026-12-08T14:10+0800 | dsh | 闭合 | x | 终审收档 | $sha |"
printf '%s\n' $'round_id\tarchive_commit' "R01	$sha" > "$dir/docs/project/round-records.tsv"
printf '%s\n' '{"rounds":[{"id":"R01","files":[{"path":"docs/project/rounds/note.txt","bytes":21,"type":"txt","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","absent":null}]}]}' \
    > "$dir/docs/project/rounds/rounds-manifest.json"
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 1 ]] && grep -Fq 'source=evidence' "$dir.out" && grep -Fq 'check=sha256' "$dir.out" && ok=1
mark "hash_mismatch" "$ok"

# 12. inconsistent beats unknown when both rounds are judged together.
dir="$WORK/precedence"
mkdir -p "$dir/collab/R01-2026-12-08-one" "$dir/collab/R02-2026-12-08-two"
printf '%s\n' '| 轮次 | 日期 | 主题 | 状态 |' '|---|---|---|---|' \
    '| R01 | 2026-12-08 | one | 挂起 |' \
    '| R02 | 2026-12-08 | two | 开发中 |' > "$dir/collab/INDEX.md"
{
    printf '%s\n' '| 时间 | 角色 | 动作 | 涉及文件 | 结果 | 指针 |' '|---|---|---|---|---|---|'
    printf '%s\n' '| 2026-12-08 +08:00 | dsh | 挂起 | x | 等零件 | pointer |'
} > "$dir/collab/R01-2026-12-08-one/report.md"
{
    printf '%s\n' '| 时间 | 角色 | 动作 | 涉及文件 | 结果 | 指针 |' '|---|---|---|---|---|---|'
    printf '%s\n' '| 2026-12-08 +08:00 | dsh | 轮闭合 | x | 终审收档 | pointer |'
} > "$dir/collab/R02-2026-12-08-two/report.md"
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 1 ]] && grep -Fq 'ROUND-UNKNOWN R01' "$dir.out" && grep -Fq 'ROUND-INCONSISTENT R02' "$dir.out" && ok=1
mark "inconsistent_beats_unknown" "$ok"


# 13. stage 终审/收档 does not close a still-open round (R57/R74 shape).
dir="$WORK/stage-close"
index_of "$dir" '| R01 | 2026-12-08 | topic | 挂起 |'
ledger "$dir" '| 2026-12-08T14:10+0800 | dsh | 终审 | x | 裁定通过，收档 commit abc | pointer |'
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 2 ]] && grep -Fq 'ROUND-UNKNOWN R01 source=suspend-fields' "$dir.out" && ok=1
mark "stage_close_not_round" "$ok"

# 14. a 闭合 while INDEX is still 待审查 is not a round close (R63 shape).
dir="$WORK/batch-close"
index_of "$dir" '| R01 | 2026-12-08 | topic | 待审查 |'
{
    printf '%s\n' '| 时间 | 角色 | 动作 | 涉及文件 | 结果 | 指针 |'
    printf '%s\n' '|---|---|---|---|---|---|'
    printf '%s\n' '| 2026-12-08T14:10+0800 | dsh | 闭合 | x | 阶段闭环 | pointer |'
    printf '%s\n' '| 2026-12-08T14:11+0800 | codex | 交付 | x | 下一阶段交付 | pointer |'
} > "$dir/collab/R01-2026-12-08-topic/report.md"
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 0 ]] && grep -Fq 'ROUND-NOT-YET R01 source=ledger-row' "$dir.out" && ok=1
mark "batch_close_not_round" "$ok"

# 15. explicit 轮闭合 closes even when it is not the last lifecycle row.
dir="$WORK/round-word"
index_of "$dir" '| R01 | 2026-12-08 | topic | 开发中 |'
ledger "$dir" '| 2026-12-08T14:10+0800 | dsh | 轮闭合 | x | 本轮通过 | pointer |'
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 1 ]] && grep -Fq 'ROUND-INCONSISTENT R01 source=index status=开发中' "$dir.out" && ok=1
mark "round_word_closes" "$ok"

# 16. a ruled pre-evidence gap is exempt, not red, and counted.
dir="$WORK/exempt"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
ledger "$dir" '| 2026-12-08 +08:00 | dsh | 终审 | x | 裁定通过，收档 | pointer |'
mkdir -p "$dir/docs/project"
printf '%s\n' $'round_id\treason\tstatus\tcorrection' $'R01\tpre-evidence-institution\t已裁定\tabsent=pre-evidence-institution' > "$dir/docs/project/round-lifecycle-rulings.tsv"
rc="$(run_check "$dir")"
ok=0
[[ $rc -eq 0 ]] && grep -Fq 'ROUND-EXEMPT R01 reason=pre-evidence-institution ruling=已裁定' "$dir.out" && grep -Fq 'evidence_missing=1' "$dir.out" && ok=1
mark "ruled_absent_exempt" "$ok"


# 17. a commit claims a hash the blob does not have: rc=1 and the path.
dir="$WORK/claim"
mkdir -p "$dir/collab" "$dir/docs/project/rounds"
printf '%s\n' 'real-bytes' > "$dir/docs/project/rounds/note.txt"
real="$(python3 -c 'import hashlib,pathlib,sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$dir/docs/project/rounds/note.txt")"
claimed="$(python3 -c 'print("ab"*32)')"
python3 - "$dir/docs/project/rounds/rounds-manifest.json" "$claimed" << 'PY'
import json, sys
path, claimed = sys.argv[1], sys.argv[2]
json.dump({
    "schema": "rounds-manifest/2",
    "source": "collab",
    "evidence": [],
    "rounds": [{
        "id": "R01",
        "status": "通过",
        "closed": True,
        "rework_hits": 0,
        "rework_substantive": 0,
        "rework_p3": 0,
        "has_build_row": False,
        "has_archive_row": False,
        "judge": "consistent",
        "build_time": None,
        "archive_time": None,
        "files": [{
            "path": "docs/project/rounds/note.txt",
            "bytes": 10,
            "type": "txt",
            "coverage": "sha256",
            "absent": None,
            "sha256": claimed,
        }],
    }],
}, open(path, "w", encoding="utf-8"), indent=2)
open(path, "a", encoding="utf-8").write("\n")
PY
git -C "$dir" init -q
git -C "$dir" -c user.email=t@example.com -c user.name=t add docs
git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m fixture
python3 "$TOOL" verify-commit HEAD --root "$dir" >"$dir.out" 2>"$dir.err"
rc=$?
ok=0
[[ $rc -eq 1 ]] && grep -Fq "HASH-MISMATCH path=docs/project/rounds/note.txt claimed=$claimed measured=$real" "$dir.out" && ok=1
mark "claimed_hash_mismatch" "$ok"
python3 "$TOOL" verify-commit R01 --root "$dir" >"$dir.r01" 2>"$dir.err"
rc=$?
ok=0
[[ $rc -eq 1 ]] && grep -Fq "HASH-MISMATCH path=docs/project/rounds/note.txt" "$dir.r01" && ok=1
mark "round_id_hash_mismatch" "$ok"

# 18. sparse clone has no collab: structure only, and the limit is stated.
src="$WORK/sparse-src"
mkdir -p "$src/docs/project/rounds"
printf '%s\n' 'public' > "$src/docs/project/rounds/note.txt"
python3 - "$src/docs/project/rounds/note.txt" "$src/docs/project/rounds/rounds-manifest.json" << 'PY'
import hashlib, json, pathlib, sys
note, dest = sys.argv[1], sys.argv[2]
raw = pathlib.Path(note).read_bytes()
json.dump({
    "schema": "rounds-manifest/2",
    "source": "collab-absent",
    "evidence": [{
        "path": "docs/project/rounds/note.txt",
        "bytes": len(raw),
        "type": "txt",
        "coverage": "sha256",
        "absent": None,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }],
    "rounds": [],
}, open(dest, "w", encoding="utf-8"), indent=2)
open(dest, "a", encoding="utf-8").write("\n")
PY
git -C "$src" init -q
git -C "$src" -c user.email=t@example.com -c user.name=t add docs
git -C "$src" -c user.email=t@example.com -c user.name=t commit -q -m fixture
git clone --sparse "$src" "$WORK/sparse" >/dev/null
[[ ! -e "$WORK/sparse/collab" ]]
python3 "$TOOL" verify-commit HEAD --root "$WORK/sparse" >"$WORK/sparse.out" 2>"$WORK/sparse.err"
rc=$?
ok=0
[[ $rc -eq 0 ]] \
    && grep -Fq 'verify-commit mode=degraded' "$WORK/sparse.out" \
    && grep -Fq '证据本体不在本地、内容不可核对' "$WORK/sparse.out" \
    && grep -Fq 'content_verified=no' "$WORK/sparse.out" \
    && grep -Fq 'manifest_structure=PASS' "$WORK/sparse.out" \
    && ! grep -Fq 'mode=local' "$WORK/sparse.out" \
    && ! grep -Fq 'HASH-MISMATCH' "$WORK/sparse.out" \
    && ok=1
mark "sparse_clone_degraded" "$ok"

# 19. report reads the committed snapshot, ignores live collab, and matches check.
dir="$WORK/report"
mkdir -p "$dir/collab/R01-2026-12-08-open" "$dir/collab/R02-2026-12-08-wait" "$dir/collab/R03-2026-12-08-old" "$dir/docs/project/rounds"
printf '%s\n' '| 轮次 | 日期 | 主题 | 状态 |' '|---|---|---|---|' \
    '| R01 | 2026-12-08 | open | 待审查 |' \
    '| R02 | 2026-12-08 | wait | 挂起 |' \
    '| R03 | 2026-12-08 | old | 通过 |' > "$dir/collab/INDEX.md"
{
    printf '%s\n' '| 时间 | 角色 | 动作 | 涉及文件 | 结果 | 指针 |' '|---|---|---|---|---|---|'
    printf '%s\n' '| 2026-12-01 +08:00 | dsh | 领取 | 建轮 | 开始 SECRET-PHRASE-DO-NOT-LEAK | p |'
    printf '%s\n' '| 2026-12-01 +08:00 | qoder | 初审 | x | 发回修正。P1 | p |'
    printf '%s\n' '| 2026-12-01 +08:00 | qoder | 初审 | x | P3 措辞，不返工 | p |'
    printf '%s\n' '| 2026-12-02 +08:00 | codex | 交付 | x | 交初审 | p |'
    printf '%s\n' '| 2026-12-03 +08:00 | dsh | 终审 | 阶段收档 | 通过 | p |'
} > "$dir/collab/R01-2026-12-08-open/report.md"
printf '%s\n' '# request' > "$dir/collab/R01-2026-12-08-open/request.md"
{
    printf '%s\n' '| 时间 | 角色 | 动作 | 涉及文件 | 结果 | 指针 |' '|---|---|---|---|---|---|'
    printf '%s\n' '| 2026-12-08 +08:00 | dsh | 挂起 | x | 挂起原因=等待零件；恢复条件=零件到货；挂起起始=2026-12-08 | p |'
} > "$dir/collab/R02-2026-12-08-wait/report.md"
printf '%s\n' '# request' > "$dir/collab/R02-2026-12-08-wait/request.md"
{
    printf '%s\n' '| 时间 | 角色 | 动作 | 涉及文件 | 结果 | 指针 |' '|---|---|---|---|---|---|'
    printf '%s\n' '| 2026-12-08 +08:00 | dsh | 补注 | x | 轮通过 | p |'
} > "$dir/collab/R03-2026-12-08-old/report.md"
printf '%s\n' '# request' > "$dir/collab/R03-2026-12-08-old/request.md"
printf '%s\n' $'round_id\treason\tstatus\tcorrection' \
    $'R03\tpre-evidence-institution\t已裁定\tabsent=pre-evidence-institution' \
    > "$dir/docs/project/round-lifecycle-rulings.tsv"
python3 "$ROOT/tools/internal/rounds-manifest.py" gen --root "$dir" >"$dir.gen" 2>"$dir.gen.err"
git -C "$dir" init -q
git -C "$dir" -c user.email=t@example.com -c user.name=t add docs
git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m fixture
python3 "$TOOL" check --all --root "$dir" >"$dir.check" 2>"$dir.err"
check_rc=$?
python3 "$TOOL" report --root "$dir" >"$dir.out" 2>"$dir.err"
rc=$?
python3 "$TOOL" report HEAD --root "$dir" >"$dir.again" 2>"$dir.err"
cmp -s "$dir.out" "$dir.again"
same=$?
ok=0
[[ $check_rc -eq 0 && $rc -eq 0 && $same -eq 0 ]] \
    && grep -Fq 'report_source=commit' "$dir.out" \
    && grep -Fq 'manifest_schema=rounds-manifest/2' "$dir.out" \
    && grep -Fq 'rework_hits=1' "$dir.out" \
    && grep -Fq 'rework_substantive=1' "$dir.out" \
    && grep -Fq 'rework_p3_skipped=1' "$dir.out" \
    && grep -Fq 'suspended=1' "$dir.out" \
    && grep -Fq 'evidence_missing=1' "$dir.out" \
    && grep -Fq 'evidence_missing=1' "$dir.check" \
    && grep -Fq 'judge_exempt=1' "$dir.out" \
    && grep -Fq 'judge_not_yet=2' "$dir.out" \
    && grep -Fq 'judge_consistent=0' "$dir.out" \
    && grep -c 'ROUND-EXEMPT' "$dir.check" | grep -qx 1 \
    && grep -c 'ROUND-NOT-YET' "$dir.check" | grep -qx 2 \
    && grep -Fq 'index_passed=1' "$dir.out" \
    && grep -Fq 'closed=1' "$dir.out" \
    && grep -Fq 'passed=0' "$dir.out" \
    && grep -Fq 'rate_suspended_excluded=0/1' "$dir.out" \
    && grep -Fq 'rate_suspended_listed=0/2' "$dir.out" \
    && grep -Fq 'SPAN R01 days=2 minutes=missing resolution=day round_closed=no rework_hits=1 rework_substantive=1 reason=ok' "$dir.out" \
    && grep -Fq 'SPAN R02 days=missing minutes=missing resolution=missing round_closed=no rework_hits=0 rework_substantive=0 reason=no-build-row' "$dir.out" \
    && grep -Fq 'duration_bucket=negative:0,0:0,1:0,2-7:1,8-30:0,31+:0,missing:2' "$dir.out" \
    && ! grep -Fq 'SECRET-PHRASE-DO-NOT-LEAK' "$dir.out" \
    && ! grep -Fq '不返工' "$dir.out" \
    && ok=1
mark "report_matches_check" "$ok"
printf '%s\n' 'SECRET-PHRASE-DO-NOT-LEAK live mutation' >> "$dir/collab/R01-2026-12-08-open/report.md"
printf '%s\n' $'R99\tpre-evidence-institution\t已裁定\tabsent=pre-evidence-institution' >> "$dir/docs/project/round-lifecycle-rulings.tsv"
rm -rf "$dir/collab"
python3 "$TOOL" report --root "$dir" >"$dir.nocollab" 2>"$dir.err"
python3 "$TOOL" report --root "$dir" >"$dir.nocollab2" 2>"$dir.err"
ok=0
cmp -s "$dir.out" "$dir.nocollab" && cmp -s "$dir.nocollab" "$dir.nocollab2" && ok=1
mark "report_ignores_live_collab" "$ok"

# 20. no commit: do not invent numbers from a live tree.
empty="$WORK/report-empty"
mkdir -p "$empty/collab/R01-2026-12-08-topic"
printf '%s\n' '| 2026-12-08 +08:00 | dsh | 初审 | x | 发回修正。P1 | p |' > "$empty/collab/R01-2026-12-08-topic/report.md"
python3 "$TOOL" report --root "$empty" >"$empty.out" 2>"$empty.err"
rc=$?
ok=0
[[ $rc -eq 3 ]] && grep -Fq 'AUDITOR-ERROR' "$empty.out" && ! grep -Fq 'rework_hits=1' "$empty.out" && ok=1
mark "report_without_commit" "$ok"

# 21. an older manifest has no snapshot: stable, and live collab is not consulted.
old="$WORK/schema1"
mkdir -p "$old/docs/project/rounds" "$old/collab/R01-2026-12-08-topic"
printf '%s\n' '| 2026-12-08 +08:00 | qoder | 初审 | x | 发回修正。P1 SECRET-OLD | p |' > "$old/collab/R01-2026-12-08-topic/report.md"
printf '%s\n' '{"schema":"rounds-manifest/1","source":"collab","evidence":[],"rounds":[{"id":"R01","files":[]}]}' > "$old/docs/project/rounds/rounds-manifest.json"
git -C "$old" init -q
git -C "$old" -c user.email=t@example.com -c user.name=t add docs
git -C "$old" -c user.email=t@example.com -c user.name=t commit -q -m old
python3 "$TOOL" report --root "$old" >"$old.out" 2>"$old.err"
python3 "$TOOL" report --root "$old" >"$old.again" 2>"$old.err"
ok=0
cmp -s "$old.out" "$old.again" \
    && grep -Fq 'report_source=not-snapshotted' "$old.out" \
    && grep -Fq 'rework_hits=missing' "$old.out" \
    && ! grep -Fq 'SECRET-OLD' "$old.out" \
    && ! grep -Fq 'rework_hits=1' "$old.out" \
    && ok=1
mark "report_old_schema_stable" "$ok"

# 25. an entry without a content hash must still exist: recorded path
# pointing at a nonexistent file fails (vacuous check is not allowed).
dir="$WORK/exist-missing"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
ledger "$dir" "| 2026-12-08T14:10+0800 | dsh | 闭合 | x | 终审收档 | P |"
git -C "$dir" init -q
git -C "$dir" -c user.email=t@example.com -c user.name=t add collab
git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m fixture
mkdir -p "$dir/docs/project/rounds"
python3 "$ROOT/tools/internal/rounds-manifest.py" gen --root "$dir" >/dev/null 2>&1
python3 - "$dir/docs/project/rounds/rounds-manifest.json" << 'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
for item in d.get("rounds", []):
    if item.get("id") == "R01":
        item["files"] = [{"path": "collab/R01-2026-12-08-topic/gone.md", "bytes": 1,
                          "type": "md", "sha256": None, "absent": None}]
json.dump(d, open(p, "w"), ensure_ascii=False)
PY
git -C "$dir" -c user.email=t@example.com -c user.name=t add docs
git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m manifest
sha="$(git -C "$dir" rev-parse HEAD)"
printf '%s\n' $'round_id\tarchive_commit' "R01\t$sha" > "$dir/docs/project/round-records.tsv"
python3 "$TOOL" verify-commit R01 --root "$dir" >"$dir.out" 2>"$dir.err"
rc=$?
ok=0
[[ $rc -eq 1 ]] && grep -Fq 'EVIDENCE-MISSING path=collab/R01-2026-12-08-topic/gone.md' "$dir.out" && ok=1
mark "existence_missing_fails" "$ok"

# 26. the real generated manifest passes and every non-hash entry is counted.
dir="$WORK/exist-ok"
index_of "$dir" '| R01 | 2026-12-08 | topic | 通过 |'
ledger "$dir" "| 2026-12-08T14:10+0800 | dsh | 闭合 | x | 终审收档 | P |"
git -C "$dir" init -q
git -C "$dir" -c user.email=t@example.com -c user.name=t add collab
git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m fixture
mkdir -p "$dir/docs/project/rounds"
python3 "$ROOT/tools/internal/rounds-manifest.py" gen --root "$dir" >/dev/null 2>&1
git -C "$dir" -c user.email=t@example.com -c user.name=t add docs
git -C "$dir" -c user.email=t@example.com -c user.name=t commit -q -m manifest
sha="$(git -C "$dir" rev-parse HEAD)"
printf '%s\n' $'round_id\tarchive_commit' "R01\t$sha" > "$dir/docs/project/round-records.tsv"
python3 "$TOOL" verify-commit R01 --root "$dir" >"$dir.out" 2>"$dir.err"
rc=$?
ok=0
[[ $rc -eq 0 ]] && grep -Eq 'checked=[1-9][0-9]* skipped=0' "$dir.out" && ok=1
mark "existence_ok_counted" "$ok"

# 27. STATUS.md is not evidence: editing it cannot change check.
dir="$WORK/status-card"
mkdir -p "$dir/collab/R01-2026-12-10-card" "$dir/docs/project/rounds"
printf '%s\n' '| 轮次 | 日期 | 主题 | 状态 |' '|---|---|---|---|' '| R01 | 2026-12-10 | card | 待开发 |' > "$dir/collab/INDEX.md"
printf '%s\n' '# request' > "$dir/collab/R01-2026-12-10-card/request.md"
printf '%s\n' '| 时间 | 角色 | 动作 | 涉及文件 | 结果 | 指针 |' '|---|---|---|---|---|---|' > "$dir/collab/R01-2026-12-10-card/report.md"
printf '%s\n' '状态=待开发' '依据=report.md#L1' > "$dir/collab/R01-2026-12-10-card/STATUS.md"
python3 "$ROOT/tools/internal/rounds-manifest.py" gen --root "$dir" >/dev/null
python3 "$TOOL" check R01 --root "$dir" >"$dir.before" 2>"$dir.before.err"
rc1=$?
printf '%s\n' '状态=改过任意内容' '下一步=别的' '依据=report.md#L1' > "$dir/collab/R01-2026-12-10-card/STATUS.md"
python3 "$TOOL" check R01 --root "$dir" >"$dir.after" 2>"$dir.after.err"
rc2=$?
ok=0
cmp -s "$dir.before" "$dir.after" \
    && cmp -s "$dir.before.err" "$dir.after.err" \
    && [[ $rc1 -eq 0 && $rc2 -eq 0 ]] \
    && grep -Fq 'ROUND-NOT-YET R01 source=request' "$dir.before" \
    && ! grep -Fq 'STATUS.md' "$dir/docs/project/rounds/rounds-manifest.json" \
    && grep -Fq 'request.md' "$dir/docs/project/rounds/rounds-manifest.json" \
    && ok=1
mark "status_edit_check_unchanged" "$ok"

# 28. a missing basis line warns and check stays rc=0.
printf '%s\n' '依据=report.md#L99' > "$dir/collab/R01-2026-12-10-card/STATUS.md"
python3 "$ROOT/tools/internal/validate-collab.py" --root "$dir" >"$dir.val" 2>"$dir.val.err"
val_rc=$?
python3 "$TOOL" check R01 --root "$dir" >"$dir.bad" 2>"$dir.bad.err"
bad_rc=$?
ok=0
[[ $val_rc -eq 0 && $bad_rc -eq 0 ]] \
    && grep -Fq 'WARN: R01 STATUS.md 依据行不存在：report.md#99' "$dir.val.err" \
    && cmp -s "$dir.before" "$dir.bad" \
    && ok=1
mark "status_missing_basis_warns_check_stays" "$ok"

echo "tests_total=$((passed + failed)) tests_passed=$passed tests_failed=$failed"
[[ $failed -eq 0 ]]
