# MASE LongMemEval 阶段 1：优化、实测与复现结果报告

日期：2026-10-17
项目：`E:\MASE-demo`
评测根：`E:\MASE-runs\longmemeval-20261017-1533`

**阶段 1 已完成主项目集成。完整确认集的本地代理准确率从 185/400 提升到 197/400，增加 3.00 个百分点；配对置信区间仍跨过零，因此目前能确认的是本轮平均分提高，尚不能确认稳定提分。** 每题平均耗时增加约 5.72%，最终回答输入 token 增加约 9.48%。主项目原 full quality gate 的 11 步全部通过，Python 1,363 项、前端 44 项通过。准确率与工程检查分别报告。〔E01、E27、E33–E37〕

## 1. 本次比较的范围

A 是**共同清洗后的旧上下文选择器**，B 是同条件下的新来源片段选择器。两侧共同禁用旧派生答案扫描，共用 source-only 提示、答案提取、稳定检索词排序及来源正确性修复。A/B 差值主要衡量这一共同条件下上下文选择与组织的变化；共同提示、答案清洗和其他修复各自带来的收益**未单独量化**。不能拿本次成绩与旧 substring 分数、换模型结果或不同服务生命周期的历史成绩直接相减。〔E06–E14、E30〕

数据采用官方 cleaned LongMemEval-S 的固定版本：500 问，开发 100 问、预留确认 400 问，按题型、拒答及共享证据问题组划分。该公开数据在项目历史中已有接触，确认集是本任务内预留，不能称为从未见过的数据。全 500 汇总包含开发题，只作描述性统计。旧诊断轮 `dev-source-v3` 的 36→49 保留原件，但因检索受 Python hash seed 影响，不进入本次最终导出；没有从多轮中挑选单题最佳答案。〔E01、E04–E08、E29〕

生成侧始终使用本地 **qwen2.5:7b**，ctx=16,384、temperature=0、seed=42，同一私有 Ollama 生命周期、交替 AB/BA、串行调用，每题独立数据库。传给生成的载荷只包含问题、参考日期、完整历史的 role/content、日期及不透明会话 ID，不含参考答案、题型、answer_session_ids 或 has_answer。这是载荷隔离，不是宣称文件系统权限使生成进程无法访问其他文件。〔E05–E13〕

评分另用本地 **qwen3:14b**，固定官方题型提示，ctx=8,192、输出上限 10、think=false，全部答案逐条盲评一次。指标名称为“**官方提示的本地评分模型代理准确率**”。官方推荐命令使用 GPT-4o；本轮没有执行该外部评分，不能称为官方 GPT-4o 分数或与官方榜单直接等价。〔E15–E21、E27；官方说明见文末〕

## 2. 最终回答结果

| 数据范围 | A 正确数 / 比例 | B 正确数 / 比例 | B−A | 按共享证据组配对的 95% 区间 |
|---|---:|---:|---:|---:|
| 开发 100 问 | 44/100，44.00% | 49/100，49.00% | +5.00 个百分点 | −3.88 至 +13.54 个百分点 |
| **主确认 400 问** | **185/400，46.25%** | **197/400，49.25%** | **+3.00 个百分点** | **−1.23 至 +7.13 个百分点** |
| 全 500 问，含开发题 | 229/500，45.80% | 246/500，49.20% | +3.40 个百分点 | −0.21 至 +7.07 个百分点 |

确认集配对结果为：B 独胜 **42** 问、A 独胜 **30** 问、共同正确 **155** 问、共同错误 **173** 问。区间按 373 个问题组、10,000 次配对 bootstrap、固定 seed=20261017 计算；开发集 93 组，全 500 为 466 组。区间以本次记录的答案和本地标签为条件，不包含再次解码的波动或评分器系统偏差。固定 seed 不保证本地服务逐次回答完全一致。〔E01、E20–E21、E27、E29〕

确认集的各题型结果如下：

| 题型 | A | B |
|---|---:|---:|
| 知识更新 | 43/63 | 47/63 |
| 单会话助手信息 | 41/45 | 42/45 |
| 单会话用户信息 | 40/56 | 43/56 |
| 偏好 | 5/24 | 8/24 |
| 多会话推理 | 27/106 | 28/106 |
| 时间推理 | 29/106 | 29/106 |
| 拒答切分，与上述题型重叠 | 21/24 | 21/24 |

**多会话和时间推理仍是主要短板。** 多会话在开发集从 10/27 回退到 7/27，完整确认集只多对一问；全 500 描述性结果仍从 37/133 回退到 35/133。时间推理在确认集没有净提升。偏好虽然改善，B 在确认集也只有 8/24。不能把总分的小幅上升推广为每种记忆能力都提高。〔E01〕

独立审查核对了全确认集 800 个题侧输出、3,200 次真实生成调用、全部 800 次评分及最终导出。另有 20 问、40 个匿名答案的独立助手 rubric 复核，与本地 judge 有 39/40 一致；这不是人工校准或全量官方认证，原分没有因复核而修改。〔E26–E29〕

## 3. 上下文覆盖与实际成本

只读覆盖分析检查了确认集的 **719 个已标记完整 turn**：在构建器捕获的上下文中，A 完整保留 577 个，B 完整保留 609 个；仅 A 完整 44 个，仅 B 完整 76 个，两侧均不完整 66 个。16 问没有此类标签。这个指标支持“捕获上下文的粗粒度支持覆盖增加”，**不是答案准确率、证据充分性或模型实际收到的 token 范围证明**。部分 turn 未完整保留也可能已经包含所需短片段。〔E47–E49〕

| 确认集每题指标 | A | B | 解释 |
|---|---:|---:|---|
| 流水线平均墙钟时间 | 7.932 秒 | 8.386 秒 | B 增加 5.72% |
| 墙钟 P95 | 9.682 秒 | 10.176 秒 | 本机本次记录 |
| 最终 executor 平均输入 tokens | 10,848.825 | 11,877.120 | B 增加 9.48% |
| 最终 executor 平均输出 tokens | 56.573 | 55.760 | 输出上限相同 |
| 每题真实生成调用 | 4 | 4 | 没有增加调用次数 |
| 最终回答触及输出长度上限 | 8/400 | 9/400 | 保留原回答，未补答 |

四次生成调用依次是路由、查询改写、多路检索的 HyDE 关键词辅助、最终 executor；前三次实际上限均 128 tokens，最后一次 320。全部都是同一个 7B 模型，不含额外 notetaking 模型调用，也未在本对照中开启 verify 或题型 split。开发加确认共 4,000 次生成调用、1,000 次独立本地判分调用；这些是本轮两个最终阶段的数量，不含保留的早期诊断或准备探针。上述 +9.48% 特指 executor 输入，不能写成所有调用 token 总量增长。〔E09–E14、E22–E27、E53〕

### 必须保留的两项限制

**字符预算仍可能触发服务裁剪。** A 侧有两次最终调用的原输入为 16,853、16,836 tokens，在 Ollama 包装层缩到 8,194。实际参数仍是 ctx=16,384，8,194 来自该版本的溢出后裁剪公式。底层接收到的已是缩短输入，所以后续 slot 的 truncated=0 和正常 stop 不等于原输入完整。两条警告已经定位并保留；没有选择性重跑，也没有计算它们对提分的因果贡献。〔E42–E46〕

**source-only 不是“每个字都来自原始对话”的保证。** 当候选 summary 为空时，新 builder 可能保留存储文本中既有的派生实体尾注 `Entities:`。本确认集有 1,583 条来源行、389 问存在该尾注；B 有 74 段 span、69 问触及它，共 1,110 个派生字符。15,741 段 B span 的审计证明存储文本与 offset/来源标签一致，未认证实体语义，也不能把全部 span 称为原始 turn。完整 turn 覆盖匹配只在原始前缀内进行，尾注不计为支持命中。〔E26、E47–E49、E54〕

## 4. 已集成的 9 个生产文件

以下路径均位于 `E:\MASE-demo`。19 文件的原字节备份、8 项新增缺失记录、当前 SHA 和来源工作树绝对路径保存在最终文件索引及集成包中。〔E30–E32〕

| 生产路径 | 改变及用途 |
|---|---|
| src/mase/source_memory_context.py（新） | 在统一预算内选择带角色、会话、日期和位置的来源片段；按实际来源时间组织证据。 |
| src/mase/fact_sheet_long_memory.py | 长记忆默认接入新上下文，保留明确的旧格式兼容入口。 |
| src/mase/source_grounded_generation.py（新） | 通用证据回答提示，处理知识更新、时间锚点与信息不足；只移除纯外层包装。 |
| src/mase/answer_normalization.py | 新路径绕过旧账本及题面答案覆盖；有额外限定字段的 JSON 保留完整。 |
| src/mase/engine_execution.py | 默认回答及回退共用证据提示；selector 尊重明确的协作配置。 |
| src/mase/benchmark_notetaker.py | 对同长度检索词稳定排序，降低不同 hash seed 导致的顺序差异。 |
| benchmarks/adapters.py | 完整 haystack 优先；focused-only 如实标识；以 None 判断回退，保留 0、False 等值。 |
| benchmarks/registry.py | 明确指定的本地路径缺失时立即失败，不静默换成远程数据。 |
| benchmarks/runner.py | 孤立助手消息保留自身来源，不把不同已知会话错误配成一轮对话。 |

输入边界修复也改善以后正常复测的可靠性；本轮使用已白名单化的完整官方历史，不能把这些边界测试或公共修复算作 A/B 准确率增益。

### 10 个测试文件

| tests/ 下的文件 | 验证内容或调整原因 |
|---|---|
| test_source_grounded_generation.py（新） | 27 项提示、开关和语义保真提取契约。 |
| test_source_grounded_collaboration_config.py（新） | 18 项默认关闭、显式开启/关闭与别名优先级。 |
| test_source_memory_context.py（新） | 27 项上下文、预算和来源契约。 |
| test_longmemeval_input_boundaries.py（新） | 32 项输入优先级、假值答案与路径边界。 |
| test_benchmark_term_determinism.py（新） | 三个独立解释器中的真实 SQLite/FTS 顺序核对。 |
| test_benchmark_history_provenance.py（新） | 7 项实际入库和回读来源边界。 |
| test_engine_execution_and_runtime.py | fake 接受真实系统提示参数，继续验证默认新路径及回退。 |
| test_benchmark_runner_registry_more.py | 默认数据加载测试改传 None；显式缺失路径另有反例。 |
| test_context_budget.py | 一项旧 scan-guidance 格式契约局部明确启用 legacy。 |
| test_long_context_disambiguation.py | 41 个函数、67 个旧格式案例局部启用 legacy；保留原断言、标签和参数。 |

主项目已实际通过未修改的 `scripts/quality_gate.py --level full`：11 步，60.072 秒，返回码均为 0，Python 1,363 项、前端 44 项通过，无 Python 失败、错误或跳过。独立审查确认 19 个目标文件、675 个非目标原文件、HEAD 和 git index 的保留情况，并核对实际导入来自主项目。网络限制是测试进程 guard/offline 配置，不是操作系统级防火墙。工程检查成功不构成统计提分证明。〔E33–E37〕

## 5. 日常启用与本实验的区别

当实际走 `long_memory/search_memory` 时，默认使用新上下文；相关长记忆回答默认 source-only。**默认关闭的是额外自动协作，不是 source-only。** 普通闲聊仍按路由执行。`MASE_LONG_MEMORY_SOURCE_ONLY=1` 可强制启用且优先于 legacy；单设 0 不关闭长记忆默认新路径。回到明确的旧格式兼容需要清除 source-only 真值并设 `MASE_LONG_MEMORY_LEGACY_CONTEXT=1`。〔E38–E39、E54〕

标准 benchmark CLI 不主动打开 qtype/verify，也不固定模型、provider 或 local-only；其 `--config` 是数据集配置，模型配置用 `MASE_CONFIG_PATH` 或构造参数。标准 Runner 会注入题型，现有部分分类器直接读取它，不全由 routing 开关门控。本实验则从载荷中移除题型，先清继承的 MASE 变量，再固定本地开关、检索策略、seed 和独立评分。完整 engine 与直接 executor 的协作配置还存在已记录的入口差异。因此标准 CLI 不能一条命令直接复现本 A/B。〔E10–E12、E38–E39〕

## 6. 复现与交付状态

本次私有服务已于 **09:07:00Z** 收尾，所有者核验后卸载模型、仅停止任务 PID，11441 监听已关闭；没有停止其他进程。旧 `start_private_ollama.ps1` 会写固定日志和 ownership，不能直接重跑覆盖本轮证据。〔E40–E41〕

复测前需由实验所有者准备**新的实验根、服务日志与 ownership**，保留冻结 A/B 工作树、输入、profile、脚本及本机现有模型，仍使用隔离端点 11441。同一复测内部共用一个服务生命周期；新的结果不能与本次答案拼接。准备完成后，已审入口的精确调用为：

~~~powershell
$lmeReproRoot = 'E:\MASE-runs\longmemeval-repro-20261017-01'
$lmeStage = 'repro-confirmation-' + [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss')
Set-Location -LiteralPath $lmeReproRoot
& 'C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe' -X utf8 "$lmeReproRoot\run_complete_stage.py" --stage $lmeStage --subset confirmation
if ($LASTEXITCODE -ne 0) { throw '保留失败阶段，不覆盖或选择性重试。' }
~~~

该命令不会启动服务；示例新根不是本任务已经创建的实验。入口只接受新 stage 和 dev/confirmation，完整 confirmation 为 400 问、800 个题侧输出及一次全部评分，不提供 limit、resume 或换 profile 参数。模型、digest、依赖文件、进程隔离和拒绝覆盖条件详见 `E:\MASE-runs\longmemeval-20261017-1533\final-report\reproduction.md`。既有 final-results 已完成并冻结，不应再运行固定导出器覆盖；本报告没有执行任何新模型调用或测试。〔E09–E12、E40–E41、E50–E51〕

用户已要求继续提高准确率，阶段 2 将在保留本阶段冻结代码、分数和日志的前提下继续。多会话证据聚合、时间推理、token 预算及派生尾注边界是当前结果指向的优先方向；本报告不包含尚未完成的阶段 2 结果。

## 7. 完整证据与官方来源

可复查索引位于：

- `E:\MASE-runs\longmemeval-20261017-1533\final-report\evaluation-file-index.md`：下列 E 编号、完整绝对路径及证据用途。
- 同目录 `evaluation-file-index.json`：核心证据的绝对路径、SHA/大小；19 个生产/测试文件前后 SHA 沿用已审集成索引。
- `E:\MASE-runs\longmemeval-20261017-1533\report-prepared\evaluation-file-index.json`：早先已审的开发阶段材料索引；确认阶段完整逐文件输入/输出 SHA 见 `final-results\manifest.json` 及各阶段 `run-protocol.json`。
- 同目录 `manifest.json`：本报告与附件的最终 SHA；评测原件保持原样。

数据固定 revision：`98d7416c24c778c2fee6e6f3006e7a073259d48f`；原文件 `longmemeval_s_cleaned.json` 的 SHA256 为 `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`。官方评分源码固定 commit 为 `d6dc8b50a2d9ac0c99485ea28fa5755c62414c34`。〔E04、E15–E17〕

官方资料：[LongMemEval 项目及评测说明](https://github.com/xiaowu0162/LongMemEval)、[本轮固定 cleaned 数据](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/tree/98d7416c24c778c2fee6e6f3006e7a073259d48f)、[固定官方评分源码](https://github.com/xiaowu0162/LongMemEval/blob/d6dc8b50a2d9ac0c99485ea28fa5755c62414c34/src/evaluation/evaluate_qa.py)、[Ollama 0.40.2 输入裁剪实现](https://github.com/ollama/ollama/blob/v0.40.2/llm/llama_server.go)。
