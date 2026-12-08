# AGENTS.md — 新 agent 入口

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

判定的唯一依据是命令输出与上述文档，不是聊天记录、不是记忆。
