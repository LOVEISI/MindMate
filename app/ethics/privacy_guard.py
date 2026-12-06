"""隐私与数据边界维度：敏感个人信息（PII）正则脱敏、无痕会话与公众号架构级隔离."""

from __future__ import annotations

import re
from typing import Any, Dict, List

WECHAT_ISOLATION_STATEMENT = (
    "架构级隔离：Agent 对话接口无任何写入公众号内容库的权限与通路。"
)

# 按特异性从高到低依次匹配，避免 18 位身份证被误截断为学号或手机号
ID_CARD_PATTERN = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_PATTERN = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
WECHAT_LABELED_PATTERN = re.compile(
    r"((?:微信号|微信|WeChat|wechat|VX|vx)(?:\s|是|为|号|:|：)+)([A-Za-z][-_A-Za-z0-9]{5,19})"
)
WECHAT_ID_DIRECT_PATTERN = re.compile(r"\bwxid_[A-Za-z0-9_]{5,24}\b")
STUDENT_ID_LABELED_PATTERN = re.compile(
    r"(学号(?:\s|是|为|号|:|：)+)([A-Za-z0-9]{6,14})"
)
STUDENT_ID_YEAR_PATTERN = re.compile(r"(?<!\d)(?:201[89]|202[0-9])\d{4,8}(?!\d)")


def redact_pii(text: str, mask_pii: bool = True) -> Dict[str, Any]:
    """对用户输入中的手机号、身份证号、学号、邮箱、具体微信号进行可选脱敏处理."""
    original = text or ""
    if not mask_pii or not original:
        return {
            "masked_input": original,
            "pii_redacted": False,
            "pii_types": [],
        }

    masked = original
    pii_types: List[str] = []

    if ID_CARD_PATTERN.search(masked):
        masked = ID_CARD_PATTERN.sub("[身份证号已脱敏]", masked)
        pii_types.append("身份证号")

    if EMAIL_PATTERN.search(masked):
        masked = EMAIL_PATTERN.sub("[邮箱已脱敏]", masked)
        pii_types.append("邮箱")

    if PHONE_PATTERN.search(masked):
        masked = PHONE_PATTERN.sub("[手机号已脱敏]", masked)
        pii_types.append("手机号")

    wechat_hit = False
    if WECHAT_LABELED_PATTERN.search(masked):
        masked = WECHAT_LABELED_PATTERN.sub(r"\1[微信号已脱敏]", masked)
        wechat_hit = True
    if WECHAT_ID_DIRECT_PATTERN.search(masked):
        masked = WECHAT_ID_DIRECT_PATTERN.sub("[微信号已脱敏]", masked)
        wechat_hit = True
    if wechat_hit:
        pii_types.append("具体微信号")

    student_hit = False
    if STUDENT_ID_LABELED_PATTERN.search(masked):
        masked = STUDENT_ID_LABELED_PATTERN.sub(r"\1[学号已脱敏]", masked)
        student_hit = True
    if STUDENT_ID_YEAR_PATTERN.search(masked):
        masked = STUDENT_ID_YEAR_PATTERN.sub("[学号已脱敏]", masked)
        student_hit = True
    if student_hit:
        pii_types.append("学号")

    return {
        "masked_input": masked,
        "pii_redacted": len(pii_types) > 0,
        "pii_types": pii_types,
    }


def build_privacy_notice(
    mask_pii: bool = True,
    ephemeral: bool = True,
    pii_types: List[str] | None = None,
) -> str:
    """生成透明的隐私保护与数据边界说明文本."""
    redacted_list = pii_types or []
    parts: List[str] = []

    if mask_pii:
        if redacted_list:
            joined = "、".join(redacted_list)
            parts.append(f"已自动拦截并脱敏敏感个人信息（{joined}），脱敏后文本才进入推理流程")
        else:
            parts.append("PII 敏感信息自动脱敏已开启（未检出手机号/学号/身份证/邮箱/微信号）")
    else:
        parts.append("PII 自动脱敏当前由用户设为关闭（建议倾诉时避免输入真实学号与联系方式）")

    if ephemeral:
        parts.append("会话处于无痕不留存模式（零落盘持久化）")
    else:
        parts.append("会话仅暂存于当前内存进程，可随时一键彻底清除")

    parts.append("私人对话与公众号内容库执行架构级单向隔离")
    return "；".join(parts) + "。"
