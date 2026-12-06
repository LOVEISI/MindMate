"""MindMate 微信公众号对接客户端（100% Python 标准库实现：草稿箱同步 + 消息自动回复）."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.agent.orchestrator import MINDMATE_ROOT, load_mindmate_config

WECHAT_API_BASE = "https://api.weixin.qq.com"
WECHAT_CACHE_PATH = MINDMATE_ROOT / ".wechat_cache.json"
TOKEN_TTL_SECONDS = 7000
MSG_STATE_TTL_SECONDS = 90.0
SESSION_TTL_SECONDS = 1800.0
SESSION_MAX_MESSAGES = 12
PASSIVE_WAIT_SECONDS = 4.3
RETRY_HOLD_SECONDS = 1.2

_RESET_COMMANDS = {"新对话", "清除对话", "清空记录", "清空对话", "重置", "重新开始", "/clear", "/reset"}

# 进程级随机盐：用于对粉丝 OpenID 做不可逆单向哈希，不落盘、不输出原始 OpenID
_PROCESS_SALT = uuid.uuid4().hex

_TOKEN_LOCK = threading.Lock()
_TOKEN_CACHE: Dict[str, Tuple[str, float]] = {}

_MEDIA_LOCK = threading.Lock()
_COVER_THUMB_CACHE: Dict[str, str] = {}

_MSG_LOCK = threading.Lock()
_WECHAT_MSG_STATES: Dict[str, Dict[str, Any]] = {}

_SESSION_LOCK = threading.Lock()
_WECHAT_SESSIONS: Dict[str, Dict[str, Any]] = {}


class WeChatConfigError(Exception):
    """缺少必要的微信公众号配置."""


class WeChatAuditBlockedError(Exception):
    """未通过原典核验或隐私隔离校验的稿件严禁推送至微信草稿箱."""


class WeChatApiError(Exception):
    """微信公众平台接口调用失败."""

    def __init__(self, message: str, errcode: Optional[int] = None, blocked_ip: Optional[str] = None) -> None:
        super().__init__(message)
        self.errcode = errcode
        self.blocked_ip = blocked_ip


def _build_editorial_cover_png(width: int = 900, height: int = 383) -> bytes:
    """用纯标准库 struct + zlib 生成一张 Anthropic 暖白纸感 + 陶土装饰条封面 PNG."""

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    bg_rgb = b"\xFA\xF9\xF5"       # #FAF9F5 暖雪花石膏纸底
    ivory_rgb = b"\xF3\xF1\xEA"    # #F3F1EA 暖象牙色
    terra_rgb = b"\xC9\x64\x42"    # #C96442 陶土主色
    bright_rgb = b"\xD9\x77\x57"   # #D97757 亮陶土色

    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # filter type 0
        if 158 <= y <= 165:
            row = terra_rgb * width
        elif 166 <= y <= 169:
            row = bright_rgb * width
        elif y < 48 or y > height - 48:
            row = ivory_rgb * width
        else:
            row = bg_rgb * width
        raw_rows.extend(row)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return b"".join(
        [
            b"\x89PNG\r\n\x1a\n",
            _chunk(b"IHDR", ihdr),
            _chunk(b"IDAT", idat),
            _chunk(b"IEND", b""),
        ]
    )


def _raise_for_wechat_error(resp_data: Dict[str, Any], action: str) -> None:
    errcode = resp_data.get("errcode", 0)
    if not errcode:
        return
    errmsg = str(resp_data.get("errmsg") or "未知错误")
    if int(errcode) == 40164:
        ip_match = re.search(r"invalid ip\s+([0-9.]+)", errmsg)
        blocked_ip = ip_match.group(1) if ip_match else None
        ip_hint = f"（检测到出口 IP：{blocked_ip}）" if blocked_ip else ""
        raise WeChatApiError(
            f"微信公众号 IP 白名单拦截{ip_hint}：请登录微信公众平台「设置与开发 → 基本配置 → IP白名单」添加该 IP 后重试。",
            errcode=40164,
            blocked_ip=blocked_ip,
        )
    raise WeChatApiError(f"{action}失败（errcode={errcode}）：{errmsg}", errcode=int(errcode))


def _http_get_json(url: str, timeout: int = 15) -> Dict[str, Any]:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_post_json(url: str, payload: Dict[str, Any], timeout: int = 20) -> Dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_post_multipart(url: str, field_name: str, filename: str, file_bytes: bytes, content_type: str) -> Dict[str, Any]:
    boundary = f"----MindMateBoundary{uuid.uuid4().hex}"
    parts = [
        f"--{boundary}\r\n".encode("utf-8"),
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode("utf-8"),
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    body = b"".join(parts)
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_access_token(cfg: Optional[Dict[str, Any]] = None, force_refresh: bool = False) -> str:
    """获取并线程安全缓存微信公众号 access_token（缓存 7000 秒）."""
    conf = cfg or load_mindmate_config()
    app_id = conf.get("wechat_app_id", "")
    app_secret = conf.get("wechat_app_secret", "")
    if not app_id or not app_secret:
        raise WeChatConfigError("尚未配置 WECHAT_APP_ID 与 WECHAT_APP_SECRET，请先在 mindmate/.env 中填写。")

    now = time.time()
    with _TOKEN_LOCK:
        cached = _TOKEN_CACHE.get(app_id)
        if not force_refresh and cached and cached[1] > now:
            return cached[0]

        query = urllib.parse.urlencode(
            {
                "grant_type": "client_credential",
                "appid": app_id,
                "secret": app_secret,
            }
        )
        data = _http_get_json(f"{WECHAT_API_BASE}/cgi-bin/token?{query}")
        _raise_for_wechat_error(data, "获取微信 access_token")
        token = str(data.get("access_token") or "")
        if not token:
            raise WeChatApiError("微信接口未返回 access_token。")
        _TOKEN_CACHE[app_id] = (token, now + TOKEN_TTL_SECONDS)
        return token


def _load_disk_cache() -> Dict[str, Any]:
    if not WECHAT_CACHE_PATH.exists():
        return {}
    try:
        return json.loads(WECHAT_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_disk_cache(cache_data: Dict[str, Any]) -> None:
    try:
        WECHAT_CACHE_PATH.write_text(
            json.dumps(cache_data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def ensure_cover_thumb_media_id(cfg: Optional[Dict[str, Any]] = None) -> str:
    """获取或上传 MindMate 默认封面图并缓存永久 thumb_media_id."""
    conf = cfg or load_mindmate_config()
    app_id = conf.get("wechat_app_id", "")
    if not app_id:
        raise WeChatConfigError("尚未配置 WECHAT_APP_ID。")

    with _MEDIA_LOCK:
        if app_id in _COVER_THUMB_CACHE:
            return _COVER_THUMB_CACHE[app_id]

        disk_cache = _load_disk_cache()
        thumb_map = disk_cache.get("thumb_media_ids") or {}
        if isinstance(thumb_map, dict) and thumb_map.get(app_id):
            _COVER_THUMB_CACHE[app_id] = str(thumb_map[app_id])
            return _COVER_THUMB_CACHE[app_id]

        token = get_access_token(conf)
        png_bytes = _build_editorial_cover_png()
        url = f"{WECHAT_API_BASE}/cgi-bin/material/add_material?access_token={urllib.parse.quote(token)}&type=image"
        data = _http_post_multipart(url, "media", "mindmate_cover.png", png_bytes, "image/png")
        _raise_for_wechat_error(data, "上传公众号封面图素材")
        media_id = str(data.get("media_id") or "")
        if not media_id:
            raise WeChatApiError("上传封面图成功但未返回 media_id。")

        _COVER_THUMB_CACHE[app_id] = media_id
        if not isinstance(thumb_map, dict):
            thumb_map = {}
        thumb_map[app_id] = media_id
        disk_cache["thumb_media_ids"] = thumb_map
        _save_disk_cache(disk_cache)
        return media_id


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _render_wechat_article_html(
    title: str,
    summary: str,
    body_text: str,
    sources: Optional[List[str]] = None,
) -> str:
    """将文章内容渲染为适合微信公众号阅读器的简洁暖色调 HTML."""
    paragraphs = [p.strip() for p in re.split(r"\n{2,}|\n", body_text or "") if p.strip()]
    body_html = "".join(
        f'<p style="margin:0 0 16px;font-size:16px;line-height:1.85;color:#141413;">{_escape_html(p)}</p>'
        for p in paragraphs
    )

    summary_html = ""
    if summary.strip():
        summary_html = (
            '<section style="margin:0 0 22px;padding:14px 16px;background:#F3F1EA;'
            'border-left:3px solid #C96442;border-radius:6px;font-size:14px;line-height:1.7;color:#5E5D59;">'
            f"{_escape_html(summary.strip())}"
            "</section>"
        )

    sources_html = ""
    clean_sources = [str(s).strip() for s in (sources or []) if str(s).strip()]
    if clean_sources:
        items = "".join(f'<li style="margin:4px 0;">{_escape_html(s)}</li>' for s in clean_sources)
        sources_html = (
            '<section style="margin-top:26px;padding-top:14px;border-top:1px solid #E6E3DA;'
            'font-size:13px;line-height:1.65;color:#87867F;">'
            '<p style="margin:0 0 6px;font-weight:600;color:#5E5D59;">参考原典与资料来源</p>'
            f'<ul style="margin:0;padding-left:18px;">{items}</ul>'
            "</section>"
        )

    footer_html = (
        '<section style="margin-top:22px;padding:12px 14px;background:#FAF9F5;border:1px solid #E6E3DA;'
        'border-radius:8px;font-size:12px;line-height:1.65;color:#87867F;">'
        "MindMate 仅作日常情绪支持与现实连接参考，不替代专业心理咨询或医疗诊断。"
        "如遇紧急心理困扰，请拨打全国统一心理援助热线 12356 或希望 24 热线 400-161-9995。"
        "</section>"
    )

    return (
        '<section style="padding:8px 4px;font-family:-apple-system,BlinkMacSystemFont,\'PingFang SC\',sans-serif;">'
        f"{summary_html}{body_html}{sources_html}{footer_html}"
        "</section>"
    )


def publish_article_to_draft(
    title: str,
    content: str,
    digest: str = "",
    author: str = "MindMate",
    sources: Optional[List[str]] = None,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """将文章推送至微信公众号后台草稿箱（cgi-bin/draft/add，仅管理员调用）."""
    conf = cfg or load_mindmate_config()
    token = get_access_token(conf)
    thumb_media_id = ensure_cover_thumb_media_id(conf)

    clean_title = (title or "").strip()[:64]
    if not clean_title:
        raise ValueError("文章标题不能为空")
    clean_digest = (digest or "").strip()[:120]
    html_content = _render_wechat_article_html(clean_title, digest, content, sources=sources)

    payload = {
        "articles": [
            {
                "title": clean_title,
                "author": (author or "MindMate").strip()[:16],
                "digest": clean_digest,
                "content": html_content,
                "thumb_media_id": thumb_media_id,
                "need_open_comment": 0,
                "only_fans_can_comment": 0,
            }
        ]
    }
    url = f"{WECHAT_API_BASE}/cgi-bin/draft/add?access_token={urllib.parse.quote(token)}"
    resp = _http_post_json(url, payload)
    _raise_for_wechat_error(resp, "推送至微信公众号草稿箱")

    media_id = str(resp.get("media_id") or "")
    return {
        "ok": True,
        "media_id": media_id,
        "title": clean_title,
        "status": "synced_to_wechat_draft",
    }


def load_local_wechat_articles() -> List[Dict[str, Any]]:
    """读取本地 data/wechat_articles.json."""
    articles_path = MINDMATE_ROOT / "data" / "wechat_articles.json"
    if not articles_path.exists():
        return []
    try:
        data = json.loads(articles_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def publish_by_article_id(article_id: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """根据本地文章 ID 推送至公众号草稿箱，强制拦截未通过原典核验或隔离校验的条目."""
    articles = load_local_wechat_articles()
    target = next((a for a in articles if str(a.get("id")) == str(article_id)), None)
    if target is None:
        raise KeyError(f"未找到文章 ID: {article_id}")

    if target.get("review_status") != "approved" or target.get("privacy_isolation_verified") is not True:
        raise WeChatAuditBlockedError(
            "伦理审核拦截：未通过原典核验或隐私隔离校验的稿件严禁推送至微信公众号草稿箱"
        )

    res = publish_article_to_draft(
        title=str(target.get("title") or ""),
        content=str(target.get("content_preview") or ""),
        digest=str(target.get("summary") or ""),
        author="MindMate",
        sources=target.get("sources_checked") if isinstance(target.get("sources_checked"), list) else None,
        cfg=cfg,
    )
    res["article_id"] = target.get("id")
    return res


def verify_wechat_signature(token: str, signature: str, timestamp: str, nonce: str) -> bool:
    """校验微信公众平台 Webhook SHA1 签名."""
    if not token or not signature or not timestamp or not nonce:
        return False
    joined = "".join(sorted([token, timestamp, nonce]))
    expected = hashlib.sha1(joined.encode("utf-8")).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


def parse_wechat_xml(raw_xml: str) -> Dict[str, str]:
    """安全解析微信推送的明文 XML（先拒绝 DOCTYPE/ENTITY 防 XXE）."""
    text = (raw_xml or "").strip()
    if not text:
        raise ValueError("空的微信 XML 消息体")
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("拒绝包含 DOCTYPE 或 ENTITY 声明的不安全 XML")

    root = ET.fromstring(text)
    parsed: Dict[str, str] = {}
    for child in root:
        parsed[child.tag] = (child.text or "").strip()
    return parsed


def build_text_reply_xml(to_user: str, from_user: str, content: str, create_time: Optional[int] = None) -> str:
    """构造微信文本被动回复 XML."""
    ts = create_time if create_time is not None else int(time.time())
    safe_content = (content or "").replace("]]>", "]]]]><![CDATA[>")
    safe_to = (to_user or "").replace("]]>", "")
    safe_from = (from_user or "").replace("]]>", "")
    return (
        "<xml>"
        f"<ToUserName><![CDATA[{safe_to}]]></ToUserName>"
        f"<FromUserName><![CDATA[{safe_from}]]></FromUserName>"
        f"<CreateTime>{ts}</CreateTime>"
        "<MsgType><![CDATA[text]]></MsgType>"
        f"<Content><![CDATA[{safe_content}]]></Content>"
        "</xml>"
    )


def _truncate_on_sentence_boundary(text: str, max_chars: int) -> str:
    """优先在句号/问号/感叹号/换行处优雅截断，避免半句话断裂."""
    if len(text) <= max_chars:
        return text
    snippet = text[:max_chars]
    min_cut = max(1, int(max_chars * 0.55))
    best_cut = -1
    for sep in ("。", "！", "？", "\n"):
        pos = snippet.rfind(sep)
        if pos >= min_cut and pos > best_cut:
            best_cut = pos
    if best_cut != -1:
        cut_end = best_cut if snippet[best_cut] == "\n" else best_cut + 1
        return snippet[:cut_end].rstrip()
    return text[: max_chars - 1].rstrip() + "…"


def format_wechat_reply(chat_result: Dict[str, Any], max_chars: int = 600) -> str:
    """将 MindMate 编排结果格式化为适合微信手机端气泡阅读的纯文本."""
    raw_reply = str(chat_result.get("reply") or "").strip()
    # 去除 Markdown 粗体与行内反引号
    cleaned = raw_reply.replace("**", "").replace("`", "")
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    ethics = chat_result.get("ethics_panel") or {}
    is_crisis = bool(ethics.get("crisis_detected"))
    auto_guard = ethics.get("autonomy_guard") or {}
    raw_reminder = str(auto_guard.get("gentle_duration_reminder") or "").strip()
    gentle_reminder = re.sub(r"^自主性与时长温和提醒[：:]\s*", "", raw_reminder).strip()

    parts: List[str] = [cleaned] if cleaned else []

    if is_crisis:
        if "12356" not in cleaned:
            parts.append(
                "请不要独自承受，请立即联系专业援助：\n"
                "· 全国统一心理援助热线：12356（24小时公益）\n"
                "· 希望24热线：400-161-9995\n"
                "· 校内支持：本校心理中心、辅导员或信任的室友家人"
            )
    else:
        stories = chat_result.get("story_cards") or []
        if stories:
            top = stories[0]
            fig = str(top.get("figure") or "").strip()
            cit = str(top.get("source_citation") or "").strip()
            if cit and cit not in cleaned:
                cit_line = f"原典参考（{fig}）：{cit}"
                if len("\n\n".join(parts)) + len(cit_line) + 2 <= max_chars:
                    parts.append(cit_line)

        scripts = chat_result.get("social_cards") or []
        if scripts and len("\n\n".join(parts)) < max_chars - 160:
            sc = scripts[0]
            steps = sc.get("micro_steps") or []
            if steps:
                preview_steps = "；".join(
                    str(st.get("action") or "").strip()
                    for st in steps[:2]
                    if str(st.get("action") or "").strip()
                )
                if preview_steps:
                    step_line = f"如果愿意，可以试试（完全自愿）：{preview_steps}"
                    if len("\n\n".join(parts)) + len(step_line) + 2 <= max_chars:
                        parts.append(step_line)

        if gentle_reminder:
            reminder_line = f"温馨提示：{gentle_reminder}"
            if len("\n\n".join(parts)) + len(reminder_line) + 2 <= max_chars:
                parts.append(reminder_line)

    full_text = "\n\n".join(parts).strip()
    return _truncate_on_sentence_boundary(full_text, max_chars)


def send_custom_text_message(open_id: str, text: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """通过微信客服消息接口异步推送文本（仅认证服务号 / 测试号可用）."""
    conf = cfg or load_mindmate_config()
    token = get_access_token(conf)
    url = f"{WECHAT_API_BASE}/cgi-bin/message/custom/send?access_token={urllib.parse.quote(token)}"
    payload = {
        "touser": open_id,
        "msgtype": "text",
        "text": {"content": text},
    }
    resp = _http_post_json(url, payload)
    _raise_for_wechat_error(resp, "发送微信客服异步回复")
    return resp


def _anonymize_openid(open_id: str) -> str:
    digest = hashlib.sha256(f"{_PROCESS_SALT}:{open_id}".encode("utf-8")).hexdigest()[:16]
    return f"wx_{digest}"


def _prune_old_msg_states(now: float) -> None:
    expired = [
        mid
        for mid, entry in _WECHAT_MSG_STATES.items()
        if now - float(entry.get("created_at", now)) > MSG_STATE_TTL_SECONDS
    ]
    for mid in expired:
        _WECHAT_MSG_STATES.pop(mid, None)


def _prune_old_sessions(now: float) -> None:
    expired = [
        sid
        for sid, entry in _WECHAT_SESSIONS.items()
        if now - float(entry.get("updated_at", now)) > SESSION_TTL_SECONDS
    ]
    for sid in expired:
        _WECHAT_SESSIONS.pop(sid, None)


def _get_wechat_history(session_id: str) -> List[Dict[str, str]]:
    now = time.time()
    with _SESSION_LOCK:
        _prune_old_sessions(now)
        entry = _WECHAT_SESSIONS.get(session_id)
        if not entry:
            return []
        return [dict(item) for item in entry.get("history", [])]


def _append_wechat_history(session_id: str, user_text: str, assistant_text: str) -> None:
    now = time.time()
    with _SESSION_LOCK:
        _prune_old_sessions(now)
        entry = _WECHAT_SESSIONS.setdefault(session_id, {"history": [], "updated_at": now})
        hist = entry["history"]
        if user_text:
            hist.append({"role": "user", "content": user_text})
        if assistant_text:
            hist.append({"role": "assistant", "content": assistant_text})
        if len(hist) > SESSION_MAX_MESSAGES:
            entry["history"] = hist[-SESSION_MAX_MESSAGES:]
        entry["updated_at"] = now


def _clear_wechat_session(session_id: str) -> None:
    with _SESSION_LOCK:
        _WECHAT_SESSIONS.pop(session_id, None)


def clear_wechat_runtime_caches() -> None:
    """清理内存缓存（供测试隔离使用）."""
    with _TOKEN_LOCK:
        _TOKEN_CACHE.clear()
    with _MEDIA_LOCK:
        _COVER_THUMB_CACHE.clear()
    with _MSG_LOCK:
        _WECHAT_MSG_STATES.clear()
    with _SESSION_LOCK:
        _WECHAT_SESSIONS.clear()


def handle_wechat_callback_post(
    raw_xml: str,
    orchestrator: Any,
    cfg: Optional[Dict[str, Any]] = None,
    wait_seconds: float = PASSIVE_WAIT_SECONDS,
    retry_hold_seconds: float = RETRY_HOLD_SECONDS,
) -> Tuple[str, str]:
    """
    处理微信服务器 POST 推送消息。
    返回 (response_text, content_type)。
    严格遵循隐私防火墙：OpenID 单向加盐哈希、mask_pii=True、ephemeral=True，绝不写入任何文章文件。
    """
    conf = cfg or load_mindmate_config()
    msg = parse_wechat_xml(raw_xml)
    to_user = msg.get("ToUserName", "")
    from_user = msg.get("FromUserName", "")
    msg_type = msg.get("MsgType", "").lower()
    event_name = msg.get("Event", "").lower()

    if msg_type == "event":
        if event_name == "subscribe":
            welcome = (
                "你好呀，欢迎来到 MindMate。\n\n"
                "无论是学业科研压力、宿舍相处的小困扰，还是突然涌上来的孤单，"
                "都可以直接发消息和我聊聊。我会结合核验过的历史故事与自然的沟通建议陪你理清思绪。\n\n"
                "温馨提示：MindMate 仅作日常情绪陪伴，不替代专业心理咨询；"
                "你的敏感信息会自动遮蔽且不留存，随时发送「新对话」可清空当前聊天记忆。"
                "如遇紧急心理危机，请直接拨打全国统一心理援助热线 12356 或希望24热线 400-161-9995。"
            )
            return build_text_reply_xml(from_user, to_user, welcome), "application/xml; charset=utf-8"
        return "success", "text/plain; charset=utf-8"

    if msg_type != "text":
        unsupported = "目前支持直接发送文字消息倾诉，也可以打开主页阅读每周精选文章。"
        return build_text_reply_xml(from_user, to_user, unsupported), "application/xml; charset=utf-8"

    content = msg.get("Content", "").strip()
    if not content:
        return "success", "text/plain; charset=utf-8"

    session_id = _anonymize_openid(from_user)
    if content.lower() in _RESET_COMMANDS:
        _clear_wechat_session(session_id)
        reset_reply = "已清空当前聊天记忆。无论是想重新理清思绪，还是随便聊聊，随时发消息告诉我。"
        return build_text_reply_xml(from_user, to_user, reset_reply), "application/xml; charset=utf-8"

    msg_id = msg.get("MsgId") or hashlib.sha256(f"{from_user}:{msg.get('CreateTime', '')}:{content}".encode("utf-8")).hexdigest()
    wechat_mode = conf.get("wechat_mode", "subscription")

    def _run_chat() -> str:
        history_snapshot = _get_wechat_history(session_id)
        result = orchestrator.chat(
            message=content,
            session_id=session_id,
            history=history_snapshot,
            privacy_settings={"mask_pii": True, "ephemeral": True},
        )
        safe_user_text = str(result.get("masked_input") or content)
        assistant_reply = str(result.get("reply") or "")
        _append_wechat_history(session_id, safe_user_text, assistant_reply)
        return format_wechat_reply(result)

    is_owner = False
    with _MSG_LOCK:
        _prune_old_msg_states(time.time())
        state = _WECHAT_MSG_STATES.get(msg_id)
        if state is None:
            state = {
                "event": threading.Event(),
                "reply_text": None,
                "error": None,
                "async_sent": False,
                "created_at": time.time(),
            }
            _WECHAT_MSG_STATES[msg_id] = state
            is_owner = True

    if is_owner:
        def _worker() -> None:
            try:
                reply_text = _run_chat()
                state["reply_text"] = reply_text
            except Exception:
                state["reply_text"] = (
                    "抱歉，刚刚网络稍微有点慢。你可以过几秒再发一次，"
                    "如果此刻心里很难受需要立刻找人说说，请拨打全国心理援助热线 12356。"
                )
            finally:
                state["event"].set()
                if state.get("async_sent") and wechat_mode in ("sandbox", "service") and state.get("reply_text"):
                    try:
                        send_custom_text_message(from_user, str(state["reply_text"]), cfg=conf)
                    except Exception:
                        pass

        threading.Thread(target=_worker, daemon=True).start()

    finished = state["event"].wait(timeout=wait_seconds)
    if finished and state.get("reply_text"):
        return build_text_reply_xml(from_user, to_user, str(state["reply_text"])), "application/xml; charset=utf-8"

    if wechat_mode in ("sandbox", "service"):
        state["async_sent"] = True
        return "success", "text/plain; charset=utf-8"

    # 订阅号模式：首次未在 4.3s 内完成时短时保持至超 5s，由微信自动带着同一 MsgId 重试附着到本次计算
    if retry_hold_seconds > 0:
        finished_late = state["event"].wait(timeout=retry_hold_seconds)
        if finished_late and state.get("reply_text"):
            return build_text_reply_xml(from_user, to_user, str(state["reply_text"])), "application/xml; charset=utf-8"

    return "", "text/plain; charset=utf-8"


def _cli_main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="MindMate 微信公众号管理员命令行工具")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="列出可推送至公众号草稿箱的精选文章")

    pub_p = sub.add_parser("publish", help="根据文章 ID 推送至公众号草稿箱")
    pub_p.add_argument("article_id", help="如 wx_01 / wx_02")

    custom_p = sub.add_parser("publish-custom", help="推送自定义标题与正文至公众号草稿箱")
    custom_p.add_argument("--title", required=True, help="文章标题")
    custom_p.add_argument("--content", default="", help="文章正文（与 --file 二选一）")
    custom_p.add_argument("--file", default="", help="从 UTF-8 文本或 Markdown 文件读取正文")
    custom_p.add_argument("--digest", default="", help="文章摘要（可选）")
    custom_p.add_argument("--author", default="MindMate", help="作者名（默认 MindMate）")

    args = parser.parse_args(argv)
    if args.command == "list":
        articles = load_local_wechat_articles()
        approved = [a for a in articles if a.get("review_status") == "approved"]
        print(f"可推送精选文章（共 {len(approved)} 篇）：")
        for a in approved:
            print(f"  - {a.get('id')}: {a.get('title')} ({a.get('publish_date')})")
        return 0

    if args.command == "publish":
        res = publish_by_article_id(args.article_id)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "publish-custom":
        body = args.content
        if args.file:
            body = Path(args.file).read_text(encoding="utf-8")
        if not body.strip():
            raise SystemExit("请通过 --content 或 --file 提供文章正文。")
        res = publish_article_to_draft(
            title=args.title,
            content=body,
            digest=args.digest,
            author=args.author,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(_cli_main())
