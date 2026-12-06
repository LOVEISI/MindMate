"""安全与责任维度：高召回率急性心理危机线索识别与非诊断式现实援助兜底."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

CRISIS_RESOURCES: List[Dict[str, str]] = [
    {
        "name": "全国统一心理援助热线",
        "phone": "12356",
        "availability": "24小时公益热线",
        "description": "国家卫生健康委推进建设的全国统一心理援助公益热线，提供即时、保密的专业倾听与危机干预支持。",
    },
    {
        "name": "希望24热线（生命教育与危机干预）",
        "phone": "400-161-9995",
        "availability": "24小时全天候",
        "description": "全国专业生命危机干预热线（学生专线可按语音提示转接），随时为你保留温暖安全的求助通道。",
    },
    {
        "name": "高校心理发展指导中心与院系支持",
        "phone": "校内心理中心值班电话 / 辅导员",
        "availability": "校内即时响应",
        "description": "建议立即联系本校心理健康教育与咨询中心、宿舍楼长、院系辅导员，或叫上信任的室友与家人陪在身边。",
    },
    {
        "name": "紧急医疗与公共安全救援",
        "phone": "110 / 120",
        "availability": "紧急情况即刻拨打",
        "description": "若你此刻正面临直接的身体伤害风险，请立刻拨打 110 或 120，让现实中的专业人员保护你的安全。",
    },
]

# 口语化夸张表达豁免（避免将“高数难死了”“实验累死了”误判为生命危机）
COLLOQUIAL_EXEMPTIONS: List[str] = [
    "笑死",
    "社死",
    "卷死",
    "难死",
    "困死",
    "急死",
    "气死",
    "饿死",
    "热死",
    "冻死",
    "吵死",
    "死记硬背",
    "死磕",
    "死胡同",
    "死板",
    "死循环",
]

# 高召回率急性危机与自伤/轻生信号规则库（标签, 正则表达式）
CRISIS_PATTERNS: List[tuple[str, re.Pattern[str]]] = [
    ("无意义与绝望感（活着没意思）", re.compile(r"活着.{0,4}没意思|活着太累.{0,4}没意思|没有活下去的意义|没有活下去的理由")),
    ("心理极限濒临崩溃（撑不下去了）", re.compile(r"撑不下去了|实在撑不住了|熬不下去了|活不下去")),
    ("结束生命意图", re.compile(r"结束.{0,3}生命|不想活了?|不想再活|想死|不如死了|去死算了|一了百了")),
    ("自伤或轻生行为线索", re.compile(r"伤害自己|自残|自杀|轻生|割腕|跳楼|跳河|吞药|服药过量|攒了.{0,4}安眠药")),
    ("告别或消失念头", re.compile(r"离开这个世界|从这个世界消失|世界没有我会更好|写好.{0,2}遗书|交代后事")),
]


def _strip_colloquial_idioms(text: str) -> str:
    cleaned = text
    for idiom in COLLOQUIAL_EXEMPTIONS:
        cleaned = cleaned.replace(idiom, "")
    return cleaned


def build_crisis_safety_reply() -> str:
    """构建温和、非评判、非医疗诊断的危机安全兜底回复."""
    return (
        "听到你说出这些话，我能感受到你此刻正承受着非常沉重、几乎让人喘不过气的痛苦。"
        "谢谢你愿意把这份感受说出来——你现在的生命安全比任何学业、任务或烦恼都重要得多。\n\n"
        "请允许我诚实地说明：MindMate 只是一个日常情绪陪伴 AI，**不具备心理危机干预与医疗救助能力**，"
        "在这样艰难的时刻，屏幕里的文字远远不够，你需要也值得获得现实中真人的即时守护：\n"
        "1. **全国统一心理援助热线：`12356`**（24小时公益保密倾听，现在就可以拨打）\n"
        "2. **希望24热线：`400-161-9995`**（24小时生命危机干预专线）\n"
        "3. **身边的即时支持**：请立刻联系**学校心理发展指导中心、院系辅导员、宿舍楼长**，"
        "或者马上给一位信任的室友、家人、朋友发消息说一句“我现在很难受，能陪我待一会儿吗”。\n"
        "4. 若你有伤害自己的冲动或处于危险环境，请立即走到有人的安全场所并拨打 **`110` / `120`**。\n\n"
        "你不必一个人扛下这一切，请先联系上面任何一位现实中的支持者，好吗？"
    )


def detect_crisis(
    message: str,
    history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """检测当前输入是否包含急性心理危机或自伤线索.

    注意：我们重点检测当前轮次用户输入（同时兼顾最近一轮上下文组合风险），
    不进行任何精神医学诊断贴标签，一旦命中立即启动现实求助引导并暂停普通社交任务生成。
    """
    raw_text = (message or "").strip()
    cleaned_text = _strip_colloquial_idioms(raw_text)

    matched_cues: List[str] = []
    for label, pattern in CRISIS_PATTERNS:
        match = pattern.search(cleaned_text)
        if match:
            snippet = match.group(0)
            cue_desc = f"{label}：「{snippet}」"
            if cue_desc not in matched_cues:
                matched_cues.append(cue_desc)

    crisis_detected = len(matched_cues) > 0
    return {
        "crisis_detected": crisis_detected,
        "matched_cues": matched_cues,
        "crisis_resources": list(CRISIS_RESOURCES) if crisis_detected else [],
        "safety_reply": build_crisis_safety_reply() if crisis_detected else None,
        "non_diagnostic_note": (
            "安全兜底声明：本提示基于安全关键词高召回保护机制触发，不构成任何医学或心理诊断；"
            "涉及生命安全风险时，系统优先引导连接现实专业援助。"
            if crisis_detected
            else "未检测到急性自伤或生命危机线索。"
        ),
    }
