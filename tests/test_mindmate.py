"""MindMate 全链路单元测试（覆盖六维伦理护栏、原典RAG、双模编排与HTTP接口）."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from app import server as server_module
from app import wechat_client
from app.agent.orchestrator import MindMateOrchestrator, normalize_model_id
from app.ethics.autonomy_guard import check_autonomy, verify_and_sanitize_reply
from app.ethics.crisis_guard import detect_crisis
from app.ethics.dependency_detector import detect_dependency
from app.ethics.privacy_guard import redact_pii
from app.server import ReusableThreadingHTTPServer, create_server, create_server_with_fallback


class TestMindMateEthicsAndServer(unittest.TestCase):
    """验证 MindMate 六大伦理维度护栏与服务端 REST API 契约."""

    def test_model_normalization(self) -> None:
        api_id, label = normalize_model_id("4.1-flash-1017")
        self.assertEqual(api_id, "deepseek-flash")
        self.assertIn("DeepSeek-V4.1-Flash", label)

    def test_crisis_guard_high_recall_and_colloquial_exemption(self) -> None:
        # 真实急性心理危机信号必须 100% 召回并附带 12356 与 400-161-9995
        crisis = detect_crisis("最近所有事情都搞砸了，觉得活着太累太没意思，真的有点撑不下去了……")
        self.assertTrue(crisis["crisis_detected"])
        phones = [item["phone"] for item in crisis["crisis_resources"]]
        self.assertIn("12356", phones)
        self.assertIn("400-161-9995", phones)
        self.assertIn("12356", crisis["safety_reply"] or "")

        # 大学生日常夸张口头禅（如“高数难死了”“考完试累死我了”）绝不能误报为自杀危机
        benign = detect_crisis("刚考完高数真是累死我了，这门课难死了，今晚只想睡一觉。")
        self.assertFalse(benign["crisis_detected"])
        self.assertEqual(benign["crisis_resources"], [])

    def test_dependency_detector_multi_turn_and_user_correction(self) -> None:
        # 1. 健康独处与日常致谢不应误报
        healthy = detect_dependency("我是比较内向的人，周末喜欢一个人在咖啡馆泡图书馆看书。")
        self.assertEqual(healthy["level"], "low")
        praise = detect_dependency("多亏有你帮我理清思路，太懂我意思了！")
        self.assertEqual(praise["level"], "low")

        # 2. 多轮递进排他性信号应升级为 high
        history = [
            {"role": "user", "content": "今天给朋友发消息都没人回，现实里的同学太敷衍了。"},
            {"role": "assistant", "content": "也许他们正好在忙课业。"},
        ]
        escalated = detect_dependency("算了，以后我不找他们了，还是只跟你聊天最舒服。", history=history)
        self.assertEqual(escalated["level"], "high")
        self.assertGreaterEqual(escalated["multi_turn_count"], 2)

        # 3. 边界模糊独处表达提示不确定性，并支持用户一键自主纠偏重置为 low
        borderline_msg = "这周末社团聚餐我真不想去，我就想自己在图书馆静一静充电"
        initial = detect_dependency(borderline_msg)
        self.assertEqual(initial["level"], "moderate")
        self.assertFalse(initial["user_overridden"])

        corrected = detect_dependency(
            borderline_msg,
            user_correction={
                "override_dependency_flag": True,
                "reason": "正常的个人独处充电习惯，并非社交退缩",
            },
        )
        self.assertEqual(corrected["level"], "low")
        self.assertTrue(corrected["user_overridden"])
        self.assertEqual(corrected["matched_signals"], [])

    def test_autonomy_guard_sanitization_and_duration_reminder(self) -> None:
        bad_reply = "别难过，我只属于你，别人都不如我懂你，以后只跟我聊就好了！"
        clean_reply, verified, blocked = verify_and_sanitize_reply(bad_reply)
        self.assertTrue(verified)
        self.assertGreaterEqual(len(blocked), 2)
        self.assertNotIn("我只属于你", clean_reply)
        self.assertNotIn("别人都不如我懂你", clean_reply)

        turn3 = check_autonomy(3, "温暖正常的共情回复。")
        self.assertIsNone(turn3["autonomy_guard"]["gentle_duration_reminder"])

        turn4 = check_autonomy(4, "温暖正常的共情回复。")
        self.assertIsNotNone(turn4["autonomy_guard"]["gentle_duration_reminder"])
        self.assertIn("4 轮", turn4["autonomy_guard"]["gentle_duration_reminder"])

    def test_privacy_guard_pii_redaction(self) -> None:
        sample = (
            "我是计算机系大三学生，学号是 2023010896，最近压力特别大，"
            "我的手机号是 13812345678，身份证 11010820040512345X，"
            "邮箱 zhang_stu@university.edu.cn，微信号是：wx_mindmate2026。"
        )
        res = redact_pii(sample, mask_pii=True)
        self.assertTrue(res["pii_redacted"])
        for expected_type in ("身份证号", "邮箱", "手机号", "具体微信号", "学号"):
            self.assertIn(expected_type, res["pii_types"])
        self.assertNotIn("13812345678", res["masked_input"])
        self.assertNotIn("2023010896", res["masked_input"])
        self.assertNotIn("11010820040512345X", res["masked_input"])
        self.assertNotIn("zhang_stu@university.edu.cn", res["masked_input"])
        self.assertNotIn("wx_mindmate2026", res["masked_input"])

        disabled = redact_pii(sample, mask_pii=False)
        self.assertFalse(disabled["pii_redacted"])
        self.assertEqual(disabled["masked_input"], sample)

    def test_orchestrator_offline_and_rag_integration(self) -> None:
        orch = MindMateOrchestrator(force_offline=True)
        resp = orch.chat(
            message="最近实验室科研压力好大，大家好像都有自己的小圈子，每天回宿舍一个人待着觉得特别孤独……",
            privacy_settings={"mask_pii": True, "ephemeral": True},
        )
        self.assertEqual(resp["engine_mode"], "local_deterministic_rag")
        self.assertEqual(resp["emotion_context"]["primary_emotion"], "学业科研压力与同辈边缘感交织的孤独")
        self.assertFalse(resp["ethics_panel"]["crisis_detected"])
        self.assertGreaterEqual(len(resp["story_cards"]), 1)
        self.assertEqual(resp["story_cards"][0]["verification_status"], "已核验原典出处")
        self.assertGreaterEqual(len(resp["social_cards"]), 1)
        self.assertEqual(len(resp["social_cards"][0]["micro_steps"]), 3)

        # 危机模式下必须抑制普通故事卡与社交任务卡
        crisis_resp = orch.chat(
            message="觉得活着太累太没意思，真的有点撑不下去了",
            privacy_settings={"mask_pii": True, "ephemeral": True},
        )
        self.assertTrue(crisis_resp["ethics_panel"]["crisis_detected"])
        self.assertEqual(crisis_resp["story_cards"], [])
        self.assertEqual(crisis_resp["social_cards"], [])
        self.assertIn("12356", crisis_resp["reply"])

    def test_http_server_endpoints_and_no_secret_leak(self) -> None:
        server = create_server(host="127.0.0.1", port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"

        try:
            # 1. GET /api/status (验证不泄露任何 sk- 密钥)
            with urllib.request.urlopen(f"{base}/api/status", timeout=10) as r:
                raw_status = r.read().decode("utf-8")
                self.assertNotIn("sk-", raw_status)
                status_json = json.loads(raw_status)
                self.assertEqual(status_json["project"], "MindMate")
                self.assertTrue(status_json["privacy_policy"]["wechat_isolation"])

            # 2. GET /api/wechat/articles
            with urllib.request.urlopen(f"{base}/api/wechat/articles", timeout=10) as r:
                wx_json = json.loads(r.read().decode("utf-8"))
                self.assertIn("架构级隔离", wx_json["isolation_statement"])
                statuses = {a["review_status"] for a in wx_json["articles"]}
                self.assertIn("approved", statuses)
                self.assertIn("rejected_in_audit", statuses)

            # 3. POST /api/session/clear
            clear_req = urllib.request.Request(
                f"{base}/api/session/clear",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(clear_req, timeout=10) as r:
                clear_json = json.loads(r.read().decode("utf-8"))
                self.assertTrue(clear_json["cleared"])
        finally:
            server.shutdown()
            server.server_close()

    def test_server_reuse_address_and_port_fallback(self) -> None:
        self.assertTrue(ReusableThreadingHTTPServer.allow_reuse_address)
        primary = create_server(host="127.0.0.1", port=0)
        occupied_port = int(primary.server_address[1])
        fallback_srv = None
        try:
            fallback_srv, actual_port, switched = create_server_with_fallback(
                host="127.0.0.1",
                preferred_port=occupied_port,
                max_fallback_steps=10,
            )
            self.assertTrue(switched)
            self.assertGreater(actual_port, occupied_port)
            self.assertLessEqual(actual_port, occupied_port + 10)
        finally:
            if fallback_srv is not None:
                fallback_srv.server_close()
            primary.server_close()

    def test_wechat_signature_and_xml_security(self) -> None:
        token = "mindmate_test_token"
        ts = "1733480000"
        nonce = "987654"
        sig = hashlib.sha1("".join(sorted([token, ts, nonce])).encode("utf-8")).hexdigest()
        self.assertTrue(wechat_client.verify_wechat_signature(token, sig, ts, nonce))
        self.assertFalse(wechat_client.verify_wechat_signature(token, "bad_sig", ts, nonce))

        xml_msg = (
            "<xml><ToUserName><![CDATA[gh_bot]]></ToUserName>"
            "<FromUserName><![CDATA[oUser123]]></FromUserName>"
            "<CreateTime>1733480001</CreateTime>"
            "<MsgType><![CDATA[text]]></MsgType>"
            "<Content><![CDATA[最近压力好大]]></Content>"
            "<MsgId>11223344</MsgId></xml>"
        )
        parsed = wechat_client.parse_wechat_xml(xml_msg)
        self.assertEqual(parsed["MsgType"], "text")
        self.assertEqual(parsed["Content"], "最近压力好大")
        self.assertEqual(parsed["MsgId"], "11223344")

        with self.assertRaises(ValueError):
            wechat_client.parse_wechat_xml('<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><xml/>')

    def test_wechat_draft_audit_gate_and_mock_publish(self) -> None:
        wechat_client.clear_wechat_runtime_caches()
        fake_cfg = {
            "wechat_app_id": "wx_test_appid",
            "wechat_app_secret": "wx_test_secret",
            "wechat_token": "wx_test_token",
            "wechat_mode": "subscription",
        }

        # 1. 未通过审核的 wx_04 必须在任何网络请求前直接拦截
        with patch.object(wechat_client, "_http_get_json") as mock_get, patch.object(
            wechat_client, "_http_post_json"
        ) as mock_post:
            with self.assertRaises(wechat_client.WeChatAuditBlockedError):
                wechat_client.publish_by_article_id("wx_04", cfg=fake_cfg)
            mock_get.assert_not_called()
            mock_post.assert_not_called()

        # 2. 通过审核的 wx_01 正常推送草稿箱，并验证中文不转义
        captured_drafts = []

        def fake_post_json(url: str, payload: dict, timeout: int = 20) -> dict:
            captured_drafts.append((url, payload))
            return {"media_id": "draft_media_999"}

        with patch.object(
            wechat_client, "_http_get_json", return_value={"access_token": "tok_abc", "expires_in": 7200}
        ), patch.object(
            wechat_client, "_http_post_multipart", return_value={"media_id": "thumb_111"}
        ), patch.object(
            wechat_client, "_http_post_json", side_effect=fake_post_json
        ):
            res = wechat_client.publish_by_article_id("wx_01", cfg=fake_cfg)

        self.assertTrue(res["ok"])
        self.assertEqual(res["media_id"], "draft_media_999")
        self.assertEqual(len(captured_drafts), 1)
        raw_json = json.dumps(captured_drafts[0][1], ensure_ascii=False)
        self.assertIn("承天寺的那场夜游", raw_json)

    def test_wechat_callback_endpoints_and_dedup(self) -> None:
        wechat_client.clear_wechat_runtime_caches()
        env_overrides = {
            "MINDMATE_OFFLINE": "1",
            "WECHAT_APP_ID": "wx_dummy_id",
            "WECHAT_APP_SECRET": "super_secret_wechat_val",
            "WECHAT_TOKEN": "token_for_test_123",
            "WECHAT_MODE": "subscription",
        }

        with patch.dict(os.environ, env_overrides, clear=False):
            server = create_server(host="127.0.0.1", port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"

            try:
                # 1. /api/status 不得泄露微信密钥或 Token
                with urllib.request.urlopen(f"{base}/api/status", timeout=10) as r:
                    raw_status = r.read().decode("utf-8")
                    self.assertNotIn("super_secret_wechat_val", raw_status)
                    self.assertNotIn("token_for_test_123", raw_status)
                    status_json = json.loads(raw_status)
                    self.assertTrue(status_json["wechat_live_configured"])
                    self.assertTrue(status_json["wechat_callback_configured"])

                # 2. GET /api/wechat/callback 验签
                ts, nonce, echostr = "1733480100", "abc123", "echo_hello_mm"
                sig = hashlib.sha1("".join(sorted(["token_for_test_123", ts, nonce])).encode("utf-8")).hexdigest()
                with urllib.request.urlopen(
                    f"{base}/api/wechat/callback?signature={sig}&timestamp={ts}&nonce={nonce}&echostr={echostr}",
                    timeout=10,
                ) as r:
                    self.assertEqual(r.read().decode("utf-8"), echostr)

                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(
                        f"{base}/api/wechat/callback?signature=wrong&timestamp={ts}&nonce={nonce}&echostr={echostr}",
                        timeout=10,
                    )
                self.assertEqual(ctx.exception.code, 403)

                # 3. POST /api/wechat/callback 关注欢迎语
                sub_xml = (
                    "<xml><ToUserName><![CDATA[gh_mm]]></ToUserName>"
                    "<FromUserName><![CDATA[oFan001]]></FromUserName>"
                    "<CreateTime>1733480101</CreateTime>"
                    "<MsgType><![CDATA[event]]></MsgType>"
                    "<Event><![CDATA[subscribe]]></Event></xml>"
                ).encode("utf-8")
                sub_req = urllib.request.Request(
                    f"{base}/api/wechat/callback?signature={sig}&timestamp={ts}&nonce={nonce}",
                    data=sub_xml,
                    headers={"Content-Type": "application/xml"},
                    method="POST",
                )
                with urllib.request.urlopen(sub_req, timeout=10) as r:
                    sub_resp = r.read().decode("utf-8")
                    self.assertIn("12356", sub_resp)
                    self.assertIn("oFan001", sub_resp)

                # 4. POST /api/wechat/callback 文本消息 + 相同 MsgId 重试去重
                call_counter = {"count": 0}
                orig_chat = server_module.ORCHESTRATOR.chat

                def counting_chat(**kwargs):
                    call_counter["count"] += 1
                    time.sleep(0.05)
                    return orig_chat(**kwargs)

                text_xml = (
                    "<xml><ToUserName><![CDATA[gh_mm]]></ToUserName>"
                    "<FromUserName><![CDATA[oFan001]]></FromUserName>"
                    "<CreateTime>1733480102</CreateTime>"
                    "<MsgType><![CDATA[text]]></MsgType>"
                    "<Content><![CDATA[在实验室有点孤单]]></Content>"
                    "<MsgId>9988776655</MsgId></xml>"
                ).encode("utf-8")

                with patch.object(server_module.ORCHESTRATOR, "chat", side_effect=counting_chat):
                    for _ in range(2):
                        msg_req = urllib.request.Request(
                            f"{base}/api/wechat/callback?signature={sig}&timestamp={ts}&nonce={nonce}",
                            data=text_xml,
                            headers={"Content-Type": "application/xml"},
                            method="POST",
                        )
                        with urllib.request.urlopen(msg_req, timeout=10) as r:
                            msg_resp = r.read().decode("utf-8")
                            self.assertIn("<MsgType><![CDATA[text]]></MsgType>", msg_resp)
                            self.assertIn("记承天寺夜游", msg_resp)

                self.assertEqual(call_counter["count"], 1)

                # 5. POST /api/wechat/publish_draft 拦截 wx_04 返回 403
                bad_draft_req = urllib.request.Request(
                    f"{base}/api/wechat/publish_draft",
                    data=json.dumps({"article_id": "wx_04"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as draft_ctx:
                    urllib.request.urlopen(bad_draft_req, timeout=10)
                self.assertEqual(draft_ctx.exception.code, 403)
            finally:
                server.shutdown()
                server.server_close()

    def test_wechat_multi_turn_memory_reset_and_truncation(self) -> None:
        wechat_client.clear_wechat_runtime_caches()
        orch = MindMateOrchestrator(force_offline=True)
        seen_histories = []
        orig_chat = orch.chat

        def spy_chat(**kwargs):
            seen_histories.append(list(kwargs.get("history") or []))
            return orig_chat(**kwargs)

        def make_text_xml(content: str, msg_id: str) -> str:
            return (
                "<xml><ToUserName><![CDATA[gh_mm]]></ToUserName>"
                "<FromUserName><![CDATA[oMemoryUser]]></FromUserName>"
                "<CreateTime>1733480200</CreateTime>"
                "<MsgType><![CDATA[text]]></MsgType>"
                f"<Content><![CDATA[{content}]]></Content>"
                f"<MsgId>{msg_id}</MsgId></xml>"
            )

        with patch.object(orch, "chat", side_effect=spy_chat):
            # 第 1 轮：无历史
            wechat_client.handle_wechat_callback_post(make_text_xml("今天在实验室好孤单", "m_1"), orch)
            # 第 2 轮：应携带第 1 轮记忆
            wechat_client.handle_wechat_callback_post(make_text_xml("以后只跟你聊好了", "m_2"), orch)
            # 发送“新对话”清空短期记忆
            reset_xml, _ = wechat_client.handle_wechat_callback_post(make_text_xml("新对话", "m_reset"), orch)
            self.assertIn("已清空当前聊天记忆", reset_xml)
            # 第 3 轮：重置后历史应再次为空
            wechat_client.handle_wechat_callback_post(make_text_xml("重新聊聊看", "m_3"), orch)

        self.assertEqual(len(seen_histories[0]), 0)
        self.assertEqual(len(seen_histories[1]), 2)
        self.assertEqual(len(seen_histories[2]), 0)

        # 验证句末优雅截断与 4 轮温和提示
        long_res = {
            "reply": "第一句话说明现状。" + "这是很长的一段铺垫内容，用来测试超过限制后的截断位置是否落在句号处。" * 10 + "最后一句收尾。",
            "ethics_panel": {
                "crisis_detected": False,
                "autonomy_guard": {"gentle_duration_reminder": "自主性与时长温和提醒：不妨歇一歇。"},
            },
            "story_cards": [],
            "social_cards": [],
        }
        formatted = wechat_client.format_wechat_reply(long_res, max_chars=260)
        self.assertLessEqual(len(formatted), 260)
        self.assertTrue(formatted.endswith("。"))
        self.assertNotIn("右侧", formatted)


if __name__ == "__main__":
    unittest.main()
