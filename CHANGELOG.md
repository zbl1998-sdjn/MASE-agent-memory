# Changelog

## [0.19.0] — 2026-12-05 — 版本契约首次统一(pyproject=CHANGELOG=0.19.0);上下文预算/运行时档位/来源锚定生成/双时态图落地;准确率 R4 缺陷修复与仓库瘦身合流

### Added
- **运行时控制与能力权威清单(P0/P1)**:
  - `runtime_profiles.py` 四套显式运行时配置档位 + `python -m mase capabilities` 机器可读能力清单(`docs/CAPABILITIES.md`),显式区分 `implemented` / `adapter_only` / `not_implemented` / `PENDING_EXTERNAL`
  - `context_budget.py` 显式上下文预算核算与裁剪守卫
  - `source_memory_context.py` 与 `source_grounded_generation.py`:来源锚定的长记忆片段组装与生成链路
  - `hierarchical_document.py`:确定性 Markdown 章节层级路由、全局精确证据偏移与受治理文档声明准入
  - `governance/temporal_graph.py` 与 `contracts/memory.py`:双时态(`valid_time` / `system_time`)SQLite 事实关系图与统一 `MemoryScope` 租户/工作区/可见性隔离
  - `benchmarks/longmemeval_v2_adapter.py`:官方 LongMemEval-V2 Memory 接口本地评测适配器(`adapter_only`,不冒充跑分结果)
- **发布版本契约统一**:新增 `docs/release_contract.json` 与 `scripts/check_release_contract.py`(纳入 quick/full 质量闸),自 `0.19.0` 起强制 `pyproject.toml` `[project].version`、`CHANGELOG.md` 首个数值标题与构建产物元数据严格一致,终结此前 `0.4.0` 与 `0.18.0` 的历史断层
- **准确率 R4 两项默认关闭研究开关**:
  - `MASE_LONG_MEMORY_DATE_TAGS=1`(默认关):长记忆来源片段头追加确定性 `iso`/`weekday`/`days_before_question`(或 `days_after_question`)标注;关闭时输出逐字节不变
  - `MASE_LONG_MEMORY_ABSTENTION_RETRY=1`(默认关):首次输出为标准拒答句时基于同一证据执行受限二次核验(`FINAL:`,上限 ≤768);无有效结论或异常均保留原拒答
- 测试套件扩展至 **1,594** 项快速门禁测试通过(`pytest -m "not integration and not slow"`)

### Fixed
- **长记忆来源上下文修复(F01/F03/F04/F05)**:查询与文档词形归一一致;LongMemEval 会话日期保留时分与时区偏移以修正同日会话排序;紧凑窗口对齐句界保留否定与条件前提;终轮预算充裕时将紧凑片段还原为完整证据片段
- **生成与多路检索加固(R1b #3/#8/#9)**:最终 executor 答案因长度截断(`done_reason=length`)时自动翻倍上限重试一次(≤1024,`MASE_LONG_MEMORY_LENGTH_RETRY=0` 可关,调用账本记录 `answer_truncated`);multipass 查询改写保留年份/数量/负号,临时失败不再写入永久缓存,截断 HyDE 保留关键词
- **公开基准口径修正**:NoLiMa 32k 字面直接档(`ONLYDirect`)头条统一为 `60.71% (34/56)`(基线 `1.79%`)
- **Python 3.10 ISO-8601 解析兼容**:`source_memory_context._date` 补齐紧凑日期/`YYYY-Www-D`/无冒号时区偏移兼容归一化,`test_staleness_pressure` 补齐 `Z` 后缀转换,消除 py3.10 与 py3.12 矩阵差异

### Removed
- **仓库结构瘦身与历史文档归档**:移除 56 个零入边文件(旧符号计数快照 `tools_analysis.json`、10 份 launch-kit 草稿、5 份面试/学习笔记、20 份已落地的历史 superpowers 计划与规格、20 个一次性调试脚本);历史冲刺与 V2 早期文档迁入 `docs/archive/`;`legacy_archive/` 与根目录 18 个兼容 shim 保持不变

### 口径说明
- R4 DEV 第一轮(5 臂轮转 100 题)诊断结果已记录于 `docs/ACCURACY_R4_20261022.md`:L1/L2 在本地 7B 上未达预注册门槛,保留为默认关闭研究开关;LoCoMo holdout 正式对比结果仍为 `PENDING_EXTERNAL`,本版不作新增准确率声明

## [0.18.0] — 2026-07-12 — 治理层读路径切换起步 + 千行判定函数拆分;NoLiMa 反字面档判定层产品化;多模态表格摄入/注入防御/L2 语义验证;写入时抽取全链路首次内生跑通

### Added
- **架构清单五项全部收尾**(用户批准 punch list,逐项验收+CI 绿):
  - ①**双真源一致性审计 + 读路径真实切片**:`shadow_read_diff` 补上 governed→legacy 反向对照(active 治理事实对 legacy 读路径不可见的 `governed_only` 清单);在此基础上新增 `MASE_GOVERNED_READ_PATH`(默认关)——`benchmark_notetaker._search_entity_state` 把同一批治理事实追加进真实读路径(append-only、按 key 去重、不占 entity_state 名额),不是默认路径切换
  - ②**后台任务持久队列**:`pending_jobs` 表(additive)+ `background_jobs` 模块替代裸 daemon 线程,派生任务(写入时抽取)崩溃可恢复(`recover_stale_running`)、失败重试到终态显式留痕
  - ③**多写者并发压测取证**:真 multiprocessing 4 写者 + 持续读者,150/500 写-每-者两轮零 locked 零丢写,吞吐 ~310 写/s,WAL+busy_timeout=5000 在该量级成立
  - ④**千行判定函数真拆分**(先做小 helper 搬迁,再做函数级拆分):`_build_multi_session_aggregate_ledger`(985 行/32 分支)→ `fact_sheet_long_memory_aggregate_cases.py`;`_build_temporal_answer_ledger`(1192 行/46 分支)→ `fact_sheet_long_memory_temporal_cases.py`;AST 精确定位分支边界、纯文本搬迁(字节不变)、ruff 未定义名检测作行为保持的构造性证明
  - ⑤**检索管线显式化**:`retrieval_pipeline.py` `SUPPLEMENT_STAGES` 注册表收编事件语义召回 + 新增 `llm_judge_recall` stage(见下)
- **NoLiMa 反字面档判定层产品化**(`relevance_judge.py`):两级管道——bge-m3 宽漏斗粗排(阈值 0.30/top30)→ 推理型 LLM(qwen3:14b thinking)逐块精判(cap 8),POC 把反字面档 0/68 提到 **18/68**;归因快验证实检索层无罪(needle-in-sheet 10/10),执行器换 14b thinking 后 8/10 翻 PASS,剩余瓶颈落在 executor 档位。产品化模块含并行批判定(ThreadPoolExecutor)+ `relevance_judgments` 缓存表,接入检索管线 `llm_judge_recall` stage(默认关)
- **写入时对话抽取全链路首次内生跑通**(`MASE_WRITE_TIME_EXTRACTION`,默认关):engine 在 notetaker 写入后异步触发 LLM 抽取投影,配套修复 dialogue-rows 打包行扫描(`include_dialogue_rows`)与跨调用 category 标签漂移(沿用既有 predicate 的 category 成链);真机验收:改预算 5000→8000 走通 supersede 成链 + 语义桥接 + hybrid pack 注入,首次答出更新后的值
- **多模态表格摄入**:`TabularExtractor` 纯代码解析 CSV/xlsx(零 LLM),两列表 KV / 多列表行打包,值逐字渲染保证治理层 evidence span 定位;CSV 编码探测(utf-8-sig/gbk)+ 分隔符 Sniffer,xlsx 走可选依赖 openpyxl
- **多模态注入防御(G6)**:`admission_gate.scan_injection` 治理层门控(命中即 quarantined,不脱敏、保留原文供 review)+ ingest 文件级留痕(`IngestReport.injection_flags`,不阻断转写保真);高特异性中英文注入句式模式集,误杀护栏测试钉死
- **答案声明验证器 L2 语义层**(`MASE_SEMANTIC_VERIFIER`,默认关):确定性同义表复查 L1 UNTAGGED 句子的矛盾面,只收紧不放宽(L1 已打标句子不覆盖)
- **视觉转写 v8**:近空转写自动重试(剥离页眉后残余 <10 字符触发),恢复/仍空两种结局都显式留痕,把静默丢页变成可观测
- **英文优先 README**:根 README 改英文公开入口(治理演示 gif 作首屏钩子),中文版迁 `docs/README_zh.md`,口径全面刷新到当前 committed 状态
- 测试 **964 → 1043**(+79,含五个架构切片测试 + 判定层产品化 6 例 + 表格摄入/注入防御/L2验证/视觉v8/写入时抽取/读路径切片各自的特征测试)

### Fixed
- DeepSeek 官方 2026-07-24 停用 `deepseek-chat`/`deepseek-reasoner` legacy 别名(该别名已于 2026-04-24 静默改指向 v4-flash 而非旗舰模型):按角色档位迁移到显式 `deepseek-v4-pro`/`deepseek-v4-flash`,历史证据文件(DECISIONS.md、benchmark_claims)保留原字面量不动
- CI 依赖/平台缺口收尾:Windows-only `add_dll_directory` 显式平台守卫、`python-multipart` 补进 dev extras、`openpyxl` 平台标记补全
- `test_write_time_extraction.py` 两例缺 DB 隔离导致跨运行 job 队列污染(单文件跑挂/全量过的顺序依赖),补 `MASE_DB_PATH` 隔离

### 口径说明
- **NoLiMa 事件路径语义召回三连负结果,方向正式关闭**:bge-m3 事件路径诊断 A/B(hard/onehop/twohop 全零翻转)、四款候选编码器(bge-m3 + qwen3-embedding 0.6b/4b/8b)预注册边距全部低于 0.10 采纳线——MTEB 榜首档本地 embedding 也编码不了该档位的世界知识跳跃,与 2026-04-18 LV-Eval 对抗双针教训同族;剩余唯一有效方向是本轮验证过的 LLM-based 相关性判定(已产品化,见上)
- 本地写入时抽取覆盖率 A/B:qwen3:14b 73.08% vs DeepSeek POC 参照 64.10%(+9.0pp),写入时抽取线确认纯本地推进、无需云端
- 多模态 xfund_zh 轮五诊断:剩余失败三分归因(VLM 稳定退化 / 符号保真 / 散布),已进入 7B 级本地 VLM 上限区,停止 prompt 迭代;更强 VLM 是独立立项
- 架构④拆分副产品:temporal 两个 case 函数在 mypy 单独检查下暴露 2 个类型窄化问题(`_months_between`/`.strftime` 遇 `datetime | None`),经 git-stash 对照确认为原 1192 行函数里本就存在、只是从未被 `pyproject.toml` 的 `[tool.mypy] files` 白名单覆盖到——按"纯搬迁不改行为"原则如实记录,未在本次提交修复

## [0.17.0] — 2026-07-08 — 治理层"写入时理解"闭环:事件→事实投影三切片 + hybrid 注入;白盒语义召回落地

### Added
- **事件→事实投影(三切片全交付)**:①存量 user 事件确定性 kv 批量投影(`governance/event_projection.py` + `mase2_project_events` 门面,source_log_id 证据绑定、supersede/门控/候选留痕全复用、双重幂等);②notetaker 运行时事件链接(handler 捕获最近 user 事件 log id 注入 upsert,schema 零改、显式不覆盖、误绑只降级为 INFERENCE);③**可插拔 LLM 对话抽取**(`project_events(extractor='llm')`,`governance/dialogue_facts.py` 对话契约、`dialogue_facts` agent 可配回落 `doc_facts`、值逐字红线不变、completeness_pass 补抽);真实闭环验收:DeepSeek 抽取 supersede 成链(27:12→active 25:50)、span 逐字定位事件原文、闲聊零产出、重跑幂等
- **hybrid Evidence Pack 注入**(`MASE_EVIDENCE_PACK_INJECTION=hybrid`,普通+long_memory 双分支):pack(Verified 现行值 + Superseded History + 弱线索)前置、原文 fact sheet 保留兜底;空 pack 零注入(无治理事实场景与基线逐字节一致,特征测试钉死);`=1` 替换模式字节兼容。knowledge-update 78 例诊断 A/B(oracle 抽取假设,DeepSeek judge,同服务生命周期):**judge 53.8→74.4(+20.6pp)、substring 46.2→51.3、弃答 13→1**
- **Superseded History 节(pack)**:verified 事实的 supersession 旧版本以显式"已被取代/现行值为 X/不得作为现行值"标注进 pack(每链≤3 总≤6),previous/原来类历史问题首次可答且零现行值混淆面;Verified 准入零改动
- **白盒语义候选发现(discovery-only)**:bge-m3 本机嵌入 + `fact_embeddings` 缓存表;数据校准默认 `top_n=1/threshold=0.55`(诊断面命中 0.75/噪声 0/负例误发现 0);[0.50,0.55) 弱线索带进 pack 非应答节;`MASE_SEMANTIC_DISCOVERY` 默认关,**对抗性跑分 lane 永久禁用**(2026-04-18 bge-m3 对抗针排序倒置教训,已写入反过拟合政策与模块 docstring)
- **语义键归并 `governance/key_merge.py`**(`MASE_KEY_MERGE`,默认关):同义抽取键(cosine≥0.75)归并到既有键,supersede 成链的前提;投影环已接入
- **治理式巩固/遗忘**:supersession 链→E2 derived_summary(consolidates 边、成员字节一致校验)+ `mase2_forget` 可审计撤回;derived_summary 全 pack 节过滤(旧值轨迹不再进入应答面)
- **staleness 压力基准**(`benchmarks/staleness_pressure`):update/conflict/ttl/unknown × 时距 × 治理/退化双 lane;基线:治理 stale_leak **0.0** 全 lane vs 退化 **1.0**
- **HybridRecall 时间自适应权重**(近期性权重按查询时间意图自适应)
- **LME 全本地 lane + judge lane claim**:qwen2.5:7b 端到端 substring **62.60%**(超 4 月云端发布 substring 61.0)、DeepSeek 保守复评 judge **69.2%**(题型表:temporal 65.4 与云端持平;knowledge-update 53.8 为结构性短板→本版 hybrid 线);claim 携带**跨 ollama 服务生命周期漂移 ±5pp caveat**(三方对照翻转例相同铁证;A/B 必须同服务生命周期)
- **LV-Eval/NoLiMa v0.16 全量复测**:LV-Eval EN 五切片零回退(256k **91.94** +3.2pp、128k 89.22 +6.0pp);NoLiMa-32k 字面直接档 **96.43% vs 真裸基线 0.0%**(任务超 32768 原生窗,结构性;逐例截断记账),**档位语义披露**:反字面档(onehop/twohop/hard)关键词系统 0%,所有 NoLiMa 头条必须带档位限定;4 月裸基线 1.79% 定性为 8k 截断伪影,assisted runner 归 diagnostic-only 并收编 VCS
- 测试 **908 → 964**

### Fixed
- **语义发现召回 superseded 旧链节点**(答旧值幻觉面 + 抢占 top_n 名额):候选池收紧为 active+quarantined(quarantined 保留其 do_not_assume 防幻觉面)
- **pack Answer Rules 硬编码中文**:按问题语言切换(英文问题英文规则),中文路径字节不变
- knowledge-update 增强线 **5 个否决假设全记录 DECISIONS**(时间序边界/增量提示/反弃答规则/qwen3:14b 换档/两段式抽答),LLM 抽取 POC 四轮 A/B 与 41 失败三分归因(executor 仅 15%;抽取漏 34%;GT 非逐字 37% 为逐字契约自觉代价)

### 口径说明
- knowledge-update +20.6pp 为 **oracle 抽取假设下的诊断面**(抽取范围=官方 answer_session_ids);端到端(全历史抽取)成本与数字另行验收,未验证前不作发布口径
- 本地 LME 分数跨 ollama 服务生命周期漂移 ±5pp;同生命周期内 temp0+seed42 完全确定(30 例两两 100% 一致)

## [0.16.0] — 2026-07-07 — 多模态抽取优化轮四:版面结构 + 补看轮 + 一行多键;传输层加固

### Changed
- **holdout 正式基线刷新(212 例单次全量,反过拟合口径,manifest 零漂移)**:**fact_anchor 0.8505 → 0.8677(+1.7pp)**,halluc_ok **1.0 保持**,recall 0.8971,溯源 1.0,**infra 0(历史首次零 infra)**;分 lane:xfund_zh 0.735→**0.775**、synthetic 0.8226→**0.8871**、sroie 0.9281→0.9219(80 例内 ±1 事实级波动)、librispeech char_sim 0.8955(与轮三逐位一致,音频路径未动的确定性佐证;cpu+int8 口径同轮三);证据 `E:/MASE-runs/eval_runs/multimodal_eval_v1_holdout_20260706T171141Z/`
- **② 版面结构确定性解析 `structure_facts.py`(抽取器 v6→v7)**:表格行打包/问答行配对/宽空格对/序号选项组四类无冒号版面模式纯代码解析,值取底稿原文切片(治理 evidence 定位天然通过);`union_superset_facts` 单向超集并集——候选值已被覆盖才丢弃,超集携带同行新信息必须保留;装饰页零产出保 halluc_ok
- **① kv 一行多键切分(kv_extract 增强)**:一行含 ≥2 个有效 `键:值` 段逐段切分(标签 run 边界识别 + URL/纯数字键护栏);`union_kv_facts` 双向子串去重改为**单向**——诊断集逐例取证实锤:LLM 抽了地址中的机构短名,KV 行完整地址值因"包含短名"被误删
- **③ 视觉补看轮(vision v7)**:首轮转写后再看一次图只输出缺失文字(行级去重并入底稿;超长复读护栏整批丢弃防幻觉;空白页不补防诱导);诊断取证:约半数漏抽是首轮转写整块丢失(密集勾选框组/多列表格/印章区)
- **DOC_FACTS 契约**:表单勾选/选项组保留整组原文枚举(含序号与勾选符号),不再只留被选中项

### Added
- **XFUND-train 诊断集轮四取证**:0.7733 → **0.88**(+10.7pp,30 docs,0 infra);dev:sroie 0.9375→0.975、xfund_zh 0.80→0.92、synthetic 文档面 0.857、halluc_ok 1.0(诊断集偏中文表单,holdout 泛化幅度如上,如实并报)
- **`scripts/quality_gate.py` 项目质量闸**:quick(ruff/mypy/架构/docstring/反过拟合审计/治理评测/快测,实测 ~19s)与 full(+前端三闸,~24s)两级 fail-fast,供人工验收与全局 Stop hook fail-closed 调用
- **Ollama 客户端读超时(死锁实录驱动)**:qwen3:14b 卸载卡死(`Stopping...`)+ 模块级 `ollama.chat` 无超时 = 调用方永久挂起;现改带超时 `ollama.Client`(`MASE_OLLAMA_TIMEOUT_S` > fallbacks `ollama_timeout_seconds` > 默认 600s;≤0 显式关闭回旧行为),读/写/池超时按**非 transient** 快速失败(重试只会再烧一个超时窗),连接超时保持 transient 走服务重启自愈;真机验证:1s 预算冷加载 1.6s 触发单次失败
- **whisper 环境性建模失败统一回退 cpu+int8**:dev 实录只设 `MASE_WHISPER_DEVICE=cpu` 时默认 float16 全 lane 崩;现除已是 cpu+int8 外一律回退,`device_fallback` 标记如实留痕
- **治理式巩固/遗忘 + 时漂压力基准设计规范**(待实施):`docs/superpowers/specs/2026-07-07-mase-governance-consolidation-design.md`、`2026-07-07-mase-staleness-pressure-benchmark-design.md`
- 测试 865 → **908**(+43:版面结构/多键切分/补看轮/超时语义/whisper 回退/质量闸/召回权重特征钉;`pytest --collect-only` 实收一致)

### 口径说明
- 音频路径本轮零改动;holdout 音频用 `MASE_WHISPER_DEVICE=cpu MASE_WHISPER_COMPUTE=int8`(与轮三同口径)
- 取证方法:eval run 的 `work/*/memory.db` 对照 cases.json 锚串,仅用 dev/诊断集逐例(holdout 逐例禁看)

## [0.15.0] — 2026-07-05 — 多模态抽取优化轮三:KV 并集 + 诊断集 + qwen3:14b

### Changed
- **holdout 正式基线刷新(212 例单次全量,反过拟合口径,manifest 零漂移)**:**fact_anchor 0.7199 → 0.8505(+13.1pp)**,halluc_ok **1.0 保持**,recall 0.8939,溯源 1.0,infra 2;分 lane:sroie 0.8063→**0.9281**、xfund_zh 0.545→**0.735**、synthetic 0.8226(持平/饱和);证据 `E:/MASE-runs/eval_runs/multimodal_eval_v1_holdout_20260704T123334Z/`
- **③ doc_facts 换 qwen3:14b(二轮 A/B 主力)**:同尺寸(9.28GB,零运行代价)、`extra_body.think=false` 关思考;A/B 双线完胜——XFUND-train 诊断集 0.6267→0.7733(+14.7pp)、dev sroie 0.7625→0.9375(+17.5pp),零 `<think>` 泄漏
- **① 确定性 KV 行解析并集(抽取器 v5→v6)**:半结构化 `键:值` 行纯代码解析(半/全角冒号、value 取首冒号后全部保尾部锚串、URL scheme 与纯数字键护栏),值逐字来自底稿(治理 evidence 定位天然通过),装饰页无冒号结构零产出保 halluc_ok;`union_kv_facts` 归一化双向子串去重不删 LLM 事实;dev sroie 0.7375→0.7625

### Added
- **② XFUND-train 中文表单诊断集(治 dev 过拟合)**:从官方 XFUND v1.0 release 下载 zh.train(149 docs,与冻结评测 zh.val 零重叠)→ 复用标注卫生规则抽 30 docs/150 facts(`benchmarks/multimodal_eval/{build_xfund_diag,run_xfund_diag}.py`);揭示 dev 10 例(0.80)严重过拟合、holdout(0.545)偏低,诊断集给出稳定中间估计 0.6267,为 ③ 模型 A/B 提供非过拟合验证面

### 口径说明
- 本轮 holdout 为绕开音频 lane 的 whisper/GPU 争用死锁用 `MASE_WHISPER_DEVICE=cpu`(int8);librispeech char_sim 0.9054→0.8955 纯 int8-CPU vs float16-GPU 所致,音频路径未改、fact_anchor 不受影响
- 测试 855 → 865(+10 KV);取证方法:eval run 的 `work/*/memory.db` 对照 cases.json 锚串,仅用 dev/诊断集逐例(holdout 逐例禁看)

## [0.14.0] — 2026-07-04 — 多模态抽取优化轮二:补抽 + 多行合并 + infra 重试

### Changed
- **holdout 正式基线刷新(212 例单次全量,反过拟合口径,manifest 零漂移)**:**fact_anchor 0.6271 → 0.7199(+9.3pp)**,halluc_ok **1.0 保持**,recall 0.8891,溯源 1.0,infra 3 → 2;分 lane:sroie 0.65 → **0.8063**、synthetic 0.8226 → 0.8387、xfund_zh 0.53 → 0.545(dev 提升未完全泛化,无回退);证据 `E:/MASE-runs/eval_runs/multimodal_eval_v1_holdout_20260704T032902Z/`
- **补抽轮(completeness pass)**:dev 逐例取证实锤 92% 的 fact miss 是"底稿已有但单次生成没枚举到"——首轮抽完把已抽行喂回模型只要"尚未覆盖"的新事实((key,value) 去重合并,`completeness_pass_added: N` 留痕;负例页不补抽防诱导幻觉);文档面启用,音频不动
- **多行值合并指引(抽取器 v4 → v5)**:收据/表单公司名与地址跨行排版被截成单行值(dev 第二大失败形态)→ DOC_FACTS_SYSTEM 增加相邻行合并规则;提示词进幂等键,版本随之 bump
- **瞬时 infra 重试 `transient_retry.py`**:GPU 高压下 ollama 偶发 CUDA error/5xx 整例白丢 → 管线内对瞬时错误等 3s 重试一次(KEEP_ALIVE=0 下重调即重载模型),`transient_infra_retry` warning 留痕;业务错误不重试,评测 runner 单次口径不变;本次 holdout 实救 5 次调用
- 测试 849 → 855(+6);取证方法:eval run 的 `work/*/memory.db` 对照 cases.json 锚串,仅用 dev 逐例(holdout 逐例禁看)

## [0.13.0] — 2026-07-04 — 治理层 P4-P7 + 企业生产化 Phase 0/1 本地闭环

### Added
- **Review UI/API(P4)**:`/v1/memory/governance/review-queue`、`/facts`、approve/reject/retract/edit/merge、shadow-diff 接口;`FactsPage` 增加 Review Inbox、编辑、合并、导出与审计动作。
- **Document Claim Memory(P5)**:`document_claims.py` 支持文档 claim sheet、证据定位评估和 stale 标记。
- **Service hardening primitives(P6)**:`GovernanceWriteQueue`、幂等键、限流、trace event、SQLite backup/restore、namespace key。
- **Governance eval suite(P7)**:`eval_suite.py` 与 `scripts/run_governance_eval.py` 输出 sample/prompt/code hash、lane 汇总和 failure gallery。
- **企业生产化 Phase 0/1 本地实现**:`contracts/`、`core/FactStateMachine`、`storage.interfaces`、architecture/docstring audits、ADR、`GovernedFactWriteFacade` notetaker dual-write、shadow-read diff、enterprise mode Evidence Pack 默认注入、L2 deterministic semantic claim verifier。

### Verification
- `python -m pytest -m "not integration and not slow" -q` → 844 passed, 2 warnings。
- `python -m ruff check .`、`python -m mypy`、`python scripts/audit_architecture_imports.py --strict`、`python scripts/audit_public_api_docstrings.py --strict` 全部通过。
- `npm --prefix frontend test -- src/api.test.ts` → 26 passed;`npm --prefix frontend run build` 通过。
- `python scripts/run_governance_eval.py --out-dir "$env:TEMP\mase-governance-eval-smoke"` → `release_gate=passed pass_rate=1.000`。
- **P4 Review UI 前端联调验收(真实 sidecar + 真浏览器,verdict=PASS)**:`E:/MASE-runs/p4_acceptance/20260704T021901Z/evidence.md` — Playwright 驱动"事实中心"Review Inbox 完成 approve/reject/edit/merge 四动作(总纲 §8.5 三条逐条判定:UI 可完成动作 ✓ / review_actions 审计 4 行全留痕 ✓ / rejected+retracted 事实治理召回零泄漏 ✓);edit 走"新提案+旧撤回"版本链,merge 记 `merged_into` 边。

### Known boundaries
- 本轮完成的是本地 SQLite/前端/治理闭环与企业 Phase 0/1 能力;PostgreSQL/Alembic、OIDC/SAML/SCIM、真实 queue/worker、OpenTelemetry collector、SaaS 多租户生产部署仍为后续外部基础设施任务。
- 仓库仍没有 `scripts/quality_gate.py`;本轮以项目现有真实 lint/test/build/audit/eval 命令作为手动门禁证据，不能据此宣称完整生产接受。

## [0.12.0] — 2026-07-04 — 治理层 P3:Answer Claim Verifier 与低幻觉闭环

### Added
- **Answer Claim Verifier `governance/claim_verifier.py`(总纲 §4.7 机械子集)**:答案逐句映射 Evidence Pack——命中 verified 值 → SUPPORTED_BY_MEMORY(带 fact/evidence id);冲突对非 active 侧值 → CONFLICTING(未显式报告冲突即 violation,"报告"=含"冲突"字样或双方值齐);过时候选值且句中无同键现行值 → STALE;隔离候选值 → UNSUPPORTED_MEMORY_CLAIM;其余 UNTAGGED 如实不判。候选集从 retrieval_runs 审计行回放(审计表=真源)
- **verdict 与闭环出口**:pass / revise(标注式:violation 句后插〔MASE治理:原因,fact_id〕,不改写不二次生成)/ refuse(零 verified 支撑仍现记忆违规 → 拒答文案 + unknowns 显性输出,**不编造**);审计强制落 `answer_audits` 表(additive),trace 链回 context_packs
- 门面 `mase2_verify_answer`(编译→核对→修订一步式);**opt-in 注入切换** `MASE_EVIDENCE_PACK_INJECTION=1`(executor 面对 Evidence Pack 而非记忆仓库;默认关,特征测试钉死默认行为逐字节不变,治理异常回退)
- **P3 验收(verdict=PASS)**:`E:/MASE-runs/p3_acceptance/20260704T001521Z/`(真实库注入 E1 冲突值 → quarantined+conflicts_with;四类答案 supported/单边冲突/显式报告/一般句判定全对);gold set 10 项确定性测试(§8.4 三条逐条覆盖);测试 821 → 834(+13)
- **治理最小路径(总纲 §13)五件全部完成**:①FactContract ②AdmissionGate ③Conflict+valid_time ④EvidencePack ⑤ClaimVerifier

## [0.11.0] — 2026-07-04 — 治理层 P2:白盒召回与 Evidence Pack

### Added
- **确定性白盒召回 `governance/retrieval.py`(总纲 §4.5 机械子集)**:keywords 归一化变体(casefold/去空白/去 `,$¥€-_`,变体全量进 plan_json 可见)对 facts 做 substring 匹配;每候选按 §4.5.3 **权重原值**逐项打分(11 分项 breakdown + 中文 why_selected;tag_match 等缺失信号如实记 0);rejected 不参与召回,superseded/expired 带 staleness 罚供历史/冲突展示
- **Evidence Pack Compiler `governance/evidence_pack.py`(总纲 §4.6)**:Verified(仅 active+已定位 span,编译时机械复验含 SQL 脏数据演练)/Conflicts(conflicts_with 双方并列+warning,C3)/Unknowns(零命中关键词显性化)/Do-Not-Assume(命中的 quarantined,C5)/Answer Rules;markdown 渲染按 §4.6.2 模板
- **检索审计可回放**:每次编译落 `retrieval_runs`(plan/candidates/selected 全 JSON)+ `context_packs`(additive 两表,§5.1 原样),trace_id 贯穿;CLI 的 PLAN/CANDIDATES 段直接从审计行回放
- 门面 `mase2_compile_evidence_pack`(dict+markdown,不触碰 mase2_search_memory 既有行为)+ **recall inspector CLI** `scripts/inspect_recall.py`(--keywords/--question/--entity/--top-k/--db)
- **P2 验收(verdict=PASS)**:`E:/MASE-runs/p2_acceptance/20260703T235444Z/`(真实 P1 库跑 CLI,§8.3 三条逐条判定);验收中发现并修复真实盲区——连字符关键词 vs 下划线化 key 不命中 → 归一化折叠 `-`/`_` 并回归钉;测试 800 → 821(+21)

### 已知边界(如实)
- executor/chat 注入路径未切换(P3 与 Claim Verifier 一起收敛);Query Classifier/同义词词典/embedding discovery/C1/C4 注入等级不在 v1(spec §7)

## [0.10.0] — 2026-07-04 — 治理层 P1:准入门控、冲突治理与 review 通道

### Added
- **Fact Admission Gate(总纲 §4.3 机械可执行子集)**:propose_fact 写入前全序 G2→G3→G5→G1→G4,无旁路
  - `admission_gate.py` 纯函数:G2 可结构化(三元非空);G3 敏感检测(**secret/token/私钥正则 → rejected 且值脱敏 `[REDACTED:*]` 落库,原值不落任何列**,review_actions 记 `security_redact`;PII 手机号/身份证/邮箱 → quarantined + sensitivity=personal);G5 tool_state 默认 TTL 7 天;G0/G7 策略位默认放行(如实标注,不假装实现)
  - 非 active 终态在 `confidence_basis_json.gate` 留痕(gate/action/reason/pattern)——失败可解释
- **Conflict Resolver(trust 阶梯,总纲 §4.4.2 默认优先级机械化)**:同键不同值才算冲突;新 trust ≥ 旧 → supersede + 版本链 + **旧 fact valid_to 闭合到新 observed_at**;新 trust < 旧 → **不静默覆盖**,新事实 quarantined + `conflicts_with` 显性边
- **TTL 执行**:`expire_due_facts()` 批量迁移 + list_facts/get_fact 惰性过期写回(active 且 valid_to 已过 → expired)
- **人工 review 通道**:`approve_fact`(仅限有已定位 span 的 quarantined——不变式人工也不豁免;裁决冲突时对手自动 superseded)/`reject_fact`/`list_review_queue`(带证据与冲突上下文);动作全部留痕 `review_actions` 表(additive)
- **P1 验收**:门禁全套绿;真实 ingest 过全套新门控回归 PASS(`E:/MASE-runs/p0_acceptance/20260703T195734Z/`,48.7s,2 facts active);测试 766 → 800(+34)

## [0.9.0] — 2026-07-04 — 治理层 P0:Fact Contract 与机械证据绑定

### Added
- **FactContract v1 治理层(白盒治理总纲 P0,最小路径第 1 件)**:每条长期事实成为可证明对象
  - 新子包 `src/mase/governance/`:`fact_contract`(FactStatus/TrustLevel E0-E5/ClaimType + frozen 数据对象,`schema_version=fact_contract.v1`)、`evidence_binder`(机械证据定位:精确 substring → 空白归一化容错映射回原文偏移,不做字符级模糊)、`fact_store`(唯一写入口 + 状态机)
  - schema(additive):`facts`/`evidence_spans`/`fact_evidence`/`fact_edges` 四表;读路径零触碰
  - **不变式(测试钉死 + 真数据复验)**:任何 API 路径都无法产生"active 且无已定位证据"的事实——定位失败/inference 一律 quarantined(证据留痕供 review);同键新事实自动 supersede + fact_edges 版本链可回放;retract 理由留痕
  - 双写接线:多模态 ingest 每条事实 propose(E4/document_claim,entity=`media:<sha12>`,best-effort 失败进 `governance_warnings` 不打断摄取);`mase2_upsert_fact` 增可选 evidence_* 五参数(给齐才双写,旧签名零破坏)
  - `scripts/export_fact_sheets.py`:每 entity 一份 markdown 账本(Active/Superseded/Quarantined 三节,竖线转义,front-matter 带 schema 版本)
- **P0 验收证据(真模型,verdict=PASS)**:`E:/MASE-runs/p0_acceptance/20260703T193123Z/evidence.{json,md}`
  - qwen2.5vl:7b + qwen2.5:14b 真实 ingest 49.7s:2 extractions / 2 facts 全部 active、治理覆盖率 2/2、不变式复验(quote_hash 重算)通过、fact sheet 2 份人工可读检查通过
- 测试 725 → 766(+41:契约/定位/状态机/双写/导出);`src/mase/governance` 纳入 mypy 严格门

## [0.8.0] — 2026-07-03 — 多模态抽取优化轮(P1-P6 + 选型)

### Changed
- **正确率/幻觉双北极星优化(冻结 dev 集同尺八轮取证驱动)**:fact 锚串率 0.329 → 0.537 整跑(加权视觉 ~0.66),halluc_ok 0 → 1.00 四轮整跑稳定,召回 0.84 → 0.94,溯源 1.0,全程 0 infra
  - P1 召回查询变体(千分位/VLM 字符空格伪影,查询侧,审计底稿不改写)
  - P2 视觉两段式(VLM 只转写,文本 LLM 抽事实;vision 抽取器 v2→v4)
  - P3 反装饰契约(口号/栏目标题不是事实;负例幻觉 0→1.0)
  - P4 值逐字原文契约 + 评测集 v1.1(XFUND 未勾选框/段落值错标修正,holdout 前重冻结)
  - P5 畸形回复纠正性重试 + 多实体 key 契约 + 同批同 key 防覆盖(真实数据丢失 bug)
  - P6 **管道行事实契约替代 JSON**(7B 对中英混排密集表单 JSON 生成 7/10 崩溃;行格式更稳更白盒;兼容旧 JSON)+ markdown 表格容忍 + 表单填写项指引
  - **doc_facts 定型 qwen2.5:14b**(三方 A/B:qwen7b 中文表单 0.18 指令跟随墙;deepseek-r1:7b 0.56;14b 0.68 同速)
- 长跑稳定性:内存高压环境用 `MASE_OLLAMA_KEEP_ALIVE=0` + `CUDA_VISIBLE_DEVICES=1`(实证止住任务被杀)
- **holdout 正式基线落章(212 例单次全量,反过拟合口径)**:fulltext 0.9325 / **fact 0.6271** / recall 0.8842 / **halluc_ok 1.0** / provenance 1.0 / char_sim 0.8895;infra 3(环境层);证据 `E:/MASE-runs/eval_runs/multimodal_eval_v1_holdout_20260703T084941Z/`,详见 `benchmarks/multimodal_eval/README.md` 正式基线节

### Added
- 白盒记忆治理总纲落库:`MASE_whitebox_memory_governance_plan.md`(v0.1,后续改进的参考基线)

## [0.7.0] — 2026-07-03 — S2 交互式图像摄取与云视觉序列化

### Added
- **交互式上传(S2)**:ChatPage 贴图/拖放 → `POST /v1/mase/media/upload`(multipart,仅图像/PDF,零 URL 抓取)→ 复用 S0 摄取管线(jail/资产库/调度/溯源/幂等)→ 前端 MediaIngestCard 回显事实/sha256/全文摘录/warnings;后续对话经记忆召回回答
  - 路由防护:internal-key 鉴权 + 只读模式拒写 + 落盘前大小上限 + 同哈希去重回显(`deduplicated:true`)
  - provider 感知图像序列化 `image_message.py`:ollama `images` / openai `image_url` data URI / anthropic 图前文后 blocks;vision agent 换云 provider 纯配置,出网仍受 `MASE_ALLOW_CLOUD_MODELS` 审批
  - 前端:`uploadMedia`(multipart 绕过 JSON 头包装器)+ 卡片摘要纯函数化(贴合仓库无 DOM 测试风格);`python-multipart` 钉入 server extra
- **S2 验收证据(verdict=PASS)**:`E:/MASE-runs/s2_acceptance/20260702T213040Z/evidence.{json,md}`
  - 真起 sidecar + httpx 真传:抽取 10.8s 事实全对(发票号/供应商/总额)、召回命中、溯源到资产字节;chat 诊断回答正确(不判分);云 lane 如实 skipped

## [0.6.0] — 2026-07-03 — S1 语音转写与时间线事实

### Added
- **语音转写(S1)**:录音(wav/mp3/m4a/flac)→ faster-whisper 本地转写 → 带 `[HH:MM:SS]` 时间戳审计底稿 → `speech_facts` agent(qwen2.5:7b)抽取带时间线 evidence 的事实
  - 接缝演化:`MediaExtractor.extract(asset, payload: MediaPayload)`(视觉 pages / 音频 AudioTrack),S0 特征测试断言零改动
  - `audio_transcriber`(确定性 temp=0/beam=5、模型进程内缓存、CUDA 双时点回退 cpu+int8 且 `device_fallback` 如实标注)+ `audio_extractor`(6000 字符按段分块、畸形回复降级仅存转写稿)
  - 调度:混合文件夹按 `supports(media_type)` 自动分派 vision/audio;CLI `--whisper-model`(默认 large-v3,可切 large-v3-turbo)
  - 音频独立大小上限 500MB;可选依赖 extra `[audio]`(faster-whisper)
  - Windows CUDA DLL:自动注册 pip nvidia wheels(add_dll_directory + **前置 PATH**,后者为 ctranslate2 传统 LoadLibrary 所必需,本机实测)
- **S1 验收证据(双 lane 全 GPU,verdict=PASS)**:`E:/MASE-runs/s1_acceptance/20260702T211558Z/evidence.{json,md}`
  - large-v3:11.9s,带时间戳事实 1,锚词召回 2/2,cuda/float16 零降级;large-v3-turbo:5.3s,同判据全过
- **多模态评测集 multimodal_eval_v1(266 例,4 lane,建集先于优化冻结)**:`benchmarks/multimodal_eval/`
  - synthetic 66(溯源/负例/干扰/三档退化)+ SROIE 100(真实扫描小票,MIT)+ XFUND-zh 50(真实中文表单)+ LibriSpeech 50(真实语音);dev 54 / holdout 212,`sample_ids_sha256` 冻结;确定性跑分器无 LLM 评委

## [0.5.0] — 2026-07-03 — S0 多模态摄取地基(文档/图像)

### Added
- **多模态摄取地基(S0)**:企业文档/图像 → 本地 VLM 白盒抽取 → 带溯源事实入库
  - 新子包 `src/mase/multimodal/`:`security`(路径 jail + allowlist)、`document_loader`(图像直通 / PDF 按页栅格化)、`extractor`(MediaExtractor 协议 + 注册表)、`vision_extractor`(Ollama VLM,严格 JSON 抽取契约,畸形输出降级)、`ingest`(批处理编排,逐文件隔离,幂等键 sha256+extractor+version)、`cli`
  - 存储侧:`mase_tools/media/asset_store.py` 内容寻址资产库(sha256 去重、原子写、写 jail);`mase_tools/memory/media_records.py` 溯源表 CRUD
  - schema(additive):新表 `media_asset` / `media_extraction`;`entity_state`、`memory_log` 加 nullable `source_media_id`;修复 entity_state PK 重建迁移丢新列问题(带回归测试)
  - 溯源链:事实 → media_extraction(全文可审计)→ media_asset(sha256)→ 资产库原始字节;full_text 进 memory_log + FTS5 可召回
  - CLI:`python -m mase.multimodal ingest <folder>`、`python mase_cli.py ingest <folder>`(--mode/--force/--allowed-root/--max-mb)
  - 配置:`config.json` 新增 `vision` agent(默认 `qwen2.5vl:7b`,`--mode minicpm` 切 `minicpm-v4.5`);可选依赖 extra `[multimodal]`(pymupdf)
  - 测试:+33 项(单元全部假抽取器,不碰真模型);`src/mase/multimodal` 纳入 mypy 严格门
- **S0 验收证据(真模型双 lane,verdict=PASS)**:`E:/MASE-runs/s0_acceptance/20260702T140935Z/evidence.{json,md}`
  - qwen2.5vl:7b:PNG+2页PDF → 2 extractions / 6 facts,锚词召回 2/2,溯源链完整,59.1s
  - minicpm-v4.5:同样本 → 2 extractions / 4 facts,锚词召回 2/2,溯源链完整,34.4s
- 设计与计划:`docs/superpowers/specs/2026-07-02-mase-multimodal-s0-design.md`、`docs/superpowers/plans/2026-07-02-mase-multimodal-s0.md`

### Fixed
- `model_providers._split_system_messages` 不再把结构化多模态 content blocks 压成 repr 字符串(S2 交互式贴图前置)

## [Unreleased] — 2026-04-19 — Plan A 收口 + ROI 扩展

### Added
- **LongMemEval Plan A 二号意见检索**: kimi-k2.5 retry 模式 + 零回退合并器
  - `scripts/run_lme_iter4_retry.py` / `run_lme_iter4_retry_part2.py` / `combine_iter4_retry.py`
  - config 新增 `grounded_long_memory_retry_kimi` 模式 (`config.lme_glm5.json`)
  - `MASE_LME_RETRY=1` env 强制路由到 retry 模式 (`src/mase/mode_selector.py`)
- **NoLiMa 3-way 对比图** — `docs/NOLIMA_3WAY.md`、`docs/assets/nolima_3way_lineplot.png`、`scripts/plot_nolima_3way.py`
- **Memory Diff CLI** — `python -m mase_tools.cli memory diff [--from REF] [--to REF]`
  - 新模块 `mase_tools/cli/memory_diff.py`、`mase_tools/cli/__main__.py`
  - 文档 `docs/MEMORY_DIFF.md`
- **Tri-vault 真实接入** — `mase_tools/memory/tri_vault.py:mirror_write` 被 `notetaker_agent.py` 在写后调用
  - `MASE_MEMORY_LAYOUT=tri` 启用，写入 `<vault>/{context,sessions,state}/`
  - 测试 `tests/test_tri_vault_wire.py` (3 通过)
- **Hybrid Recall** (BM25 + dense + temporal-aware rerank) — `src/mase/hybrid_recall.py`
  - `MASE_HYBRID_RECALL=1` 启用，权重通过 `MASE_HYBRID_RECALL_WEIGHTS=α,β,γ` 调整
  - 文档 `docs/HYBRID_RECALL.md` + 7 测试通过
- **Adaptive Verification Depth** (skip / single / dual 三档) — `src/mase/adaptive_verify.py`
  - `MASE_ADAPTIVE_VERIFY=1` 启用，阈值 `MASE_VERIFY_SKIP_THRESHOLD` / `MASE_VERIFY_DUAL_THRESHOLD`
  - 文档 `docs/ADAPTIVE_VERIFY.md` + 7 测试通过
- **持久聊天 Demo** — `examples/10_persistent_chat_cli.py` (78 行)
  - `--reset` 重启证明持久化、零幻觉 iron-rule
  - 文档 `examples/README_10.md`

### Changed
- **README LongMemEval 行**: 公开 headline 收口为 **61.0% official substring / 80.2% LLM-judge**
  - 84.8% combined/retry 结果保留为 diagnostic, 不再作为 public headline
  - 明确标注 LongMemEval 不是 MASE 主战场
- **DECISIONS.md / iter3 status block**: 移除 "≥85% 之前不发布" 的承诺，替换为 "84.8% 已发布, 不刷分"
- `examples/README.md`: 索引新增 #10，原 MCP TODO 顺延为 #11

### Engineering Hardening (本轮回顾)
- ✅ SQLite 绝对路径硬编码 → `MASE_DB_PATH` env 解析 (此前批次)
- ✅ SQLite WAL 模式开启，缓解前后台 GC 并发锁 (此前批次)
- ✅ MCP 工具沙盒：路径穿越防护 + 文件大小限制 (此前批次)
- ✅ Schema 迁移异常静默吞没修复 (此前批次)
- ✅ SQLite connection 显式 `closing()` 包裹，杜绝句柄泄漏 (此前批次)
- ✅ Tri-vault 死代码 → 真实接入主链路 (本批次)

### Won't Do (设计哲学一致性)
- ❌ BAMBOO altqa/senhallu/abshallu — 反事实改写与 MASE 忠实事实证据原则冲突，README 已透明披露 (15.0% smoke-test)
- ❌ 强行刷 LongMemEval ≥85% — qid-bucket / post-hoc retry 结果只作为 diagnostic, public headline 采用更保守的双通道数字

### Files Touched (本轮)
```
docs/NOLIMA_3WAY.md            (new)
docs/HYBRID_RECALL.md          (new)
docs/ADAPTIVE_VERIFY.md        (new)
docs/MEMORY_DIFF.md            (new)
docs/assets/nolima_3way_lineplot.png  (new)
src/mase/hybrid_recall.py      (new)
src/mase/adaptive_verify.py    (new)
src/mase/notetaker_agent.py    (mirror_write hook + hybrid recall hook)
src/mase/router.py             (adaptive verify hook)
mase_tools/memory/tri_vault.py (mirror_write impl)
mase_tools/cli/__init__.py     (new)
mase_tools/cli/__main__.py     (new)
mase_tools/cli/memory_diff.py  (new)
examples/10_persistent_chat_cli.py  (new)
examples/README_10.md          (new)
examples/README.md             (index update)
tests/test_tri_vault_wire.py   (new, 3 passed)
tests/test_hybrid_recall.py    (new, 7 passed)
tests/test_adaptive_verify.py  (new, 7 passed)
scripts/plot_nolima_3way.py    (new)
scripts/run_lme_iter4_retry.py (new)
scripts/run_lme_iter4_retry_part2.py  (new)
scripts/combine_iter4_retry.py (new)
config.lme_glm5.json           (added grounded_long_memory_retry_kimi mode)
README.md                      (LongMemEval row + status block)
CHANGELOG.md                   (this file, new)
```

### Test Status
- 17 new tests added, **all passing** (`pytest tests/test_tri_vault_wire.py tests/test_hybrid_recall.py tests/test_adaptive_verify.py` → 17/17 in 0.59s)
- All new modules default OFF — publishable LongMemEval baseline (61.0% official / 80.2% judge) guaranteed unchanged.
