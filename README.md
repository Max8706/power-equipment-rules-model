# 知识底座构建

> 为变电设备数字孪生构建四维本体知识底座，支撑 Hermes 式 Agent 知识检索与符号推理

## 目标与范围

聚焦变压器设备，构建基于 IEC CIM + OWL 四维扩展的本体 Schema，通过 LLM 三 Agent 流水线批量抽取知识三元组，建立证据链版本化管理与标准查询 API，形成可供研究内容二（Agent 推理层）调用的知识底座。

**设备范围**：变压器（首期），后续扩展至断路器、GIS。

## 知识输入（wiki 依赖）

- [[details/数字孪生-规则模型]]
- [[details/数字孪生-本体知识库]]
- [[details/数字孪生-状态评价体系]]
- [[details/数字孪生-变电设备数字孪生科技项目申报指南-Hermes式Agent架构升级建议]]
- [[details/数字孪生-变电设备数字孪生科技项目申报指南-Hermes式Agent架构升级建议-研究内容一知识层可执行步骤]]
- [[details/数字孪生-变电设备数字孪生科技项目申报指南-Hermes式Agent架构升级建议-研究内容一知识层成果载体示例]]
- [[reports/数字孪生-规则模型项目指南-v1]]

## 交付物

| 序号 | 交付物 | 位置 |
|------|--------|------|
| 1 | 本体文件（Schema + 知识库三元组） | `schema/` + `data/knowledge_base/` |
| 2 | 批量构建流水线（三 Agent） | `src/pipeline/` |
| 3 | 查询 API 服务（FastAPI + SPARQL） | `src/api/` |
| 4 | 人机协同审核界面 | `src/review_ui/` |
| 5 | 本体设计规范文档 v1.0 | `docs/ontology-schema-spec-v1.0.md` |
| 6 | 验收报告 | `outputs/acceptance-report.md` |

## 里程碑

- [x] **M0** Phase 0：技术选型与环境搭建 ✓ 2026-04-20
- [ ] **M1** Phase 1：四维本体 Schema 骨架冻结（5-7 周）
  - [x] 1.1.1 知识源清单 + 专家访谈提纲 ✓ 2026-04-21
  - [x] 1.1.2 IEC CIM 设备类提取（`schema/base_cim.ttl`）✓ 2026-04-21
  - [x] 1.1.3 四维 OWL 扩展 Schema 设计（`schema/four_dim_ext.owl` + `schema/core_relations.ttl`）✓ 2026-04-21
  - [x] 1.1.4 手工试点建模（50-100 黄金样本节点）✓ 2026-04-21
  - [x] 1.1.5 Schema 规范冻结（tag `ontology-schema-v1.0`）✓ 2026-04-21
- [ ] **M2** Phase 2：LLM 批量构建（7-9 周）
  - [x] 1.2.1 语料库标准化（`data/evidence/doc_index.db`）✓ 2026-04-21
  - [x] 1.2.2 抽取 Agent Prompt 工程与迭代 ✓ 2026-04-23
  - [x] 1.2.3 三 Agent 流水线实现（抽取 → 校验 → 仲裁）✓ 2026-04-23
  - [x] 1.2.4 语料块质量过滤器（三层决策+LLM兜底）✓ 2026-04-25
  - [x] 1.2.5 人机协同审核界面（HITL 4层架构 + FastAPI UI）✓ 2026-04-26
  - [x] 1.2.6 批量运行与指标评估（batch_runner + metrics，skip-existing 断点续跑）✓ 2026-04-27
- [ ] **M3** Phase 3：证据链绑定与版本化管理（3-4 周）
  - [x] 1.3.1 Evidence URI 规范实现（evidence_binder + URI spec + approved TTL 导出）✓ 2026-04-27
  - [x] 1.3.2 版本控制方案（Git tag + 自动变更摘要）✓ 2026-04-27
  - [x] 1.3.3 Confidence 评分体系实现（confidence_scorer + 20 tests，来源权重+专家验证+时间衰减）✓ 2026-04-28
  - [ ] 1.3.4 双模态一致性验证（≥95% 一致率）
  - [ ] 1.3.5 本体查询 API 实现（SPARQL + 多跳游走）
- [ ] **M4** Phase 4：验收与交付（2 周）

**总计约 18-22 周（变压器聚焦阶段）**

## 当前阶段

**Phase 3（进行中）** — Step 1.3.3 Confidence 评分体系已完成，下一步：Step 1.3.4 双模态一致性验证

## 技术选型（已确认）

| 决策项 | 选择 | 理由 |
|--------|------|------|
| 本体基础层 | IEC CIM + OWL 四维扩展 | 与国网/南网系统互操作 |
| 设备范围 | 变压器（首期） | 语料最丰富、故障类型最典型 |
| 编程语言 | Python（owlready2 / rdflib） | OWL/RDF 生态完整 |
| 符号推理引擎 | SWI-Prolog / Soufflé | Datalog 规则层推理 |
| 查询服务 | Oxigraph / GraphDB | SPARQL 1.1 标准接口 |
| 抽取模型 | Claude Sonnet（故障/决策类）/ Haiku（规程类） | 成本与质量平衡 |

## 验收指标（变压器聚焦期）

| 指标 | 目标值 |
|------|--------|
| 本体概念数 | ≥500 |
| 关系实例数 | ≥1500 |
| 可执行 Datalog 规则数 | ≥100 条 |
| 构建准确率（专家抽样 200 条） | ≥90% |
| 可溯源率（evidence_uri 非空） | 100% |
| 双模态一致率 | ≥95% |
| API P99 响应时间 | ≤200ms |
| API 总建设成本 | ≤¥200 |

## 相关文档

- [docs/](docs/) — PRD、技术方案、任务清单（按需建立）
- wiki 参考：[[details/数字孪生-变电设备数字孪生科技项目申报指南-Hermes式Agent架构升级建议-研究内容一知识层可执行步骤]]
