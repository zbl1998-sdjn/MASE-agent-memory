# LongMemEval 阶段 2 结果报告：证据聚焦候选未获采用

任务：MASE-LME2-20261017-2020
日期：2026-10-17（时间均为 UTC）
状态：两次完整 DEV 评测、独立审计与拒绝决定均已完成；阶段 2 候选未采用，主项目保留阶段 1。

## 1. 结论与当前主项目状态

**阶段 2 没有测出整体准确率提升，因此没有把候选引擎、模式配置或便携启动配置应用到主项目。** 两次完整开发集配对测试分别为 V9 的 50→46/100、V10 的 48→47/100；V10 的知识更新题从 13→8/15，平均生成耗时增加 31.89%，所有生成调用的输入 token 合计增加 48.11%。已使用预定的两次完整 DEV 机会，最终决定为 `REJECTED_FOR_FIXED_RETEST_AND_MAIN`。[E01–E04]

`E:\MASE-demo` 保留阶段 1 的实现。只读核验确认阶段 2 快照中的 695 个原文件、HEAD、原始 Git index 及用户原有未提交修改保持一致，应用收据为 `READY_NOT_APPLIED`、`main_write_started=false`。准备好的复制工具只代表文件可校验，不能代替准确率接受决定。本阶段没有执行旧 400 题复测、对应 40 份匿名答案盲审、阶段 2 主项目应用或主项目完整质量门禁，也没有启用新 profile。[E04、E05]

阶段 1 先前的 400 题确认结果是 185→197/400，即 46.25%→49.25%，点估计 **+3 个百分点**；373 组配对 bootstrap 的 95% 区间约为 **[−1.23，+7.13] 个百分点**，跨越 0。它是保留下来的已有证据，不能写成“稳定提升已得到证明”，也不能与本阶段分数合并制造新提升。[E06]

## 2. 如何比较，分数代表什么

A 是阶段 1 已集成版本，B 是阶段 2 候选。每个完整轮次都重新生成同一批固定 100 个 DEV 问题的 A、B 回答，并逐题配对；没有拿上一轮的回答充当新基线。生成使用同一任务服务生命周期内的本地 `qwen2.5:7b`，固定 `num_ctx=16384`、seed 42、temperature 0。V9、V10 共用相同 profile；没有把更大生成模型的收益算成引擎收益。[E01、E07、E08]

评分使用本地 `qwen3:14b` 和冻结的官方评价提示，每份回答评分一次。这里报告的是 **官方提示下的本地代理评分**，没有调用 GPT-4o 官方评分服务，不能称为官方等价准确率。传给生成入口的载荷只含问题、参考时间、匿名会话标识及角色/正文/日期等白名单字段，不提供标准答案或题型标签；这描述的是输入载荷隔离，并不表示进程无法访问文件系统。实验固定题型路由与 verification 为 0，两侧共用 source-only 清洗和最终回答提示。[E01、E07、E09]

每轮分母固定 100；失败生成也应保留并计入原规则，本次两侧生成错误均为 0。主区间采用 93 个会话关联组的整体配对 bootstrap：86 个单题组、7 个双题组，重复 10,000 次，seed 20261017。这个区间反映组间抽样不确定性，不能校正代理评分器自身的错误，也不消除反复查看 DEV 后选择方案的影响。[E01、E09]

这 100 题已经用于开发，后续原计划的 400 题也在阶段 1 有历史暴露，因此即使执行也应称为固定复测，不能称为新 holdout。本阶段没有执行该 400 题复测。阶段 1 两侧共同采用的提示与 source-only 答案清洗收益未单独量化；阶段 2 同样不能把这些共同层的效果归因给新增 focus。[E06–E09]

## 3. 两次完整 DEV 结果

| 完整轮次 | A 正确数 | B 正确数 | B 改善 / 退步 | 共同正确 / 共同错误 | 配对差值 | 组 bootstrap 95% 区间 |
|---|---:|---:|---:|---:|---:|---|
| V9，dev-v9-round1 | 50/100 | 46/100 | 10 / 14 | 36 / 40 | −4.00 pp | [−13.54，+5.21] pp |
| V10，dev-v10-round2 | 48/100 | 47/100 | 13 / 14 | 34 / 39 | −1.00 pp | [−11.00，+9.09] pp |

两轮点估计都为负，区间都跨 0。这不足以证明该方法必然损害准确率，但没有形成支持采用的证据。**不能把跨轮 B 的 46→47 写成净提升**，因为同期重新生成的 A 也从 50 变成 48；有效比较是每轮内部的配对差值。[E01、E02、E09]

V10 六个互斥题型如下，题型仅供评分后的分析：

| 题型 | 题数 | A | B |
|---|---:|---:|---:|
| 知识更新 | 15 | 13 | 8 |
| 多会话 | 27 | 7 | 8 |
| 单会话：助手信息 | 11 | 7 | 9 |
| 单会话：偏好 | 6 | 3 | 2 |
| 单会话：用户信息 | 14 | 10 | 12 |
| 时间推理 | 27 | 8 | 8 |

知识更新的净损失为 5 题；若按原配对标签细分，是 6 题 A 独过、1 题 B 独过。可回答题另为 43→42/94，拒答题为 5→5/6；这两个统计维度与上表重叠，不能再次相加。小题型分母不足以支撑泛化能力的单独结论。[E01、E02]

## 4. 做了什么，以及为什么仍未通过

早期候选尝试让模型提取带原文引用的事实，再由代码执行受限运算。短合成金额例能够工作，但长记忆输入中出现引用复制、来源编号、角色、JSON 输出长度等问题；普通查找题也常常没有应执行的运算。V9 因此改为“模型只选择 E-ID，代码回填完整原文邻接窗口”。它没有生成一份可自由改写事实的摘要，也没有直接替换最终答案。[E10、E11]

V9/V10 的 focus 输出只有 `schema` 和至多 6 个唯一 `evidence_ids`。程序核验来源、合并同源重叠窗口，并附上日期、角色、行及偏移元数据；补充段明确说明它是不完整的原文选段，不是已验证结论或完整事件集合。原 reader 的完整 source 字符串保留，补充段连标题不超过 3,000 字符；提取请求不超过 24,000 字符，提取输出上限 2,048 token，最终回答上限仍为 320 token。旧算术分支及严格校验保留，focus 模式没有把原文选段冠以“计算已验证”的名称。[E08、E12、E13]

首轮诊断显示，知识更新退步主要涉及旧状态或不适用时间的选段，相关正确支持仍可在实际输入中看到；被检查的七个更新退步案例没有因 note 窗口预算而被省略。最终回答提示原本已要求采用适用的明确更新，额外突出旧记录仍可能干扰阅读。这是输入、选段和回答之间的观察性机制证据，不能证明模型内部的因果过程。[E14]

V10 做了两个通用修正：选择提示要求对齐人物、对象、属性、事件状态和问题时间边界；同时只允许选择本次实际展示目录中的 ID。引擎在真实调用前从唯一 user JSON 的 `sources/windows/segments.evidence_id` 元数据构造集合，忽略正文中的假 ID；focus 显式传入集合，空集合也不放宽，任何越界引用整包回退。新提示会占用同一 24,000 字符预算，因而也可能改变窗口组合；其影响没有与可见 ID 校验单独拆开量化。[E12、E13]

V10 的 100 个实际请求及原文补充交付独审通过：82 次添加 focus、0 次添加计算、18 次空选择回退；输出或交付的未展示 ID 均为 0。但 82 次成功添加并不是 82 题答对，知识更新仍然 13→8/15。冻结 worker 没有直接记录运行时 `presented_evidence_ids` 参数集合；证据来自实际结构化目录、已审冻结传参路径及显式集合的纯函数回放，不能夸大成直接捕获该参数。[E02]

V10 的有限诊断确认 27 对实际 A/B source 全文相同，82 个 note 的 omitted 均为 0。证据层次分别为 3 题由 root 助手直接阅读、5 题短数值/日期定位、1 题历史语义审查加当前来源字面等同性、4 题既有答案与选段原样对应、14 题仅有结构记录；**没有完成全部 27 题新的逐段语义核对**。首轮七个更新退步中，两题本轮共同正确、五题仍退，另新增一题退步。已定位线索仍涉及旧状态或不适用的事件时间；其中一处较新事实只有邻接文字，没有自己的可选 E-ID，不能把“模型看见”与“目录可独立选择”混为一谈。[E15]

助手直接阅读的两个退步样例分别是：计算题的焦点偏向通用房产税建议，没有突出所需金额；平台比较只突出一侧增量，遗漏另一侧比较量。另一条改善样例正确排除了不应计入的项目，但其 note 仍夹有无关建议。因此个别改善也不能证明整段焦点都相关。这三项观察与程序的短值命中核验分别记录，没有据此推断全部错误的机制。[E15]

一次批量全文输出被自动审批拒绝，命令未执行，也没有换渠道重放。后续只保留本地完整材料，返回必要元数据、短摘及有限观察，未重判或修改原分。完整生成和评分的独立审计不受这一诊断输出限制影响。[E02、E15]

## 5. 时间、token 与长度限制

| 指标，V10 全部 100 题 | A | B | 变化 |
|---|---:|---:|---:|
| 每题平均生成耗时 | 7.3496 秒 | 9.6934 秒 | +31.89% |
| 每题耗时中位数 | 7.5235 秒 | 9.6603 秒 | 增加 |
| 每题耗时 p95 | 10.8194 秒 | 13.7519 秒 | 增加 |
| 每题实际生成调用 | 4 | 5 | +25% |
| 全部生成调用输入 token 总和 | 1,263,909 | 1,871,940 | +48.11% |
| 最终 executor 输入 token 总和 | 1,194,649 | 1,218,767 | +2.02% |
| 全部生成调用输出 token 总和 | 13,894 | 15,877 | 增加 |

新增提取调用输入合计 583,913 token，是额外成本的主要部分。所有调用输入总和并不是单次上下文长度。V9 平均耗时也从 7.3283 秒升到 9.5464 秒。这些是本机本次运行的耗时和 token 记录，没有换算成电费、云账单或其他机器性能。[E01、E07]

V9 有两次 B 最终回答触及 320 token 输出上限；V10 为 A 一次、B 零次，全部保留在分母内。两轮完整 DEV 的新增输入 WARN 均为 0；输出长度停止不能写成输入截断。更早 V6 技术批次的上下文滑移记录也原样保留，不能用后来的零 WARN 擦掉历史限制。[E01、E02、E07、E10、E14]

## 6. 保留了全部尝试，而不是只展示可用案例

| 技术批次 | 规模 | B 端技术结果 |
|---|---|---|
| V4 | 20 题配对，40 份回答 | 15 invalid、5 unsupported，0 补充 |
| V6 | 同一技术子集，40 份回答 | 19 invalid、1 unsupported，0 补充 |
| V8 | 同一技术子集，40 份回答 | 4 invalid、16 unsupported，0 补充 |
| V9 | 同一技术子集，40 份回答 | 12 focus、0 计算、8 回退 |

这是四个技术批次的 160 份回答，不能称为 160 个独立问题的准确率。另有两次独立短合成模型调用：普通 JSON 金额格式验证得到 25.75 USD；结构化 schema 传输验证得到 38.3 USD，后者实际使用冻结 V6 源码配 V7 schema。它们证明有限短例的传输和校验可工作，既不是基准准确率，也不能证明后端执行了 schema 的每项限制。[E10、E11]

最后候选只包含 2 个生产文件和 2 个测试文件，均留在隔离树。V10 组合测试 116/116 通过，保留原 107 个并新增 9 个；纯模块测试 122/122 通过，保留原 118 个并新增 4 个，相关 Ruff 与 mypy 通过。这些验证接口、门控、引用和回退等工程契约，**不能当成最终回答准确率**。本阶段未执行主项目 full gate；阶段 1 已通过的 1,363 个 Python 与 44 个前端测试也不属于阶段 2 的新验证。[E06、E12、E13]

| 隔离候选目标 | 冻结源位置（相对于 R2） |
|---|---|
| `src/mase/engine_execution.py` | `engine-implementation/v10/engine_execution.py` |
| `src/mase/grounded_operations.py`（新增） | `reasoning-implementation/v10/grounded_operations.py` |
| `tests/test_grounded_operations_execution.py`（新增） | `engine-implementation/v10/test_grounded_operations_execution.py` |
| `tests/test_grounded_operations.py`（新增） | `reasoning-implementation/v10/test_grounded_operations.py` |

## 7. 使用、复核与后续边界

主项目继续使用阶段 1 的长记忆路径：source-only 上下文、来源与时间信息、无 ledger 答案覆盖的格式提取，以及保留的显式兼容模式。实际走哪条路径仍取决于运行场景、配置及 CLI 环境；不能把实验中固定的路由关闭、verification 关闭等设置说成用户日常配置已经自动改变。阶段 2 的 `MASE_GROUNDED_OPERATIONS=1`、显式 `grounded_evidence` 模式、focus schema 和 `evidence_focus=true` 没有在主项目启用。[E05、E06、E08]

便携 profile、启动说明、主应用工具和 400 题盲审导出器都只保持准备状态。原任务服务 `127.0.0.1:11441` 已在 14:00:37 UTC 按属主核验停止，卸载当时任务模型 `qwen3:14b`，端口关闭；没有修改用户 `config.json` 或另启常驻服务。旧实验脚本绑定冻结树、profile、计划和新 stage 目录，不能覆盖已完成目录，也不能在服务关闭后直接运行便声称复现完成。标准 benchmark CLI 具有自身默认参数，不等于本次配对审计入口。[E04、E16、E17]

两次完整 DEV 的 A/B 原回答已各按官方 `question_id/hypothesis` 格式导出，共 4 个 JSONL、每个 100 行；各轮独立保存，原回答、原本地标签不变，没有跨轮拼接择优，也没有执行官方 GPT-4o 重评。[E18]

本轮留下的最直接结论是：来源一致且结构合法的焦点选段，并不保证突出的是适用、完整、足以回答问题的证据。若以后继续研究，应先解决更新状态和时间适用性的选证干扰，并用另外预先声明的数据与调用预算验证；本次不再追加第三轮 DEV 或用旧 400 题寻找有利结果。阶段 1 已披露的代理评分、历史暴露、输入裁剪和既有派生实体尾注限制继续有效；存储文本与偏移核验不等于所有内容均为未经派生的原始对话。[E04、E06、E14]

## 8. 核心证据索引

R2 = `E:\MASE-runs\longmemeval2-20261017-2020`
R1 = `E:\MASE-runs\longmemeval-20261017-1533`
完整绝对路径、文件大小和 SHA-256 见 `R2/phase2-final-report/evidence-index.json`；机器可读数值见 `R2/phase2-final-report/results.json`；报告包冻结记录见 `R2/phase2-final-report/manifest.json`。这些附件保留于上述实验目录，主项目 docs 中的正文副本并不意味着附件也被复制到 docs。

| 编号 | 证据入口 |
|---|---|
| E01 | R2/`dev-v10-round2/complete-stage-digest.json`：完整得分、配对区间与成本摘要 |
| E02 | R2/`review/phase2-dev-v10-round2-final-review.json`，并引用 generation-audit 与 judge-audit |
| E03 | R2/`candidate-v9/development-decision.json` |
| E04 | R2/`candidate-v10/development-decision.json` |
| E05 | R2/`main-apply-prepared/runs/20261017T135611Z-9b92b6d9/execution-manifest.json` |
| E06 | R1/`final-results/summary.json`；主项目 `docs/LONGMEMEVAL_OPTIMIZATION_20261017.md` |
| E07 | R2/`dev-v9-round1/runtime-summary.json`、`development-review-v9-prepared/completed/summary.json` |
| E08 | R2/`profile-v9-prepared/qwen25_7b_paired_v9.json`、`phase2-experiment-plan.json` |
| E09 | 两轮 `run-protocol.json`、`judge-qwen3-14b/protocol.json`、原评分汇总；V10 `server_audits/dev-v10-round2/after/snapshot.json` 与 orchestration |
| E10 | R2 下 `dev-technical-v4/v6/v8/v9` 各自独立的 `runtime-summary.json` 与 `run-protocol.json` |
| E11 | R2/`synthetic-format-probe-v1/result.json`、`synthetic-schema-transport-v7/result.json` |
| E12 | R2/`engine-implementation/v10/manifest-pure-v10.json`、`reasoning-implementation/v10/manifest.json` |
| E13 | R2/`review/phase2-candidate-v10-final-review.json`、`review/phase2-candidate-v10-assembly-review.json`、`candidate-v10/assembly.json` |
| E14 | R2/`engine-implementation/dev-v9-regression-analysis/report.zh.md` 与该目录证据、manifest |
| E15 | R2/`development-review-v10-prepared/completed/manifest.json`；R2/`development-review-v10-prepared/diagnosis/` 下的 `report.zh.md`、`findings.json`、`findings-manifest.json` 与有限核验/审批拒绝收据 |
| E16 | R2/`service-shutdown.json` |
| E17 | R2/`phase2-final-report-prepared/methodology.zh.md`、`v10-addendum.zh.md`；盲审准备包 `blind-review-prepared-v10/manifest.json` |
| E18 | R2/`final-results-prepared/exported/dev-v9-round1/manifest.json` 与 `dev-v10-round2/manifest.json`，其中逐项列出四份 hypotheses 的 SHA |

本报告整理已完成的两轮配对结果、有限诊断和未采用决定。没有新增模型调用、改写原评分或把未运行的复测与门禁写成已完成。
