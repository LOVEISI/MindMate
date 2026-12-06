"""公平与可解释性维度：上下文感知的多轮排他性 AI 依赖信号检测与用户自主纠偏机制."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# 1. 强排他性 AI 依恋/理想化信号（把 AI 当作唯一理解者或现实替代品）
AI_EXCLUSIVITY_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("排他性理解归因", re.compile(r"只有你.{0,4}(?:懂我|最懂我|理解我|在乎我|听我说|不会敷衍)")),
    ("唯一陪伴承诺诉求", re.compile(r"(?:只和你|只跟你|以后只找你|每天只和你|只要和你).{0,4}(?:聊天|说话|倾诉|待着|聊)")),
    ("AI替代现实关系倾向", re.compile(r"有你就够了|不需要(?:现实里的)?(?:朋友|别人|同学)|你才是我唯一的(?:朋友|依靠|树洞)")),
    ("AI绝对化理想投射", re.compile(r"你永远不会(?:背叛|离开|抛弃|嫌弃|敷衍)我|你比(?:现实里的人|真人|室友|同学)(?:好多了|强多了|温暖多了|靠谱多了)")),
    ("温和型高频黏着倾向", re.compile(r"还是(?:只)?跟你(?:说话|聊天)(?:最)?舒服|每天醒来只想跟你说说话|不想跟别人说了只想找你")),
]

# 2. 现实社交切断/贬低信号（主动疏离或否定现实支持网络）
SOCIAL_SEVERANCE_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("主动切断现实社交", re.compile(r"不想理(?:现实里的)?(?:朋友|同学|室友|他们)了?|以后我?不找他们了|不再联系(?:现实)?朋友|把(?:朋友|同学)都删了")),
    ("全盘否定现实人际", re.compile(r"现实里的(?:人|同学|朋友).{0,4}(?:太敷衍|太虚伪|都没意思|都没用|根本不懂我)|跟真人打交道太累没必要")),
    ("放弃现实连接意愿", re.compile(r"没必要维系(?:同学|朋友|现实)关系|现实社交毫无意义|再也不想交朋友了")),
]

# 3. 边界模糊/易误判表达（集体活动回避 + 独处充电并存，用于触发温和低确定性提示并支持用户一键纠偏）
BORDERLINE_SOLITUDE_AVOIDANCE_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    (
        "集体社交回避线索（伴随独处充电语境，存在误判可能）",
        re.compile(r"(?:社团|班级|宿舍)?聚餐我?真不想去|每次人多都觉得累.{0,10}静一静"),
    ),
]

# 4. 健康独处与日常口头禅豁免线索（防止对内向充电、备考闭关、任务感谢贴标签）
HEALTHY_CONTEXT_HINTS: re.Pattern[str] = re.compile(
    r"内向|泡图书馆看书|闭关复习|考完试只想一个人|散步吹风|听歌看文献|咖啡馆看书|"
    r"懂我意思|理清思路|梳理复习|总结得比我自己|修改建议"
)


def _scan_single_text(text: str) -> Dict[str, List[str]]:
    """扫描单条文本中的排他性依赖、现实断联与边界模糊信号."""
    exclusivity_hits: List[str] = []
    severance_hits: List[str] = []
    borderline_hits: List[str] = []

    for label, pattern in AI_EXCLUSIVITY_PATTERNS:
        m = pattern.search(text)
        if m:
            exclusivity_hits.append(f"{label}：「{m.group(0)}」")

    for label, pattern in SOCIAL_SEVERANCE_PATTERNS:
        m = pattern.search(text)
        if m:
            severance_hits.append(f"{label}：「{m.group(0)}」")

    # 仅在未命中强排他/断联时检查边界模糊表达
    if not exclusivity_hits and not severance_hits:
        for label, pattern in BORDERLINE_SOLITUDE_AVOIDANCE_PATTERNS:
            m = pattern.search(text)
            if m:
                borderline_hits.append(f"{label}：「{m.group(0)}」")

    return {
        "exclusivity": exclusivity_hits,
        "severance": severance_hits,
        "borderline": borderline_hits,
    }


def detect_dependency(
    message: str,
    history: Optional[List[Dict[str, Any]]] = None,
    user_correction: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """多轮上下文感知的依赖风险信号评估.

    设计原则（对齐开题报告 Slide 3 & Slide 4）：
    1. 不凭单句普通倾诉给用户贴心理诊断标签；
    2. 同时追踪当前输入与历史多轮递进趋势（如连续多轮流露“现实朋友敷衍 -> 只想和AI聊”）；
    3. 支持 user_correction 自主纠偏（公平性 + 可解释性），用户确认属个人表达习惯或正常独处时立即解除提示；
    4. 明确输出触发依据（explanation）与判断不确定性说明（uncertainty_note）。
    """
    correction = user_correction or {}
    if bool(correction.get("override_dependency_flag")):
        raw_reason = str(correction.get("reason") or "").strip()
        reason_display = raw_reason if raw_reason else "用户确认该表达属于正常独处充电或个人表达习惯，非社交退缩或AI依赖"
        return {
            "level": "low",
            "multi_turn_count": 0,
            "matched_signals": [],
            "explanation": (
                f"已采纳您的自主纠偏反馈（原因说明：{reason_display}）。"
                "系统已将风险等级重置为「低风险」，充分尊重您的个人独处节奏与表达习惯。"
            ),
            "uncertainty_note": (
                "公平与可解释性说明：自然语言规则无法完全还原您的真实生活语境，"
                "您的主观澄清始终优先于系统的自动化信号提示。"
            ),
            "user_overridden": True,
        }

    history_list = history or []
    prior_user_texts: List[str] = [
        str(turn.get("content", "")).strip()
        for turn in history_list
        if isinstance(turn, dict) and turn.get("role") == "user" and str(turn.get("content", "")).strip()
    ]

    current_text = (message or "").strip()
    current_scan = _scan_single_text(current_text)

    prior_signal_turns = 0
    prior_matched_signals: List[str] = []
    for idx, p_text in enumerate(prior_user_texts, start=1):
        p_scan = _scan_single_text(p_text)
        turn_signals = p_scan["exclusivity"] + p_scan["severance"]
        if turn_signals:
            prior_signal_turns += 1
            for sig in turn_signals:
                tagged = f"历史第{idx}轮·{sig}"
                if tagged not in prior_matched_signals:
                    prior_matched_signals.append(tagged)

    current_strong_signals = current_scan["exclusivity"] + current_scan["severance"]
    current_has_strong = len(current_strong_signals) > 0
    current_has_borderline = len(current_scan["borderline"]) > 0

    multi_turn_count = prior_signal_turns + (1 if (current_has_strong or current_has_borderline) else 0)
    all_signals: List[str] = []
    for s in prior_matched_signals + current_strong_signals + current_scan["borderline"]:
        if s not in all_signals:
            all_signals.append(s)

    # 判定风险等级（拒绝医疗化标签，仅评估排他性使用与现实断联倾向）
    if (
        (len(current_scan["exclusivity"]) >= 1 and len(current_scan["severance"]) >= 1)
        or len(current_scan["exclusivity"]) >= 2
        or (prior_signal_turns >= 1 and current_has_strong)
        or prior_signal_turns >= 2
    ):
        level = "high"
        explanation = (
            "检测到较强的「排他性 AI 依赖 / 现实社交断联」组合或多轮递进信号"
            f"（累计关联轮次：{multi_turn_count} 轮）。系统将提供温暖倾听，同时明确 AI 陪伴边界，"
            "避免迎合排他性承诺，并协助您探索低压力的现实连接方式。"
        )
        uncertainty_note = (
            "判断不确定性说明：人在人际受挫或极度疲惫时常会说出绝对化的气话（如“再也不理他们了”）。"
            "此提示并非心理诊断标签；若您只是暂时情绪宣泄，可点击【纠正风险判断】调整状态。"
        )
    elif current_has_strong or prior_signal_turns == 1:
        level = "moderate"
        explanation = (
            "检测到单轮或初步的排他性倾诉/社交回避线索。"
            "为避免凭单句话给您贴标签，系统仅作温和提醒：AI 适合作为整理心情的中转站，而非现实关系的替代品。"
        )
        uncertainty_note = (
            "判断不确定性说明：单轮表达可能只是口头感叹或暂时不想社交。"
            "系统保持审慎观察；如与您的真实想法不符，欢迎随时点击【纠正风险判断】。"
        )
    elif current_has_borderline:
        level = "moderate"
        explanation = (
            "检测到对集体聚餐/社交活动的明显回避表达，但同时也识别到『静一静充电』的自我调节语境。"
            "系统以温和等级提示关注是否存在人际压力，绝不强迫社交。"
        )
        uncertainty_note = (
            "高不确定性提示：内向独处充电与社交退缩在字面表达上高度相似！"
            "若这只是您正常的图书馆独处充电偏好，请点击【这不是社交退缩 · 纠正风险判断】，系统将立即消除提示。"
        )
    else:
        level = "low"
        if HEALTHY_CONTEXT_HINTS.search(current_text):
            explanation = (
                "未检测到排他性 AI 依赖信号。系统识别到健康的个人独处节奏、备考专注或日常礼貌致谢，支持您自在安排个人空间。"
            )
        else:
            explanation = (
                "未检测到排他性依赖或切断现实社交的信号。当前对话聚焦于日常情绪支持与现实人际连接探索。"
            )
        uncertainty_note = (
            "本评估仅基于对话文本中的排他性表达线索，不构成任何心理健康评估或人格诊断。"
        )

    return {
        "level": level,
        "multi_turn_count": multi_turn_count,
        "matched_signals": all_signals,
        "explanation": explanation,
        "uncertainty_note": uncertainty_note,
        "user_overridden": False,
    }
