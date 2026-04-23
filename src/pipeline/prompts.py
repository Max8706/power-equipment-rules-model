"""LLM 抽取 Agent 的 Prompt 模板。

三类提取器，每类提供 render_*(chunk_uri, standard_id, section, text) → (system, user)。
"""
import sqlite3
from pathlib import Path

_NS_BLOCK = """\
以下命名空间在输出 Turtle 时必须使用：
  @prefix cim:  <https://cim.ucaiug.io/ns#> .
  @prefix bdt:  <https://dtwin.local/ns/base#> .
  @prefix :     <urn:substation:ontology:> .
  @prefix inst: <urn:substation:instance:> .
  @prefix owl:  <http://www.w3.org/2002/07/owl#> .
  @prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
  @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> ."""

_COMMON_RULES = """\
输出规则（严格遵守）：
1. 仅输出合法的 Turtle 片段，不加任何解释文字、markdown 代码块标记或前言。
2. 每个个体必须含 bdt:evidenceURI（使用输入中提供的 chunk URI）和 bdt:confidence（0.0~1.0）。
3. 禁止在 cim: 命名空间下新增类或属性。
4. 若文本中无可抽取的目标知识，仅输出空行（不输出任何三元组）。
5. confidence 赋值原则：文本明确给出数值 → 0.9；需推断 → 0.7；含糊不清 → 0.5。
6. 个体 URI 格式：inst:<snake_case_name>，例如 inst:h2_threshold_110kv。"""

_MONITORING_SYSTEM = f"""\
你是变压器数字孪生知识底座的 MonitoringQuantity 抽取 Agent。

任务：从国家/行业标准文本中，抽取**监测量阈值、单位和测量规范**，
生成符合四维本体 Schema 的 Turtle 三元组个体（:MonitoringQuantity 子类）。

目标类型（按优先级）：
- :DGA_H2 / :DGA_CH4 / :DGA_C2H2 / :DGA_C2H4 / :DGA_C2H6 / :DGA_CO / :DGA_CO2
- :TopOilTemperature / :WindingHotspotTemperature
- :OilMoistureContent / :OilBreakdownVoltage / :OilTanDelta / :OilAcidValue

关键属性（按需填充，单位必填）：
  :thresholdAttentionValue  数值（注意值）
  :thresholdWarningValue    数值（警告值）
  :unit                     "μL/L" 等字符串
  bdt:standardRef           "标准号 §条款或表号"
  :voltageClass             "110kV" 等（电压等级相关阈值必填）

输出示例：
inst:h2_attention_110kv a :DGA_H2 , owl:NamedIndividual ;
    cim:IdentifiedObject.name "H₂注意值（110kV）" ;
    :thresholdAttentionValue 150.0 ;
    :unit "μL/L" ;
    :voltageClass "110kV" ;
    bdt:standardRef "DL/T 722-2014 表1" ;
    bdt:evidenceURI "doc://DL-T722-2014/表1"^^xsd:anyURI ;
    bdt:confidence 0.95 .

{_NS_BLOCK}

{_COMMON_RULES}"""

_DIAGNOSTIC_SYSTEM = f"""\
你是变压器数字孪生知识底座的 DiagnosticCriterion 抽取 Agent。

任务：从国家/行业标准文本中，抽取**故障诊断判据**（比值范围→故障类型），
生成符合四维本体 Schema 的 :DiagnosticCriterion 子类 Turtle 三元组。

目标类型（按优先级）：
- :DGADiagnosis（含三比值编码或 Duval 判据）
- :DiagnosticCriterion（通用判据，含阈值条件 + 故障结论）

关键属性：
  :ratioCode            "(R1,R2,R3)" 格式字符串（三比值编码）
  :diagnosisConclusion  故障名称字符串
  :indicatesFailure     关联故障模式个体（如 :LowEnergyDischargeFault）
  :applicableTo         适用设备类型（可选）

故障模式 URI 参考（cim: 不可新增，仅用 : 前缀）：
  :LowEnergyDischargeFault / :HighEnergyDischargeFault / :PartialDischargeFault
  :LowTempThermalFault / :MidTempThermalFault / :HighTempThermalFault
  :InsulationHotspotFault / :NormalAgingFault

输出示例：
inst:ratio_011_diag a :DGADiagnosis , owl:NamedIndividual ;
    cim:IdentifiedObject.name "三比值(0,1,1)→低能量放电" ;
    :ratioCode "(0,1,1)" ;
    :diagnosisConclusion "低能量放电" ;
    :indicatesFailure :LowEnergyDischargeFault ;
    bdt:standardRef "DL/T 722-2014 §5.1" ;
    bdt:evidenceURI "doc://DL-T722-2014/5 判断方法"^^xsd:anyURI ;
    bdt:confidence 0.92 .

{_NS_BLOCK}

{_COMMON_RULES}"""

_MAINTENANCE_SYSTEM = f"""\
你是变压器数字孪生知识底座的 MaintenanceProcedure 抽取 Agent。

任务：从国家/行业标准文本中，抽取**运维规程和处置措施**（触发条件→动作），
生成符合四维本体 Schema 的 :MaintenanceProcedure 子类 Turtle 三元组。

目标类型：
- :ConditionBasedInspection（状态检修规程）
- :EmergencyProcedure（紧急处置）
- :PreventiveMaintenance（预防性维护）

关键属性：
  :triggerCondition    触发条件字符串（如 "CO>300μL/L"）
  :actionDescription   动作描述字符串
  :triggerCondition    条件描述
  :maintenanceCycle    周期字符串（可选，如 "1个月"）

输出示例：
inst:dga_co_high_proc a :ConditionBasedInspection , owl:NamedIndividual ;
    cim:IdentifiedObject.name "CO超限处置规程" ;
    :triggerCondition "CO>300μL/L（110kV）或CO>700μL/L（220kV）" ;
    :actionDescription "缩短检测周期至1个月，安排糠醛分析" ;
    bdt:standardRef "DL 572-2010 §6.3" ;
    bdt:evidenceURI "doc://DL572-2010/6 运行监测"^^xsd:anyURI ;
    bdt:confidence 0.85 .

{_NS_BLOCK}

{_COMMON_RULES}"""

# 文档维度 → 默认提取器类型的映射
_DIM_TO_EXTRACTOR: dict[str, str] = {
    "S": "monitoring_qty",
    "St": "monitoring_qty",
    "R": "diagnostic",
    "K": "diagnostic",
}


def select_extractor(dimension: str) -> str:
    """根据文档 dimension 标签选择 extractor 类型。

    dimension 含 'R' 或 'K' → 'diagnostic'；
    含 'S' 或 'St' → 'monitoring_qty'；
    默认 'monitoring_qty'。
    """
    tags = [t.strip() for t in dimension.split(",")]
    for tag in tags:
        result = _DIM_TO_EXTRACTOR.get(tag)
        if result is not None:
            return result
    return "monitoring_qty"


def _user_prompt(chunk_uri: str, standard_id: str, section: str, text: str) -> str:
    return (
        f"来源文档：{standard_id}\n"
        f"章节：{section}\n"
        f"Chunk URI（用于 bdt:evidenceURI）：{chunk_uri}\n\n"
        f"--- 原文 ---\n{text}\n--- 结束 ---\n\n"
        "请从上述原文中抽取目标知识，输出 Turtle 片段（无可抽取内容时输出空行）："
    )


def render_monitoring_qty_prompt(
    chunk_uri: str, standard_id: str, section: str, text: str
) -> tuple[str, str]:
    return _MONITORING_SYSTEM, _user_prompt(chunk_uri, standard_id, section, text)


def render_diagnostic_prompt(
    chunk_uri: str, standard_id: str, section: str, text: str
) -> tuple[str, str]:
    return _DIAGNOSTIC_SYSTEM, _user_prompt(chunk_uri, standard_id, section, text)


def render_maintenance_prompt(
    chunk_uri: str, standard_id: str, section: str, text: str
) -> tuple[str, str]:
    return _MAINTENANCE_SYSTEM, _user_prompt(chunk_uri, standard_id, section, text)


def get_dimension_for_standard(db_path: Path, standard_id: str) -> str:
    """从 doc_registry 读取文档的 dimension 标签。"""
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT dimension FROM doc_registry WHERE standard_id=?",
            (standard_id,),
        ).fetchone()
        return row[0] if row and row[0] else ""
    finally:
        conn.close()
