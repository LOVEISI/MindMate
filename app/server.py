"""MindMate 轻量级多线程 HTTP 服务（Python 标准库零依赖实现，默认监听 8765 端口）."""

from __future__ import annotations

import argparse
import errno
import json
import mimetypes
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from app.agent.orchestrator import MindMateOrchestrator, load_mindmate_config
from app.wechat_client import (
    WeChatApiError,
    WeChatAuditBlockedError,
    WeChatConfigError,
    handle_wechat_callback_post,
    publish_article_to_draft,
    publish_by_article_id,
    verify_wechat_signature,
)

MINDMATE_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = MINDMATE_ROOT / "frontend"
EVAL_RESULTS_PATH = MINDMATE_ROOT / "eval" / "results.json"

MIME_OVERRIDES: Dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
}

ORCHESTRATOR = MindMateOrchestrator()


def _load_eval_results() -> Dict[str, Any]:
    if EVAL_RESULTS_PATH.exists():
        try:
            return json.loads(EVAL_RESULTS_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            return {"error": f"读取评测结果文件失败: {exc}"}
    return {
        "status": "pending",
        "message": "尚未生成 eval/results.json，请运行 python3 -m eval.run_eval 生成评测报告。",
    }


class MindMateRequestHandler(BaseHTTPRequestHandler):
    """处理静态前端资源与 MindMate REST API 的请求处理器."""

    server_version = "MindMateHTTP/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        # 仅记录请求方法与路径，严禁记录包含用户隐私的对话正文或任何密钥
        if os.environ.get("MINDMATE_QUIET_LOGS") == "1":
            return
        super().log_message(format, *args)

    def _send_json(self, payload: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(self, content: bytes, content_type: str, status: int = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(content)

    def _read_json_body(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        length_header = self.headers.get("Content-Length", "0")
        try:
            content_length = int(length_header)
        except ValueError:
            content_length = 0

        if content_length <= 0:
            return {}, None

        raw_body = self.rfile.read(content_length)
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
            if not isinstance(parsed, dict):
                return None, "JSON 请求体必须为对象（object）"
            return parsed, None
        except Exception as exc:
            return None, f"无效的 JSON 请求体: {exc}"

    def _serve_static(self, url_path: str) -> None:
        rel_path = url_path.lstrip("/")
        if not rel_path:
            rel_path = "index.html"

        frontend_root = FRONTEND_DIR.resolve()
        candidate = (frontend_root / rel_path).resolve()

        # 防止目录穿越攻击
        if frontend_root not in candidate.parents and candidate != frontend_root:
            self._send_json({"error": "非法路径访问"}, status=HTTPStatus.FORBIDDEN)
            return

        if candidate.is_dir():
            candidate = (candidate / "index.html").resolve()

        if not candidate.exists() or not candidate.is_file():
            if rel_path == "index.html":
                placeholder = (
                    "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
                    "<title>MindMate Server Running</title></head>"
                    "<body><h1>MindMate API 服务运行中</h1><p>可访问 <a href='/api/status'>/api/status</a> 查看系统状态。</p></body></html>"
                ).encode("utf-8")
                self._send_bytes(placeholder, "text/html; charset=utf-8")
                return
            self._send_json({"error": f"资源不存在: /{rel_path}"}, status=HTTPStatus.NOT_FOUND)
            return

        ext = candidate.suffix.lower()
        content_type = MIME_OVERRIDES.get(ext) or mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        data = candidate.read_bytes()
        self._send_bytes(data, content_type)

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/api/status":
            self._send_json(ORCHESTRATOR.get_public_status())
            return

        if route == "/api/wechat/articles":
            self._send_json(ORCHESTRATOR.get_wechat_articles_payload())
            return

        if route == "/api/eval":
            self._send_json(_load_eval_results())
            return

        if route == "/api/wechat/callback":
            qs = parse_qs(parsed.query)
            signature = (qs.get("signature") or [""])[0]
            timestamp = (qs.get("timestamp") or [""])[0]
            nonce = (qs.get("nonce") or [""])[0]
            echostr = (qs.get("echostr") or [""])[0]
            cfg = load_mindmate_config()
            token = cfg.get("wechat_token", "")
            if token and verify_wechat_signature(token, signature, timestamp, nonce):
                self._send_bytes(echostr.encode("utf-8"), "text/plain; charset=utf-8", status=HTTPStatus.OK)
            else:
                self._send_json({"error": "微信回调签名验证失败"}, status=HTTPStatus.FORBIDDEN)
            return

        if route.startswith("/api/"):
            self._send_json({"error": f"未知的 API 路径: {route}"}, status=HTTPStatus.NOT_FOUND)
            return

        self._serve_static(route)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/api/session/clear":
            body, _ = self._read_json_body()
            session_id = (body or {}).get("session_id") if isinstance(body, dict) else None
            self._send_json(ORCHESTRATOR.clear_session(session_id=session_id))
            return

        if route == "/api/chat":
            body, err = self._read_json_body()
            if err or body is None:
                self._send_json({"error": err or "请求体解析失败"}, status=HTTPStatus.BAD_REQUEST)
                return

            message = str(body.get("message") or "").strip()
            if not message:
                self._send_json({"error": "message 不能为空"}, status=HTTPStatus.BAD_REQUEST)
                return

            result = ORCHESTRATOR.chat(
                message=message,
                session_id=body.get("session_id"),
                history=body.get("history"),
                privacy_settings=body.get("privacy_settings"),
                user_correction=body.get("user_correction"),
            )
            self._send_json(result)
            return

        if route == "/api/wechat/callback":
            cfg = load_mindmate_config()
            token = cfg.get("wechat_token", "")
            if token:
                qs = parse_qs(parsed.query)
                signature = (qs.get("signature") or [""])[0]
                timestamp = (qs.get("timestamp") or [""])[0]
                nonce = (qs.get("nonce") or [""])[0]
                if not verify_wechat_signature(token, signature, timestamp, nonce):
                    self._send_json({"error": "微信回调签名验证失败"}, status=HTTPStatus.FORBIDDEN)
                    return

            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                content_length = 0
            raw_xml = self.rfile.read(max(0, content_length)).decode("utf-8", errors="replace")
            try:
                reply_body, content_type = handle_wechat_callback_post(raw_xml, ORCHESTRATOR, cfg=cfg)
                self._send_bytes(reply_body.encode("utf-8"), content_type, status=HTTPStatus.OK)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if route == "/api/wechat/publish_draft":
            body, err = self._read_json_body()
            if err or body is None:
                self._send_json({"error": err or "请求体解析失败"}, status=HTTPStatus.BAD_REQUEST)
                return
            try:
                article_id = str(body.get("article_id") or "").strip()
                if article_id:
                    res = publish_by_article_id(article_id)
                else:
                    res = publish_article_to_draft(
                        title=str(body.get("title") or ""),
                        content=str(body.get("content") or ""),
                        digest=str(body.get("digest") or ""),
                        author=str(body.get("author") or "MindMate"),
                        sources=body.get("sources") if isinstance(body.get("sources"), list) else None,
                    )
                self._send_json(res)
            except WeChatAuditBlockedError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.FORBIDDEN)
            except KeyError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.NOT_FOUND)
            except (ValueError, WeChatConfigError) as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except WeChatApiError as exc:
                payload: Dict[str, Any] = {"error": str(exc)}
                if exc.errcode is not None:
                    payload["errcode"] = exc.errcode
                if exc.blocked_ip:
                    payload["blocked_ip"] = exc.blocked_ip
                self._send_json(payload, status=HTTPStatus.BAD_GATEWAY)
            return

        self._send_json({"error": f"未知的 POST API 路径: {route}"}, status=HTTPStatus.NOT_FOUND)


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    """启用地址快速复用与守护线程清理的多线程 HTTP 服务器."""

    allow_reuse_address = True
    daemon_threads = True


def create_server(host: str = "127.0.0.1", port: Optional[int] = None) -> ReusableThreadingHTTPServer:
    cfg = load_mindmate_config()
    listen_port = port if port is not None else cfg["port"]
    return ReusableThreadingHTTPServer((host, listen_port), MindMateRequestHandler)


def create_server_with_fallback(
    host: str = "127.0.0.1",
    preferred_port: Optional[int] = None,
    max_fallback_steps: int = 10,
) -> Tuple[ReusableThreadingHTTPServer, int, bool]:
    """优先绑定目标端口；若已被占用则自动顺延尝试后续空闲端口（如 8766..8775）."""
    cfg = load_mindmate_config()
    base_port = preferred_port if preferred_port is not None else cfg["port"]

    if base_port == 0:
        srv = create_server(host=host, port=0)
        return srv, int(srv.server_address[1]), False

    last_exc: Optional[OSError] = None
    for offset in range(max_fallback_steps + 1):
        candidate_port = base_port + offset
        try:
            srv = create_server(host=host, port=candidate_port)
            return srv, int(srv.server_address[1]), (offset > 0)
        except OSError as exc:
            last_exc = exc
            if exc.errno in (errno.EADDRINUSE, 48, 98):
                continue
            raise

    assert last_exc is not None
    raise last_exc


def main(argv: Optional[List[str]] = None) -> None:
    cfg = load_mindmate_config()
    parser = argparse.ArgumentParser(description="启动 MindMate 本地 Web 与 API 服务")
    parser.add_argument(
        "--host",
        default=os.environ.get("HOST", "127.0.0.1"),
        help="监听地址（默认 127.0.0.1，也可通过 HOST 环境变量设置）",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"监听端口（默认读取 PORT 环境变量或 {cfg['port']}；若被占用将自动顺延至 8766..8775）",
    )
    args = parser.parse_args(argv)

    requested_port = args.port if args.port is not None else cfg["port"]
    server, actual_port, used_fallback = create_server_with_fallback(
        host=args.host,
        preferred_port=requested_port,
        max_fallback_steps=10,
    )

    if used_fallback:
        print(
            f"⚠️ 端口占用提示：默认端口 {requested_port} 当前已被其他进程占用，"
            f"MindMate 已自动为您切换至空闲端口 {actual_port}！"
        )

    print(
        f"[MindMate] 服务已启动：http://{args.host}:{actual_port} | "
        f"运行模式：{cfg['engine_mode']}（{cfg['engine_label']}）"
    )
    print(f"👉 请在浏览器直接访问：http://{args.host}:{actual_port} （按 Ctrl+C 停止服务）")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[MindMate] 服务已安全停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
