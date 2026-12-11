# AGENTS.md — 新 agent 入口

接到一轮就先读任务卡。用户只说「你是 codex，在 R##」时，把那个编号代进去，第一件事打开 `collab/R##-*/STATUS.md`，不要等别人指出文件。读出下一步、责任人、依据行号，再打开依据指向的 `report.md` 那一行。聊天里的简报不构成交接依据。

本仓库的协作与审计规则请看：

1. [docs/project/onboarding.md](docs/project/onboarding.md)——**先读这份**：什么算一轮完成、判定依据在哪、怎么复跑审计；
2. [docs/project/round-lifecycle.md](docs/project/round-lifecycle.md)——轮次生命周期与完成语义规格（谓词 v2）；
3. [docs/project/multiagent-collab.md](docs/project/multiagent-collab.md)——多 agent 协作规约。

对任意轮次得出「完成 / 未完成 / 挂起」判定：

```bash
python3 tools/internal/audit-rounds.py check R##   # 单轮判定与依据
python3 tools/internal/audit-rounds.py check --all # 全量判定
python3 tools/internal/audit-rounds.py report     # 度量报告
```

判定的唯一依据是命令输出与上述文档，不是聊天记录，不是记忆，也不是 `STATUS.md` 正文。
