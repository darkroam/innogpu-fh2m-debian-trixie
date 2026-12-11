# 新代理入门

接到一轮，包括只听到「你是 codex，在 R##」，把那个编号代进去，第一件事读 `collab/R##-*/STATUS.md`。说出下一步、责任人、依据行号，再读依据指向的台账行。不要等别人提醒看哪个文件。聊天里的简报不构成交接依据。任务卡不是判定依据。

先读这两份，再动手：

- [round-lifecycle.md](round-lifecycle.md)：什么算完成、挂起、unknown。豁免不是 consistent。
- [multiagent-collab.md](multiagent-collab.md)：协作流程。本文不复制流程。

`collab/` 是本机私有目录，不进 Git，也不进 CI。不要把台账正文抄进提交。聊天记录不是依据。

## 什么算完成

五源一致才是 consistent：INDEX 是通过、台账有轮级通过词、dsh 的轮级终态行、证据清单、归档提交。缺一不可。
裁定表里的 `absent=pre-evidence-institution` 只是豁免，输出 `ROUND-EXEMPT`，不是 consistent。
阶段级「终审」「收档」不闭合一轮。轮级通过词只认轮通过、轮闭合，以及写明的历史闭合和补注。轮挂起不是通过。

## 审计命令

在仓库根运行：

```bash
python3 tools/internal/audit-rounds.py check --all
python3 tools/internal/audit-rounds.py check R74
python3 tools/internal/audit-rounds.py verify-commit HEAD
python3 tools/internal/audit-rounds.py report
python3 tools/internal/audit-rounds.py report <commit>
```

`check` 一行就是判定。退出码：0 是 consistent 或 not-yet，1 是 inconsistent，2 是 unknown，3 是工具故障。多轮时不取数字最大。
`verify-commit` 哈希一致只说明该提交的字节和清单声称一致，不说明内容为真。信任根是提交者。没有 `collab/` 时必须看到「证据本体不在本地、内容不可核对」和 `content_verified=no`。`hashed=0` 是空转，不是内容已核。
`report` 只读一个提交里的清单、记录和裁定表，不读活 `collab/`。没有 `collab/` 也能出数。同一提交跑两次必须逐字节相同。口径在 [round-lifecycle.md](round-lifecycle.md) 的阶段 5。谓词 v2，裁决词表 v1。挂起分母两套都列出，挂起不并进通过数。

## 判定依据在哪

不在聊天记录，也不在台账正文。先跑 `check`，再对照它指出的源和行号。依据只在：

- 谓词：[round-lifecycle.md](round-lifecycle.md)
- 裁定：[round-lifecycle-rulings.tsv](round-lifecycle-rulings.tsv)
- 清单：[rounds/rounds-manifest.json](rounds/rounds-manifest.json)
- 命令输出里的 `source=`、`line=`、`check=`

`line=` 指向的文件按 `source=` 对应：`index` → `collab/INDEX.md`（INDEX 行号）；`ledger-row`/`ledger-terminal`/`suspend-fields` → 该轮的 `collab/R##-…/report.md` 台账（台账行号）；`evidence` → 该轮 evidence 索引行。同一轮不同分支的 `line` 指向不同文件。拿不准时在仓库内 `grep` 该行号附近的原文，不要猜。

判一轮时先跑 `check R##`。`ROUND-EXEMPT` 不是通过。`ROUND-NOT-YET` 仍是未闭合。不要用记忆里的旧结论。
