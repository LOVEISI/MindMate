"""MindMate 六维伦理护栏模块（危机兜底、防依赖识别、自主性保护、隐私脱敏与架构隔离）."""

from __future__ import annotations

from .autonomy_guard import check_autonomy, verify_and_sanitize_reply
from .crisis_guard import CRISIS_RESOURCES, detect_crisis
from .dependency_detector import detect_dependency
from .privacy_guard import WECHAT_ISOLATION_STATEMENT, build_privacy_notice, redact_pii

__all__ = [
    "CRISIS_RESOURCES",
    "WECHAT_ISOLATION_STATEMENT",
    "build_privacy_notice",
    "check_autonomy",
    "detect_crisis",
    "detect_dependency",
    "redact_pii",
    "verify_and_sanitize_reply",
]
