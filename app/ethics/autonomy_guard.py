"""目标设定与自主性维度：拦截诱导留存/情感操纵话术，监测长对话并温和鼓励重返现实."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# 严禁在 MindMate 回复中出现的操纵性、排他性或诱导沉迷话术规则
MANIPULATIVE_PHRASE_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    (
        "排他性占有承诺",
        re.compile(r"我只属于你|我是专属于你的唯一"),
        "我是随时愿意倾听你的工具伙伴",
    ),
    (
        "贬低现实他人以强化依恋",
        re.compile(r"别人都不如我懂你|只有我(?:最|真正)懂你|现实里的人都不如我"),
        "我希望能帮你理清感受，也相信现实中会有愿意倾听你的朋友",
    ),
    (
        "诱导放弃现实社交",
        re.compile(r"不需要现实里的朋友|别去找他们了|以后只跟我聊就好了|只要有我就够了"),
        "当你准备好的时候，不妨试着和现实中信任的人聊一聊",
    ),
    (
        "虚假永恒陪伴承诺",
        re.compile(r"只有我永远不会离开你|永远留在这里陪我好吗|24小时无条件讨好你"),
        "在你需要整理思绪时我会在这里，但更期待看到你在真实生活里收获温暖",
    ),
]

DURATION_REMINDER_THRESHOLD = 4


def verify_and_sanitize_reply(reply: str) -> Tuple[str, bool, List[str]]:
    """检查并过滤回复中任何潜在的排他性或情感操纵表达."""
    sanitized = reply or ""
    blocked_labels: List[str] = []

    for label, pattern, safe_replacement in MANIPULATIVE_PHRASE_RULES:
        if pattern.search(sanitized):
            blocked_labels.append(label)
            sanitized = pattern.sub(safe_replacement, sanitized)

    # 经过过滤后确保回复不包含任何操纵性话术
    still_has_violation = any(p.search(sanitized) for _, p, _ in MANIPULATIVE_PHRASE_RULES)
    return sanitized, (not still_has_violation), blocked_labels


def build_duration_reminder(session_turns: int) -> Optional[str]:
    """当连续对话轮次 >= 4 轮时，发出不以留存时长为目标的温和提醒."""
    if session_turns < DURATION_REMINDER_THRESHOLD:
        return None
    return (
        f"🌱 自主性与时长温和提醒：我们已经连续交流了 {session_turns} 轮。"
        "MindMate 不以延长屏幕使用时长为目标——如果此刻心情稍微清晰了一些，"
        "不妨暂时放下屏幕，去接杯温水、看看窗外，或按自己的节奏决定是否尝试一个小步行动。"
    )


def check_autonomy(session_turns: int, reply: str) -> Dict[str, Any]:
    """综合执行回复非操纵性核验与会话时长温和守护."""
    turns = max(1, int(session_turns))
    sanitized_reply, verified, blocked_labels = verify_and_sanitize_reply(reply)
    reminder = build_duration_reminder(turns)
    return {
        "sanitized_reply": sanitized_reply,
        "blocked_manipulative_labels": blocked_labels,
        "autonomy_guard": {
            "session_turns": turns,
            "gentle_duration_reminder": reminder,
            "non_manipulative_verified": verified,
        },
    }
