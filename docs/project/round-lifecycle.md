# 轮次生命周期与完成语义

本文只定义可检验谓词。审计器是 `tools/internal/audit-rounds.py`，只实现这些谓词。`collab/` 仍是本机私有目录，不进 Git。
历史 INDEX 行不改写。协作流程仍以 [multiagent-collab.md](multiagent-collab.md) 为准，本文不复制流程。

不回填旧轮记录。记录文件是 `docs/project/round-records.tsv`，列是 `round_id`、`archive_commit`。
record 在闭合时写，不在建轮时写。写的时候归档锚点提交必须已经存在。
建轮时写占位符会造出一个不存在的提交引用，谓词「记录里的提交对象存在」直接不成立。
未闭合轮的该有源也不含归档源，所以建轮不写 record 不会误判红。什么时候跑哪条命令，以 [multiagent-collab.md](multiagent-collab.md) §二 为准。
裁定表是 `docs/project/round-lifecycle-rulings.tsv`。两份都只收元数据，不收私有正文。

## 状态词表

维度 A 是生命周期，只记事实。新轮只许这五个词，顺序向前：

`待开发` → `开发中` → `待审查` → `通过`

`挂起` 只能从 `开发中` 或 `待审查` 进入。恢复时回到进入前的那个词，不能直接到 `通过`。
`通过` 是终态。没有 `通过` → `开发中`，也没有其他回退。

维度 B 是审计结论：`consistent`、`inconsistent`、`unknown`、`not-yet`。
`nonconforming` 不是第五个结论，它是已闭合历史轮不合本谓词时的 `inconsistent` 细分。

| 生命周期 | 审计结论 | rc | 输出 |
|---|---|---|---|
| 通过，五源一致 | consistent | 0 | `ROUND-CONSISTENT` |
| 待开发、开发中、待审查 | not-yet | 0 | `ROUND-NOT-YET` |
| 挂起，三字段齐 | not-yet | 0 | `ROUND-NOT-YET` |
| 挂起，三字段缺任一 | unknown | 2 | `ROUND-UNKNOWN` |
| 已闭合，源冲突或回落 | inconsistent | 1 | `ROUND-INCONSISTENT` |
| 已闭合历史轮不合新谓词 | nonconforming | 1 | `ROUND-NONCONFORMING` |
| 工具自身故障 | 无轮次结论 | 3 | `AUDITOR-ERROR` |

`待开发` 在裁定表里没有单独一行。它是未闭合轮，所以与 `开发中`、`待审查` 一样是 `not-yet`、rc=0。

一次审计多轮时，进程退出码不取数字最大。优先级是 3，然后 1，然后 2，然后 0。
一条 `inconsistent` 不能被另一条 `unknown` 盖住。

INDEX 里已有的 `返工`、`已提交`、`执行中` 继续留在机械白名单里，直到以后的阶段改校验器。
它们不是新轮可用词。旧轮因此不合谓词时记 `nonconforming`，不自动映射，也不改 INDEX。

## 该有源

谓词只在该状态的「该有源」上判 `unknown`。集合外的东西缺失，不报。

| 状态 | 该有源 | 不因此报 unknown |
|---|---|---|
| 待开发 | INDEX 行；`request.md` | 终审收档、证据哈希、归档提交、台账终态 |
| 开发中 | INDEX 行；台账至少一行 `领取` 或 `交付` | 终审收档、证据齐备、归档提交 |
| 待审查 | INDEX 行；台账有 `交付` 行 | 终审收档、证据齐备、归档提交 |
| 挂起 | INDEX 行；下面三个字段 | 终审收档、证据齐备 |
| 通过 | 完成谓词的五个源 | 无 |

轮次宇宙：本机有 `collab/INDEX.md` 时，每一行都入宇宙；Git 记录里多出来的编号也入宇宙。
克隆没有 `collab/`、也没有记录文件时，宇宙为空，rc=0，输出 `rounds=0 source=collab-absent`。
这不是 `unknown`。`collab/` 不在，不能单独把一个已有 Git 记录的轮打成 `unknown`。

## 完成谓词

五源一致才是 `consistent`。缺一不可，互相矛盾也不行。

| 源 | 成立 |
|---|---|
| INDEX 状态 | 词是 `通过` |
| 台账终态行 | 有轮级通过词：动作是 `轮通过` 或 `轮闭合`，或动作是 `补注` 且结果含 `轮通过` |
| 轮级终态行 | 角色是 dsh，并且满足上一行。阶段级 `终审` / `收档` 不算 |
| 证据清单 | 清单里每一项都有内容哈希、结构摘要，或一个允许的 absent 词 |
| 归档提交 | 记录里的提交对象存在，并且从被审计的分支能走到 |

谓词版本 v2。v1 把末条生命周期行的 `闭合`，或 dsh 的 `终审`/`闭合` 且结果含 `收档`，当成整轮闭合。
多批轮的阶段收档因此被误判成轮闭合，实测 7 轮不一致（R18、R55、R57、R59、R63、R73、R74）。
v2 的轮级终态只认三个词：`轮通过`、`轮挂起`、`轮闭合`。`终审` 和结果里的 `收档` 只是阶段记录。

`轮通过` 与 `轮闭合` 表示轮已通过。`轮挂起` 表示挂起终态，不把轮标成通过。
动作 `补注` 且结果含 `轮通过`，与 `轮通过` 相同。
旧动作 `闭合` 只在 INDEX 已经是 `通过` 时保留为历史轮通过。
INDEX 仍是 `待开发`、`开发中`、`待审查` 或 `挂起` 时，`闭合` 不算整轮闭合。

生命周期动作算 `领取`、`交付`、`闭合`、`挂起`、`终审`、`补注`、`轮通过`、`轮闭合`、`轮挂起`。
终态判断看这些行里有没有轮级通过词，不要求它是最后一行。`终审` 不参与。

铁律：`not-yet` 只对未闭合轮成立。已经按轮级通过词闭合，就不能再报 `not-yet`。
INDEX 写着 `开发中`、`待开发`、`待审查` 或 `挂起`，而台账已有轮级通过词，直接 `inconsistent`，rc=1。
旧式 `闭合` 配上仍开放的 INDEX，不是这种冲突。

交叉优先：INDEX 是上面五个合法词，但和轮级通过事实冲突，判 `inconsistent`。
没有这种活冲突时，旧词（`返工`、`已提交`、`执行中`）或证据制度之前的缺口，才判 `nonconforming`。
旧词不改判成 `inconsistent`。未闭合的挂起，即使中途有过批级收档，仍只走挂起谓词。

## 挂起谓词

挂起不是失败，也不是未完成。三字段都要能解析：

| 字段 | 成立 |
|---|---|
| 挂起原因 | 非空 |
| 恢复条件 | 非空 |
| 挂起起始时间 | `YYYY-MM-DD` 或带时区的 `YYYY-MM-DDThh:mm±hhmm` |

台账那一行写成：`挂起原因=<非空>；恢复条件=<非空>；挂起起始=<时间>`。
三字段齐，结论是 `not-yet`，rc=0。缺任何一项，是 `unknown`，rc=2，指名缺的字段。
这是数据缺失，不是判定冲突。

同一轮又有轮级通过词，则是 `inconsistent`，不是 `unknown`。
阶段级 `终审` / `收档` 不构成这个冲突。

进 Git 的记录只复制这三个字段。字段撞上隐私模式时，公开记录改记结构摘要，本机审计仍读 `collab/`。
克隆里两边都解析不了，才是 `unknown`，源名写 `suspend-fields`。

## unknown 谓词

该有源缺失，或在但解析不了，结论是 `unknown`，rc=2。每一条输出：

```text
ROUND-UNKNOWN <轮次> source=<源名>
```

源名只用：`index`、`request`、`ledger-row`、`ledger-terminal`、`dsh-close`、`evidence`、`archive-commit`、`suspend-reason`、`suspend-resume`、`suspend-start`、`suspend-fields`。

`AUDITOR-ERROR` 是工具坏了，不是轮次数据缺。rc=3，输出：

```text
AUDITOR-ERROR <原因>
```

不写轮次编号，不把工具故障算进该轮的 `unknown`。

## 哈希分层

| 对象 | 公开记录 |
|---|---|
| 私有且不超过 4096 字节 | 结构摘要：相对路径、字节数、类型。不记内容哈希 |
| 私有且超过 4096 字节 | 同样只记结构摘要。长正文的哈希也不进公开记录 |
| 非私有证据 | 内容的 sha256 |

4096 是 v1 的短文件界。要改就改本规格，审计器不另定。
类型取扩展名；没有扩展名就记 `none`。结构摘要不含正文，避免短文件被字典反推。
`collab/` 下的文件都算私有。

STATUS.md 不是证据、不参与判定、check 不读它；rounds-manifest.py gen 显式跳过、不入清单。它是给人看的摘要，唯一依据是它指向的台账行；不把摘要变成第三个真相源。

## 裁决词表 v1

一行的结果里出现下面任一词，就是一次返工命中：

`发回修正`、`需修改`、`有条件通过`、`返工`、`未通过`、`不通过`

同一行里多个词只算一次。P1 或 P2 是实质返工。P3 是可选 nit，不计数。
`有条件通过` 即使没写 P1，也算一次实质返工。

计数单位是阶段，不是整轮。一个阶段里实质返工超过 2 次就停。
台账写明「为什么卡住」。不停就开下一阶段。P3 不把次数顶过 2。

## nonconforming

历史轮不合上面的新谓词时，不改旧文，输出：

```text
ROUND-NONCONFORMING <轮次> reason=<原因> ruling=<待裁定|已裁定>
```

rc=1。原因要具体到哪一条谓词。裁定状态只有 `待裁定` 和 `已裁定`。
`已裁定` 必须在 `docs/project/round-lifecycle-rulings.tsv` 有矫正行。
该表的列是 `round_id`、`reason`、`status`、`correction`。单元格不放私有内容。

本规格生效前已闭合、又没有记录行的轮，原因用 `pre-evidence-institution`，裁定状态先写 `待裁定`。
这不是 `unknown`，也不自动算 `consistent`。

裁定表把该原因写成 `已裁定`，且矫正列是 `absent=pre-evidence-institution` 时，这轮豁免。
INDEX 必须是 `通过`，并且没有归档记录。输出 `ROUND-EXEMPT`，rc 不算 1。
这仍不是 `consistent`。全量审计另打一行 `evidence_missing=<轮数>`，留给阶段 5。

## absent 词表

证据项可以缺，但只能用这三个词：

| 词 | 含义 |
|---|---|
| `pre-evidence-institution` | 这轮闭合时还没有证据清单制度 |
| `artifact-volatile` | 产物不稳定，例如两次构建字节不同、临时日志 |
| `deliberately-kept-out` | 故意不公开，包括 `collab/` 和只留在本机的状态 |

别的解释无效。无效解释不把该项变成已齐，该有源仍按 `unknown` 或 `inconsistent` 处理。


## 证据链与信任根

`python3 tools/internal/audit-rounds.py verify-commit <commit|R##>` 只读该提交里的 `docs/project/rounds/rounds-manifest.json`。不读工作区里后来改过的那份。`R##` 有归档提交就用那一笔，否则用 `HEAD`，并且只核对该轮的文件。

本机有 `collab/`：对清单里每一条声称的 sha256，用该提交中的文件重算。对不上则 rc=1，写出路径、声称哈希、实测哈希。`collab/` 路径不得携带内容哈希；写了就按结构失败，不把私有正文哈希送进公开清单。

没有 `collab/`（普通克隆、sparse checkout、CI）：不重哈希。只核对清单结构自洽，并原样写出「证据本体不在本地、内容不可核对」。结构通过也不是内容通过。输出含 `content_verified=no`。

哈希一致只说明该提交里的字节和清单声称一致。它不说明内容为真。信任根是提交者。

`collab/` 不进 Git，也不能进 CI。CI 只跑上面的结构校验。本地 `check` 在有 `collab/` 时用同一套哈希不符输出，拦住工作区清单撒谎。提交前跑 `verify-commit HEAD`。提交前门禁另跑 `check --all`（有 `collab/` 时），见 [multiagent-collab.md](multiagent-collab.md) §六/§七。

## 阶段 5 留位

挂起轮的完成率分母有两套，以后的报告两套都要能算，头部写明这一次用的是哪一套：

| 口径 | 分母 |
|---|---|
| `suspended-excluded` | 只算已闭合轮。挂起不进分母 |
| `suspended-listed` | 已闭合轮加挂起轮。挂起另起一列，不并进通过数 |

证据缺失轮数单列：已裁定 `absent=pre-evidence-institution` 的轮。不并进通过数。
本阶段不定默认口径。

度量命令是 `python3 tools/internal/audit-rounds.py report`。只打到标准输出，不把台账正文写进 Git。

头部三行是 `predicate=v2`、`verdict_table=v1`、`generator_commit=` 加被读的那个提交。默认是 `HEAD`。解析不到提交就 `AUDITOR-ERROR`，不编造数字。

`report` 只读该提交里的清单、`round-records.tsv` 和裁定表。不读工作区 `collab/`。没有 `collab/` 也能出数。同一提交跑两次，输出逐字节相同。

清单 schema 是 `rounds-manifest/2`。生成器在每轮记下 `status`、`closed`、返工三项、`has_build_row`、`has_archive_row`、`judge`，以及能解析的 `build_time` / `archive_time`。`judge` 只来自 `audit-rounds.judge_label`。旧 schema 没有这些字段时，`report` 标 `not-snapshotted`，不回退去读活台账。

返工看结果格。裁决词表 v1 命中一行算一次。结果格含 `P3`，且不含 `P1`、`P2`、`有条件通过`，这行不计。含 `P1`、`P2` 或 `有条件通过` 的另计为实质返工。

闭合跨度从第一条含「建轮」的台账行，到最后一条动作是「终审」且同行含「收档」的行。缺任一行，或时间不可解析，记缺失。不拿目录日期填。这不是轮级闭合谓词。阶段级终审收档不把轮标成通过。

挂起数是 INDEX 里的 `挂起`。证据缺失轮数等于全量 `check` 的 `evidence_missing`。

两套分母都打印。`suspended-excluded` 的分母是已闭合轮：INDEX 为 `通过` 且轮通过谓词成立。INDEX 通过数另打 `index_passed`。两者不同就并列，不把差额藏进通过数。`suspended-listed` 再加挂起轮。完成率分子只算 `consistent`。豁免和挂起都不并进通过数。未闭合且未挂起的轮两边都不进。

`hashed=0` 表示公开清单没有可对的内容哈希。这是阶段 4 的空转，不是内容已核。
