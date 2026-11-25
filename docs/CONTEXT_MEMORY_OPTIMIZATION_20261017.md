# MASE 记忆引擎与上下文优化记录

日期：2026-10-17。实现基线：`641d0682dc6d691dcc8149c2a291be4cfbc46ff9`。

本次改动围绕证据召回、上下文组装、事实生命周期和运行时兼容性。目标是在给定输入预算内保留更多可追溯的相关证据，避免范围外候选、旧事实和裁剪错误影响回答。没有修改模型本身的上下文窗口，也没有把确定性回归测试成绩解释为真实模型回答准确率。

## 1. 上下文预算与长记忆

新增 `src/mase/context_budget.py`，以完整证据块为选择单位。检索相关性决定选择先后，最终显示顺序保持时间线；装不下一个大块时继续尝试后续较小块。全文候选优先，同一来源的短摘录可以作为后备，只有成功选入后才去重。

长记忆 fact sheet 统一计算标题、来源标识、分隔符、scan 和 hybrid Evidence Pack 前缀的开销，生成后不再追加未计费内容。治理前缀本身超过预算时返回空包并记录原因。原文可完整装入时保留全文；超限时使用查询相关窗口，缺少字面命中则保留有界前缀和不重叠尾部。句界对齐只在切口附近 120 字符内收缩，防止稀疏标点吞掉证据。

其他修复包括保留长记忆中的 User 原话、Unicode 原始偏移、不同查询词的窗口覆盖、完整日期与会话标识，以及同一连续会话的邻近上下文。已被替代的原文明确标为历史证据。派生 ledger 只有在全部来源行的完整原文均实际可见时保留，单独存在同 ID 的摘录不足以证明派生结论。

### 预算接口

| 配置或参数 | 实际行为 |
|---|---|
| `char_budget` | 限制返回的完整 memory fact sheet 字符数；默认 220000 |
| `MASE_LOCAL_ONLY` / `MASE_LME_LOCAL_ONLY` | 长记忆路径将整个 sheet 字符上限收紧到 46000，重点记录最多 16 条 |
| `max_tokens` / `MASE_CONTEXT_TOKEN_BUDGET` | 可选的额外计数上限；同时受字符预算约束 |
| `token_counter` | 调用方提供与目标模型匹配的 tokenizer 计数函数 |
| 未传 `token_counter` | 以 UTF-8 字节数保守计数，诊断明确标为 `utf8_bytes_conservative`，不是服务商真实 token 用量 |
| `priority_order` | 保留检索排名用于选择，不改变最终时间线显示 |
| `leading_context` | 不可拆分的前缀，与正文共享同一预算 |

此预算只覆盖长记忆路径返回的 memory fact sheet，包括其中的 hybrid pack；不覆盖系统提示、当前问题和输出 token，也不自动约束普通非长记忆路径。调用方仍需为这些部分预留空间。块选择是确定性贪心策略，不保证组合意义上的最优装箱。

engine 的 trace `evidence_assessment.context_assembly` 记录 `used_chars`、`used_tokens`、计数方式、选中来源、遗漏原因、摘录来源和前缀是否纳入；诊断不另复制原文。

## 2. 检索范围和多轮召回

主检索、FTS、事件语义补召回和 ID 回读一致传递并校验 scope 与 thread hint。FTS 在 SQL 的候选 LIMIT 之前过滤 tenant、workspace、visibility、superseded 和 thread hint，避免范围外高排名记录先占满候选槽。thread hint 保持原来的四字段 Unicode 文本匹配语义。

多轮查询复用同一 retrieval plan 参数。去重身份包括来源、范围、行 ID 或实体事实的键值与版本信息，防止把同键不同版本事实误并为一条。`limit=0` 直接返回，负数明确拒绝。生成缓存避免命中时重复构造模型客户端，并隔离客户端工厂、配置和运行模式。

修复了真实 `ModelInterface.chat` 的参数契约和 Ollama `ChatResponse` / `Message` 对象读取，兼容既有字典和字符串适配器。回归使用本机 SDK 的实际响应类型及伪 transport，没有调用在线或本地真实模型。

## 3. 事实治理与时间

事实去重、替代和冲突身份包含 entity、claim type、scope、tenant、workspace、visibility。scope 在候选截断与 embedding 之前应用，回读、冲突和历史链再次验证。active 状态、有效期和合法已定位证据 span 在 Verified Top-K 之前检查；隔离候选有独立额度，缺失项只按真正可验证的覆盖计算。

审批拒绝负起点、零长度和反向 span。已拒绝、撤回或被替代的事实不再作为未解决冲突复活。有效期按实际 UTC 瞬间比较，legacy 无时区时间明确视为 UTC；单条读取、列表和批量过期使用 SQLite 时间规范化，避免正负时区偏移引发永久误过期。畸形有效期在证据注入层拒绝。

时间召回覆盖 today/yesterday、日历周/月、闰月边界及显式未来时间；“今晚”按查询参考时区的 18:00 至次日 00:00 处理。英文时间词使用边界匹配，避免 Chicago 等普通单词误触发。它仍是有限规则的时间理解，不是完整时间自然语言解析器。

scope 过滤是数据选择机制，不是认证或授权。当前 engine 默认使用本地范围；多租户服务还需由可信请求身份传入相应范围，不能把这些回归解释为已完成端到端租户权限系统。

## 4. 兼容性与测试时钟

统一内部 `mase` 导入路径，修复同一模块以 `src.mase` 和 `mase` 双重身份加载导致的类型检查阻塞。相关类型修复保留浮点评分、排序及正常返回值，没有新增 ignore 或放宽 mypy 配置。

staleness pressure 的 `now` 应同时控制造数和评估时钟。原脚本只按固定日期造数、用真实当前日期评估，跨月运行会把 fresh 样例误判过期。修复仅作用于 benchmark 的临时、可恢复时钟上下文，不改变生产 TTL。

## 5. 验证与证据

最终验收：已合入 `E:\MASE-demo`。原项目完整门禁通过，包含本机原有的 release-contract 步骤。

| 验证环境 | Python 测试 | 完整门禁 | 结果 |
|---|---:|---:|---|
| 隔离整合树 | 1228 | 10 项 | 全部通过 |
| 主项目，包含用户原有修改 | 1251 | 11 项 | 全部通过；0 failures / 0 errors / 0 skipped |

完整门禁覆盖 Ruff、mypy、release contract（主项目）、架构依赖、公共 API 文档、anti-overfit、治理评估、pytest fast，以及前端 typecheck / test / build。pytest 沿用项目的 `not integration and not slow` 范围，没有将真实模型集成测试包含在该数字里。

本次新增 185 个确定性回归 case：7 个新测试文件共 174 个，既有 engine 注入测试新增 3 个、staleness 测试新增 8 个。共交付 38 个源码、测试和说明文件的改动。

已完成的定向验证：初始上下文缺陷 20 项在原实现上失败；时间边界 12 项在原实现上失败；最新时区/摘录 18 项中 15 项在修复前失败、3 项原已通过。最新治理和上下文复核套件 105 项全部通过，两项独立审查阻断均已关闭。检索 v2 相关套件 122 项通过，包含 41 项新增回归；其中真实 SDK 和 FTS 候选挤占的 7 项先失败后通过。

证据目录：`E:\MASE-runs\context-20261017-0715`。重点文件：`final-boundary-before.log`、`final-boundary-fixed.log`、`retrieval-review-before.log`、`retrieval-review-suite.log`、`integrated-mypy.log`。最终证据为 `integrated-full-gate.log`、`main-full-gate-final.log`、`main-full-tests-final.xml`、`main-integration-result.json` 和 `context-memory-final-manifest.json`。

## 6. 使用现有运行配置

保留主项目已有 runtime profiles。`governed_local` 提供本地治理写入和 hybrid Evidence Pack 默认值；`semantic_local` 进一步开启语义发现、事件补召回、多轮查询和 judge，实际开销应按模型测量。profile 只有显式设置 `MASE_RUNTIME_PROFILE` 才激活，已有环境值优先；本次没有修改电脑持久环境变量。

可在正常启动项目的同一个 PowerShell 会话选择所需 profile，然后使用项目原有启动命令。长记忆 token 预算应根据目标模型的输入窗口、系统提示和输出预留确定；需要精确计数时通过函数接口传入匹配 tokenizer。

本轮没有迁移 schema、修改真实记忆库、调用真实模型、重启服务或进行云端性能评测。代码将在下一次正常加载时使用。真实模型准确率、延迟、长历史规模和完整外部 benchmark 的 A/B 结果仍需独立实测，不能从本次单元测试推导提升百分比。

## 7. 集成、环境修复与尚未量化的边界

主项目原有暂存内容保持一致。48 项非目标路径状态逐项校验；与本次重叠的 engine profile 激活和 BenchmarkNotetaker 显式 db_path 修改，已通过在临时副本中反向应用补丁验证原内容完整保留。原文件备份位于证据目录的 `main-before`，原有 tracked 工作区差异和索引差异分别保存在 `main-working-before.patch`、`main-index-before.patch`。

主项目第一次测试收集发现已有 `data` junction 指向缺失的 `E:\MASE-runs\data`。补建该空目标后，原 junction 正常解析，原测试范围、pytest 版本和门禁命令继续执行并通过。该操作没有创建记忆库或载入数据，记录见 `data-junction-repair.json`。

Git 修改保留为未提交 diff。本机现有 pre-commit hook 使用的子进程不能写入源码文件或缓存，正常 commit 被阻止；未绕过 hook，也未修改其配置。完整项目质量门禁通过不等于该 commit 环境障碍已经解决。

另有一项原有评估口径差异：治理 P1 规格明确 `valid_to < now` 才过期，因而等号仍有效；staleness_pressure 生成器对恰好第 7 天却使用严格小于 7 天的 should_verify 标签。统一模拟时钟后，这一等号差异应单独列为 benchmark oracle 与规格不一致，不能直接解释为生产过期事实泄漏。本轮保留场景标签、manifest 和生产 TTL 契约；需要另行决定规格并版本化 benchmark 后，才能据该分桶作分数比较。依据为 `docs/superpowers/specs/2026-07-04-mase-governance-p1-admission-gate-design.md` 的 expired 执行规则，以及 `benchmarks/staleness_pressure/generate_scenarios.py` 的 `_ttl_cases`。
