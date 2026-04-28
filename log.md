# 项目日志

## [2026-04-20] project init | 知识底座构建项目立项
- 动作：立项
- 产物：README.md、目录骨架（docs/ schema/ src/ data/ outputs/）
- 依赖 wiki：[[details/数字孪生-变电设备数字孪生科技项目申报指南-Hermes式Agent架构升级建议-研究内容一知识层可执行步骤]]
- 下一步：启动 Phase 0 — 环境搭建，安装 Python 工具链（owlready2 / rdflib / pyshacl / pyswip），确认 SWI-Prolog 可用

## [2026-04-20] phase0 | 技术选型与环境搭建
- 动作：实现
- 产物：
  - `requirements.txt`（Python 依赖清单）
  - `.env.example`（LLM 三后端配置模板：claude_code / gemini / opencode-MiniMax）
  - `src/pipeline/llm_client.py`（LLM 统一调用抽象层）
  - `src/pipeline/init_db.py`（Evidence SQLite 初始化脚本）
  - `src/tests/test_environment.py`（环境冒烟测试）
  - `schema/base_cim.ttl` / `schema/four_dim_ext.owl` / `schema/core_relations.ttl`（骨架占位）
  - `docs/phase0-setup.md`（环境搭建操作手册）
- 依赖 wiki：[[details/数字孪生-变电设备数字孪生科技项目申报指南-Hermes式Agent架构升级建议-研究内容一知识层可执行步骤]]
- 备注：符号推理引擎由 SWI-Prolog/pyswip 改为 pyDatalog（纯 Python，无需本地安装）；Oxigraph 推迟至 Phase 3
- 下一步：进入 Phase 1 Step 1.1.1 — 知识源清单整理

## [2026-04-20] phase0-complete | 冒烟测试全绿
- 动作：验证
- 结果：pytest src/tests/test_environment.py -v 全部通过
- 确认工具链：owlready2 / rdflib / pyshacl / pyDatalog / fastapi / anthropic / httpx / dotenv
- 下一步：Phase 1 Step 1.1.1 知识源清单 + 专家访谈提纲

## [2026-04-21] phase1-step1.1.1 | 知识源清单 + 专家访谈提纲完成
- 动作：分析 + 文档
- 产物：`docs/step1.1.1-knowledge-source-inventory.md`
- 知识来源目录：`E:\01 工作\7 文献资料\01 变电设备相关标准与规范\1-变压器\`
- 整理结果：40 份文档，覆盖 GB/DL/JB/IEC/IEEE 五类标准，按四维（S/St/R/K）分类
- P1 优先摄入：GB/T 6451-2015、GB 1094.1-2013、DL/T 722-2014、DL 572-2010、JB/T 501-2006
- 识别 5 类文档知识空白（热点温度参数/DGA 阈值修正/缺陷等级矩阵/在线监测规范/家族缺陷）
- 专家访谈提纲：5 模块 15 问
- 下一步：（1）安排专家访谈；（2）摄入 P1 文档，抽取设备类与参数实体

## [2026-04-21] phase1-step1.1.2 | base_cim.ttl 完成
- 动作：实现
- 产物：`schema/base_cim.ttl`
- 内容：23 个 OWL Class / 6 个 ObjectProperty / 41 个 DatatypeProperty / 3 个 AnnotationProperty / 430 Triples
- 类层次：IdentifiedObject → PowerSystemResource → Equipment → ConductingEquipment → PowerTransformer → 5个国标子类
- 关键类：PowerTransformer、PowerTransformerEnd、RatioTapChanger、TransformerEnd、Terminal、ConnectivityNode
- 参数覆盖：额定容量/电压/电流/阻抗电压/空载损耗/负载损耗/空载电流/温升限值（GB/T 6451-2015 / GB 1094.x）
- 验证：rdflib 7.6.0 parse 无报错，430 triples 加载成功
- 注：PDF 工具链（pdftoppm）未安装，参数基于标准内容知识直接构建；后续可补充实测数值个体
- 依赖 wiki：[[details/数字孪生-本体知识库]]
- 下一步：Step 1.1.3 — 四维 OWL 扩展 Schema（four_dim_ext.owl + core_relations.ttl）

## [2026-04-21] phase1-step1.1.3 | 四维 OWL 扩展 Schema 完成
- 动作：实现
- 产物：`schema/four_dim_ext.owl`、`schema/core_relations.ttl`
- four_dim_ext.owl：695 Triples / 107 Classes / 28 DataProperties / 9 AnnotationProps / 7 NamedIndividuals
  - 维1结构维：TransformerTank/MagneticCore/Winding/Bushing/TapChangerUnit/CoolingSystem/ProtectionDevice等19个部件类
  - 维2状态维：4个状态等级 + 20个监测量类（含DGA 7气体/油质4参数/热参数3类/电气3类/机械2类）+ 2个劣化指标
  - 维3规则维：DGA诊断方法（三比值/Duval/Rogers/TDCG/CO-CO2比值）+ 3档阈值判据 + 5类运维规程 + 4个保护逻辑
  - 维4知识维：12个故障模式（绝缘4/热4/机械4）+ 3类因果因素 + 5类维护动作 + 7个三比值故障编码个体
- core_relations.ttl：161 Triples / 27 ObjectProperties（6组）
  - G1结构：hasPart/isPartOf/equippedWith/cooledBy/insulatedBy
  - G2状态：hasCurrentState/hasMonitoringQuantity/measuredFor/indicatesState/hasDegradationIndicator
  - G3规则：governedBy/evaluatedBy/hasThreshold/applicableTo/triggersAction/triggersProtection
  - G4知识：causedBy/indicatesFailure/evolvesTo/coOccursWith/mitigatedBy/affectsComponent
  - G5综合：verifiedBy/requires/respondsTo
  - G6证据：normativelyBoundBy/supersededBy
- 验证：rdflib 7.6.0 parse 全部无报错
- 依赖 wiki：[[details/数字孪生-本体知识库]]
- 下一步：Step 1.1.4 — 手工试点建模（50-100 黄金样本节点）

## [2026-04-21] phase1-step1.1.4 | 黄金样本建模完成
- 动作：实现
- 产物：`data/knowledge_base/gold_samples.ttl`
- 内容：81 个命名个体 / 合并后总 Triples 1889
- 三台典型变压器：
  - T1：220kV 三绕组自耦变压器（正常状态，完整四维建模）
    - 14个部件实例 + 3个绕组端 + 14个监测量 + 1个OLTC
  - T2：110kV 双绕组（C2H2 超注意值，三比值诊断 → 低能量放电）
    - 三比值编码(0,1,1)，生成诊断结论个体+维护动作
  - T3：35kV 双绕组（CO/CO2偏高，固体绝缘热老化，建议糠醛分析）
    - CO/CO2比值=0.121，关联InsulationHotspotFault故障模式
- 覆盖：结构维(部件层次) + 状态维(DGA/油质/温度) + 规则维(诊断结论) + 知识维(故障模式关联)
- 验证：rdflib 无报错，81 NamedIndividual 全部加载
- 下一步：Step 1.1.5 — Schema 规范冻结（写规范文档 + git tag）

## [2026-04-21] phase1-step1.1.5 | Schema 规范冻结 ✓
- 动作：文档 + 验证
- 产物：
  - `docs/ontology-schema-spec-v1.0.md`（Schema 设计规范与 LLM Agent 使用指南）
  - `schema/shapes.ttl`（SHACL 约束形状，4 个 NodeShape）
- SHACL 验证结果：Conforms: True（修复 4 处 bdt:standardRef 缺失）
- SPARQL 冒烟测试：Q1-Q4 全部通过
  - Q1 变压器清单：1号主变180MVA/220kV、2号主变63MVA/110kV、3号变压器10MVA/35kV
  - Q2 DGA超注意值：T2(H2=210, C2H2=8.5)、T3(CO=580, CO2=4800)
  - Q3 诊断结论：T2→LowEnergyDischargeFault、T3→InsulationHotspotFault
  - Q4 T2部件树：6个部件正确返回
- 最终统计：1896 Triples / 130 Classes / 33 ObjectProp / 69 DataProp / 95 NamedIndividuals
- 里程碑 M1 Phase 1 Schema 骨架 **全部完成**（1.1.1～1.1.5）
- 下一步：Phase 2 Step 1.2.1 — 语料库标准化（doc_index.db）

## [2026-04-21] phase2-step1.2.1 | 语料库标准化完成
- 动作：实现
- 产物：
  - `src/pipeline/init_db.py`（更新：新增 doc_registry 表 + evidence_index.doc_id 列）
  - `src/pipeline/corpus_builder.py`（新建：PDF/DOCX 提取 + 章节分块 + 写库）
  - `src/pipeline/build_corpus.py`（新建：P1 文档列表 CLI 入口）
  - `src/tests/test_corpus_builder.py`（新建：13 个单元测试，全绿）
- 构建结果（data/evidence/doc_index.db）：
  - doc_registry: 5 行（P1 文档全部注册）
  - evidence_index: 293 块，URI 格式 doc://<standard_id>/<section>
  - GB1094-1-2013: 155 块（有效文本层）
  - GB-T6451-2015/DL-T722-2014/DL572-2010/JB-T501-2006: 占位块（扫描 PDF，待 OCR）
- 测试：pytest 13/13 通过，0.57s
- 注：4 个扫描件已标注 [SCANNED_PAGE]，Phase 2.2 Prompt 工程需针对占位块做特殊处理
- 下一步：Step 1.2.2 — 抽取 Agent Prompt 工程与迭代

## [2026-04-23] phase2-step1.2.2 | 抽取 Agent Prompt 工程完成
- 动作：实现
- 产物：
  - `src/pipeline/prompts.py`（新建：三类 Prompt 模板 + 渲染函数 + extractor 路由）
  - `src/pipeline/extract_agent.py`（新建：读块→LLM→validate→写库，含 CLI 入口）
  - `src/pipeline/init_db.py`（更新：新增 extraction_results 表 + 索引）
  - `src/tests/test_extract_agent.py`（新建：15 个单元测试，全绿）
  - `docs/step1.2.1-corpus-standardization.md`（新建：step1.2.1 开发过程文档）
  - `docs/step1.2.2-prompt-engineering.md`（新建：step1.2.2 开发过程文档）
- 三类提取器：monitoring_qty（维2状态维）/ diagnostic（维3规则维）/ maintenance（维3规则维）
- 路由逻辑：文档 dimension 含 S/St → monitoring_qty；含 R/K → diagnostic
- 验证机制：rdflib parse Turtle + 正则提取 bdt:confidence 均值
- 修复：中文乱码（PyMuPDF → pdfplumber）；rdflib 测试须用 .venv/Scripts/python.exe
- 测试：pytest 15/15 通过，0.76s（.venv 环境）
- 下一步：Step 1.2.3 — 三 Agent 流水线实现（抽取 → 校验 → 仲裁）

## [2026-04-23] phase2-step1.2.3a | 校验 Agent 表初始化（TDD）
- 动作：实现
- 产物：
  - `src/tests/test_pipeline.py`（新建：集成测试，验证 validation_results 表创建）
  - `src/pipeline/init_db.py`（更新：新增 validation_results 表 + idx_val_result / idx_val_arb 索引）
  - `docs/step1.2.3-validation-table-setup.md`（新建：step1.2.3a 开发过程文档）
- 表设计：8 字段（val_id/result_id/has_evidence_uri/has_confidence/needs_arb/arb_decision/arb_turtle/validated_at）
- 约束：result_id UNIQUE（一对一关系），supports 二次校验
- 索引：idx_val_result（按 result_id 查询）+ idx_val_arb（待仲裁筛选）
- TDD 流程：RED(test fail) → GREEN(表创建) → IMPROVE(全套测试验证)
- 测试：pytest src/tests/ 58/58 通过（新增 1 个 + 既有 57 个无回归）
- 下一步：Step 1.2.3b — 校验 Agent Prompt + 业务逻辑（字段完整性/Turtle 语法/仲裁判定）

## [2026-04-23] phase2-step1.2.3 | 三 Agent 流水线实现完成
- 动作：实现
- 产物：
  - `src/pipeline/validate_agent.py`（新建：结构检查+置信度阈值+写 validation_results）
  - `src/pipeline/arbitrate_agent.py`（新建：LLM 仲裁 + accept/reject/repair + DB 更新）
  - `src/pipeline/pipeline.py`（新建：三段编排 + export_approved + CLI）
  - `src/pipeline/init_db.py`（更新：新增 validation_results 表 + 2 索引）
  - `src/tests/test_validate_agent.py`（新建：6 个单元测试，全绿）
  - `src/tests/test_arbitrate_agent.py`（新建：7 个单元测试，全绿，mock LLM）
  - `src/tests/test_pipeline.py`（新建+更新：3 个集成测试，全绿）
  - `docs/step1.2.3-pipeline.md`（新建：开发过程文档）
- 流水线架构：run_extraction → validate_all → arbitrate_all → export_approved
- 校验逻辑：纯正则（无 rdflib 开销），LOW_CONF_THRESHOLD=0.7
- 仲裁输出：DECISION: accept|reject|repair 结构化格式，容错解析
- 导出：rdflib 合并 Turtle，写入 data/knowledge_base/extracted_triples.ttl
- 测试：pytest src/tests/ 73/73 通过，无回归（.venv 环境）
- 下一步：Step 1.2.4 — 语料块质量过滤器

## [2026-04-25] step1.2.4 | 语料块质量过滤器（三层决策+LLM兜底）
- 动作：实现（TDD，feat/chunk-quality-filter worktree）
- 产物：src/pipeline/chunk_filter.py、src/tests/test_chunk_filter.py、docs/step1.2.4-chunk-quality-filter.md
- 依赖 wiki：无（纯工程实现）
- 核心设计：
  - 层1 结构硬接受（数字编号+中文章节+附录，无内容关键词）
  - 层2 噪声硬拒绝（8条正则+短行数字前缀启发式）
  - 层3a 自适应评分（CJK中位数×20%文档级动态阈值）
  - 层3b LLM回退（injectable llm_caller=None，默认跳过）
  - splitter _MIN_CHUNK→_MIN_RAW_CHUNK=10，放行短块交给过滤器处理
- 测试：63/63 通过，chunk_filter.py 覆盖率 100%
- 下一步：Step 1.2.5 — 人机协同审核界面

## [2026-04-26] step1.2.5 | 人机协同审核界面（HITL）完成
- 动作：实现（feat/step-1.2.5-review-ui worktree，Ultraplan 云端生成 + 本地验证）
- 产物：
  - `src/review_ui/app.py`（FastAPI 路由：5 个接口）
  - `src/review_ui/db.py`（SQLite 查询层：队列/详情/决策/统计）
  - `src/review_ui/templates/`（base/list/detail 三模板，Jinja2）
  - `src/pipeline/init_db.py`（新增 human_reviews 表 + arb_note 列）
  - `src/pipeline/pipeline.py`（export_approved 优先使用人工决策）
  - `src/pipeline/llm_client.py`（默认模型改为 deepseek-ai/deepseek-v4-pro）
  - `src/tests/test_review_ui.py`（14 个测试，全绿）
  - `docs/step1.2.5-review-ui.md`（开发文档）
- 架构亮点：
  - HITL 四层分层：规则过滤→置信度统计→LLM仲裁→人工审核
  - Post-LLM + Override：LLM 先全量仲裁，人工可覆盖任意决策
  - 三队列模式：pending（needs_arb=1 待审）/ arb0（needs_arb=0 spot-check）/ all
  - 决策溯源分离：human_reviews 独立于 validation_results，形成完整审计链
  - Ask LLM 按钮：调用 deepseek-v4-pro 生成 Turtle 修复建议
- 测试：14/14 通过，含 HTTP 层、DB 层、export_approved 优先级验证
- 启动命令：`python -m uvicorn src.review_ui.app:app --host 0.0.0.0 --port 8765 --reload`
- 下一步：Step 1.2.5（续）批量运行流水线 + 指标评估

## [2026-04-27] step1.2.6 | 批量运行与指标评估完成
- 动作：实现（TDD，feat/step-1.2.5-batch-metrics worktree）
- 产物：
  - `src/pipeline/batch_runner.py`（新建：多标准循环编排，skip-existing 断点续跑，dry-run 成本预估）
  - `src/pipeline/metrics.py`（新建：三维指标采集，Markdown 报告，专家抽样 CSV）
  - `src/pipeline/extract_agent.py`（更新：新增 skip_uris 参数，向后兼容）
  - `src/pipeline/pipeline.py`（更新：透传 skip_uris 参数）
  - `src/tests/test_batch_runner.py`（新建：13 个测试，含 CRITICAL 回归测试）
  - `src/tests/test_metrics.py`（新建：8 个测试）
  - `docs/step1.2.5-batch-metrics-evaluation.md`（开发文档）
- 核心设计：
  - skip-existing：get_done_uris() 传 skip_uris，支持断点续跑
  - 三维指标：抽取阶段（confidence 分布）/ 仲裁闸门（arb_accept/repair/reject 限 needs_arb=1）/ KB（rdflib 解析个体数/关系数/溯源率）
  - 验收目标自动对照：达成/未达成/pending 三态
  - CRITICAL 修复：skip_uris 语义反转 bug（code-reviewer 发现），增加专项回归测试
- 测试：21/21 通过，新模块覆盖率 83%，全套 152 tests 无回归
- 下一步：Phase 3 — Step 1.3.1 Evidence URI 规范实现

## [2026-04-27] step1.3.1 | Evidence URI 规范实现完成
- 动作：实现（TDD，feat/step-1.3.1-evidence-uri worktree）
- 产物：
  - `src/pipeline/evidence_binder.py`（新建：URI 解析/resolvability 校验/已审核 TTL 导出）
  - `src/tests/test_evidence_binder.py`（新建：18 个测试，覆盖率 96%）
  - `docs/step1.3.1-evidence-uri-spec.md`（形式化规范文档）
- 核心设计：
  - parse_evidence_uris：rdflib 解析替代正则，去重，handle 空输入
  - resolve_uri：精确匹配 evidence_index，支持中文/空格 URI
  - audit_traceability：扫描已批准记录（human > arb 决策优先级），逐 URI 验证 resolvability，返回 TraceabilityReport
  - export_approved_ttl：合并输出 approved_kb.ttl，human repair 使用修复 turtle，统一前缀头，rdflib 可解析
  - 与 validate_agent 的分工：validate_agent 做 presence check，evidence_binder 做 resolvability check
- URI 规范：doc://<standard_id>/<section_path>，保留中文/空格（不 URL 编码），与 DB 存储一致
- 测试：18/18 通过，全套 156 tests 无回归（4 个失败为已知环境依赖缺失）
- 下一步：Step 1.3.2 版本控制方案（Git tag + 自动变更摘要）

## [2026-04-27] step1.3.2 | 知识库版本控制方案实现完成
- 动作：实现（TDD，feat/step-1.3.2-kb-versioner worktree）
- 产物：
  - `src/pipeline/kb_versioner.py`（新建：版本快照创建/语义 diff/版本历史查询）
  - `src/tests/test_kb_versioner.py`（新建：11 个测试，覆盖率 87%）
  - `src/pipeline/init_db.py`（修改：追加 kb_versions 表）
  - `docs/step1.3.2-kb-versioner-spec.md`（规范文档）
- 核心设计：
  - create_version：先查 DB 唯一性 → 导出 TTL → rdflib 计数 → 写 kb_versions → 可选 git tag
  - diff_versions：纯函数，rdflib Graph set 操作（added/removed/modified_subjects），与 prefix 格式无关
  - list_versions：按 version_id 升序返回 KbVersion 列表
  - 快照不可变：重复 tag 在写文件前拦截，已有快照内容不被覆盖（code-reviewer HIGH 修复）
- 测试：11/11 通过，覆盖率 87%
- 下一步：Step 1.3.3 Confidence 评分体系实现

## [2026-04-28] step1.3.3 | Confidence 评分体系实现
- 动作：实现
- 产物：src/pipeline/confidence_scorer.py、src/tests/test_confidence_scorer.py、docs/step1.3.3-confidence-scorer-spec.md
- 核心设计：
  - compute_confidence：纯函数，来源权重（standard=1.0/expert=0.85/data=0.7/llm_inferred=0.4）+ 专家验证加成（data/llm_inferred +0.15）+ 时间衰减（data类 10年衰减50%）
  - score_result/score_all：DB集成，provenance 从 Turtle 的 bdt:provenance 属性解析（默认 llm_inferred），expert_verified 从 human_reviews.decision 读取
  - 多 provenance 冲突取最保守值（code-reviewer MEDIUM 修复）
  - ConfidenceBreakdown：frozen dataclass，含 result_id/provenance/expert_verified/age_days/base_score/final_score
- 测试：20/20 通过，覆盖率 91%（含时间衰减 DB 集成测试）
- 下一步：Step 1.3.4 双模态一致性验证（≥95% 一致率）
