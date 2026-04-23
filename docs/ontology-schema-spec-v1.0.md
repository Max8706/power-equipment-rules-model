# 变压器知识底座本体 Schema 规范 v1.0

> 本文件是 `schema/` 目录下三个文件的设计规范与使用指南，
> 同时作为 LLM 抽取 Agent（Phase 2）的 Prompt 工程参考手册。

**冻结日期**：2026-04-21  
**版本标签**：`ontology-schema-v1.0`  
**维护者**：知识底座构建项目组

---

## 一、文件结构总览

```
schema/
├── base_cim.ttl        # 层1：IEC CIM 61970-301 变压器类 + 国标参数扩展
├── four_dim_ext.owl    # 层2：四维本体扩展（结构/状态/规则/知识）
└── core_relations.ttl  # 层3：核心关系集（27 个 ObjectProperty）

data/knowledge_base/
└── gold_samples.ttl    # 黄金样本（手工建模，作为 LLM 流水线校准基准）
```

**导入关系**：`four_dim_ext.owl` → `owl:imports base_cim.ttl`；`gold_samples.ttl` → `owl:imports four_dim_ext.owl`

---

## 二、命名空间约定

| 前缀 | URI | 用途 |
|------|-----|------|
| `cim:` | `https://cim.ucaiug.io/ns#` | IEC CIM 61970-301 原生类/属性（禁止修改语义） |
| `bdt:` | `https://dtwin.local/ns/base#` | 国标参数扩展（属性 + 辅助类） |
| `:` | `urn:substation:ontology:` | 四维扩展类、关系、规则个体 |
| `inst:` | `urn:substation:instance:` | 设备/部件/监测量命名个体 |

**规则**：
- 不允许在 `cim:` 命名空间下新增类或属性
- 在 CIM 类上追加国标属性，统一使用 `bdt:` 前缀
- 领域特定的类（维1～维4）使用 `:` 前缀（即 `urn:substation:ontology:`）

---

## 三、四维模型设计原则

### 3.1 维度定义

| 维度 | 英文 | 核心问题 | 典型类 |
|------|------|---------|--------|
| 维1 结构维 | Structure | 设备由什么组成？ | `:PhysicalComponent` 子类 |
| 维2 状态维 | State | 设备现在状态如何？ | `:MonitoringQuantity` 子类 |
| 维3 规则维 | Rule | 如何判断和处置？ | `:DiagnosticMethod`、`:MaintenanceProcedure` |
| 维4 知识维 | Knowledge | 为什么会出现这种故障？ | `:FailureMode`、`:CausalFactor` |

### 3.2 关系分组

关系集分 6 组（`core_relations.ttl`）：

```
G1 结构关系   hasPart / isPartOf / equippedWith / cooledBy / insulatedBy
G2 状态关系   hasCurrentState / hasMonitoringQuantity / measuredFor /
              indicatesState / hasDegradationIndicator
G3 规则关系   governedBy / evaluatedBy / hasThreshold / applicableTo /
              triggersAction / triggersProtection
G4 知识关系   causedBy / indicatesFailure / evolvesTo / coOccursWith /
              mitigatedBy / affectsComponent
G5 综合关系   verifiedBy / requires / respondsTo
G6 证据关系   normativelyBoundBy / supersededBy
```

---

## 四、类命名规范

| 类型 | 规则 | 示例 |
|------|------|------|
| CIM 原生类 | `PascalCase`，与 IEC 61970-301 完全一致 | `PowerTransformer` |
| 国标子类 | `PascalCase`，`bdt:` 前缀 | `bdt:AutoTransformer` |
| 四维扩展类 | `PascalCase`，`:` 前缀 | `:InsulationHotspotFault` |
| 监测量类 | `DGA_` + 分子式（气体）；描述词（其他） | `:DGA_C2H2`、`:TopOilTemperature` |
| 故障模式类 | 名词短语 + `Fault` 或 `Defect` | `:LowEnergyDischargeFault` |
| 规程类 | 动名词或名词短语 + `Procedure`/`Inspection` | `:ConditionBasedInspection` |

---

## 五、属性命名规范

### 5.1 数据属性（DatatypeProperty）

| 规则 | 示例 |
|------|------|
| `camelCase` | `ratedU`、`measuredValue` |
| 带单位的属性名末尾加 `_单位` | `noLoadLoss_kW`、`ratedU_kV` |
| 布尔属性以 `is` 或 `has` 开头 | `exceedsThreshold`、`ltcFlag` |
| 日期属性以 `Date` 结尾 | `measurementDate`、`assessmentDate` |

### 5.2 注解属性

每个属性或类应尽量包含：

```turtle
bdt:standardRef  "标准编号 §条款"   # 国标依据
bdt:unit         "计量单位"          # 数值单位
rdfs:comment     "说明文字"          # 语义解释
```

### 5.3 证据链属性（所有个体必填）

```turtle
bdt:evidenceURI  "doc://<标准编号>/<章节>#<条款>"^^xsd:anyURI
bdt:confidence   0.95   # LLM 抽取置信度 [0.0, 1.0]，手工建模设为 1.0
```

---

## 六、监测量建模规范

每个 `:MonitoringQuantity` 个体**必须**包含以下属性：

```turtle
inst:T1_DGA_H2 a :DGA_H2 , owl:NamedIndividual ;
    :measuredValue       45.0 ;          # 必填：实测值（xsd:decimal）
    :unit                "μL/L" ;        # 必填：计量单位
    :measurementDate     "2026-03-15"^^xsd:date ;  # 必填
    :thresholdAttentionValue  150.0 ;    # 推荐：注意值
    :exceedsThreshold    false ;         # 推荐：是否超阈值
    :measuredFor         inst:T1 ;       # 必填：关联设备
    bdt:standardRef      "DL/T 722-2014 表1" .     # 必填：判断依据
```

---

## 七、DGA 三比值编码规范

依据 DL/T 722-2014 §5.1 / IEC 60599：

### 7.1 比值计算

| 比值编号 | 计算式 | 范围→编码 |
|----------|--------|---------|
| R1 | CH₄ / H₂ | <0.1→0, 0.1-1→1, 1-3→2, ≥3→2 |
| R2 | C₂H₂ / C₂H₄ | <0.1→0, 0.1-3→1, ≥3→2 |
| R3 | C₂H₄ / C₂H₆ | <1→0, 1-3→1, ≥3→2 |

### 7.2 故障编码映射

| 编码(R1,R2,R3) | 故障类型 | 对应 `:` 个体 |
|--------------|--------|-------------|
| (0,0,0) | 正常老化 | `:NormalAgingFault` |
| (1,0,0) | 局部放电（低能量） | `:PartialDischargeFault` |
| (1,1,0) | 局部放电 + 过热 | `:PartialDischargeFault` |
| (0,1,2) | 高能量放电（弧光） | `:HighEnergyDischargeFault` |
| (0,1,1) | 低能量放电 | `:LowEnergyDischargeFault` |
| (0,2,2) | 高能量放电 | `:HighEnergyDischargeFault` |
| (2,2,0) | 热故障 < 300°C | `:LowTempThermalFault` |
| (2,2,1) | 热故障 300-700°C | `:MidTempThermalFault` |
| (2,2,2) | 热故障 > 700°C | `:HighTempThermalFault` |

### 7.3 DGA 注意值（DL/T 722-2014 表1）

| 气体 | 110kV 注意值 (μL/L) | 220kV 注意值 (μL/L) |
|------|-------------------|-------------------|
| H₂   | 150 | 150 |
| CH₄  | 100 | 100 |
| C₂H₂ | 5   | 5   |
| C₂H₄ | 100 | 100 |
| C₂H₆ | 100 | 100 |
| CO   | 300 | 700 |
| CO₂  | 2500 | 7000 |

---

## 八、设备状态分级规范

依据 DL 572-2010 §6：

| 状态类 | 含义 | `:` 个体 |
|--------|------|---------|
| `:NormalOperationState` | 正常运行，各量均在正常范围 | — |
| `:AbnormalOperationState`（一般缺陷） | 有异常但不影响安全运行 | `stateSeverityLevel "一般缺陷"` |
| `:AbnormalOperationState`（严重缺陷） | 需限期消缺 | `stateSeverityLevel "严重缺陷"` |
| `:FaultState` | 已发生故障，需立即处理 | — |

---

## 九、LLM 抽取 Agent 使用指南

Phase 2 的三 Agent 流水线从标准文档中抽取三元组时，**必须**遵守：

### 9.1 抽取目标类型优先级

```
P1（必抽）：
  - MonitoringQuantity 子类实例（含阈值/单位/标准依据）
  - DiagnosticCriterion 实例（判据条件 + 故障结论）
  - MaintenanceProcedure 实例（条件 → 动作）

P2（推荐抽取）：
  - PhysicalComponent 子类（新型部件）
  - FailureMode 实例（新故障模式）
  - CausalFactor 实例（新致因）

P3（可选）：
  - 标准参数值更新（对现有个体的 measuredValue/threshold 修正）
```

### 9.2 输出格式要求

抽取 Agent 输出的三元组**必须**是合法 Turtle 片段，且满足：

```turtle
# 最小完整个体示例：
inst:<uuid> a :<ClassName> , owl:NamedIndividual ;
    cim:IdentifiedObject.name "<人类可读名称>" ;
    :<key_property> <value> ;
    bdt:evidenceURI "doc://<标准编号>/<章节>#<条款>"^^xsd:anyURI ;
    bdt:confidence <0.0~1.0> .
```

### 9.3 禁止行为

- **禁止**在 `cim:` 命名空间下新增类或属性
- **禁止**修改已冻结的 Schema 类/属性（只能追加新个体）
- **禁止**输出不带 `bdt:evidenceURI` 的监测量/判据个体
- **禁止**将不确定内容的 `confidence` 设为 > 0.9

---

## 十、SPARQL 查询接口规范

推荐查询模式（供 Phase 3 API 参考）：

### Q1：列出所有变压器及额定容量

```sparql
PREFIX cim: <https://cim.ucaiug.io/ns#>
PREFIX bdt: <https://dtwin.local/ns/base#>

SELECT ?transformer ?name ?ratedS_MVA ?voltageLevel WHERE {
  ?transformer a cim:PowerTransformer ;
               cim:IdentifiedObject.name ?name ;
               cim:PowerTransformer.PowerTransformerEnd ?end .
  ?end bdt:PowerTransformerEnd.windingNumber 1 ;
       cim:PowerTransformerEnd.ratedS ?ratedS_MVA ;
       bdt:PowerTransformerEnd.voltageLevel_kV ?voltageLevel .
}
ORDER BY DESC(?ratedS_MVA)
```

### Q2：查找 DGA 超注意值的监测量

```sparql
PREFIX : <urn:substation:ontology:>
PREFIX inst: <urn:substation:instance:>

SELECT ?qty ?name ?value ?unit ?transformer WHERE {
  ?qty a ?qtyClass ;
       cim:IdentifiedObject.name ?name ;
       :measuredValue ?value ;
       :unit ?unit ;
       :exceedsThreshold true ;
       :measuredFor ?transformer .
  ?qtyClass rdfs:subClassOf* :MonitoringQuantity .
}
```

### Q3：根据三比值编码查诊断结论

```sparql
PREFIX : <urn:substation:ontology:>

SELECT ?diagnosis ?conclusion ?failureMode ?action WHERE {
  ?diagnosis a :DGADiagnosis ;
             :diagnosisConclusion ?conclusion ;
             :indicatesFailure ?failureMode ;
             :triggersAction ?action .
  OPTIONAL { ?action :actionDescription ?actionDesc }
}
```

### Q4：获取设备的完整部件树

```sparql
PREFIX : <urn:substation:ontology:>

SELECT ?transformer ?component ?componentType WHERE {
  ?transformer a cim:PowerTransformer ;
               cim:IdentifiedObject.name ?name .
  ?transformer :hasPart+ ?component .
  ?component a ?componentType .
  FILTER(?name = "2号主变")
}
```

---

## 十一、版本演化规则

1. **仅追加原则**：Schema 冻结后，只允许新增类/属性/个体，不允许删除或修改已有定义
2. **废弃标记**：需要废弃的类/属性，加 `owl:deprecated true` 注解，保留至少两个版本
3. **版本号**：语义版本 `MAJOR.MINOR.PATCH`
   - `MAJOR`：不兼容的类层次重构
   - `MINOR`：新增类或关系组
   - `PATCH`：新增个体或注解补充
4. **Git 标签**：每次 MINOR 及以上版本变更，打 `ontology-schema-vX.Y.Z` tag

---

## 十二、文件统计（v1.0 冻结时）

| 文件 | Classes | ObjectProp | DataProp | AnnoProp | Named Individuals | Triples |
|------|---------|------------|----------|----------|-------------------|---------|
| `base_cim.ttl` | 23 | 6 | 41 | 3 | 7 | 430 |
| `four_dim_ext.owl` | 107 | — | 28 | 9 | 7 | 695 |
| `core_relations.ttl` | — | 27 | — | — | — | 161 |
| `gold_samples.ttl` | — | — | — | — | 81 | ~600 |
| **合计** | **130** | **33** | **69** | **12** | **95** | **1889** |
