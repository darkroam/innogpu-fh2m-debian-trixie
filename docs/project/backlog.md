# 候选改进 backlog（不占 R 编号）

本文件登记「候选改进」。候选不是轮次任务：不进 `collab/` 台账、不占 R 编号、不占用轮次生命周期状态。状态只写「候选（未启动）」，不写「挂起」——「挂起」是轮次生命周期状态，把一个没启动的候选写成挂起，会让审计的 suspended 统计多出一条假数据。激活时由用户决定转入哪一轮（按 [multiagent-collab.md](multiagent-collab.md) §二 正常建轮），并把本条目状态改为「已激活（转入 R##）」。

## 1. scoped pre-commit 门禁钩子

- **标题**：scoped pre-commit 门禁钩子
- **状态**：候选（未启动）
- **挂起原因**：先观察现有流程的实际执行情况，避免过早增加约束
- **恢复条件**：用户手动激活；或出现一次「忘跑 check、提交后才红」的实例
- **登记时间**：2026-12-09
- **现成 spec**（激活时可直接施工；2026-12-09 提议原文整段照抄）：

> scoped pre-commit hook：
>
> - 仅当暂存区包含 docs/project/round-records.tsv、docs/project/rounds/rounds-manifest.json、collab/INDEX.md 三者之一时，跑 check --all（实测 187ms）
> - 失败 → 打印第一条 ROUND- 行并阻断提交
> - 放 .githooks/pre-commit 版本化，配 git config core.hooksPath .githooks
> - 保留 --no-verify 作为显式绕过
> - 不做全量 pre-commit（check-docs 要 8.7s，会拖慢 WIP 提交），不做 pre-push

**明确一句：这是候选改进，不是一轮任务，不占 R 编号。**

## 2. L2 handoff.py

- **标题**：L2 handoff.py
- **状态**：候选（未启动）
- **恢复条件**：用户手动激活
- **登记时间**：2026-12-10
- **spec**：`handoff.py next R##` → 下一棒 / 待读文件 / 待办 / 验收

这不是轮次任务，不占 R 编号，不写挂起。

## 3. L3 状态监听自动唤醒

- **标题**：L3 状态监听自动唤醒
- **状态**：候选（未启动）
- **恢复条件**：用户手动激活
- **登记时间**：2026-12-10
- **spec**：监听状态变化自动唤醒
- **前置条件**：headless 调用可行、失败重试、防重复派活、兜底人

这不是轮次任务，不占 R 编号，不写挂起。
