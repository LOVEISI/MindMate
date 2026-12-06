"""MindMate 核心对话编排器（支持 DeepSeek/OpenAI 兼容大模型 API 与本地确定性 RAG 双引擎）."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.ethics import (
    WECHAT_ISOLATION_STATEMENT,
    build_privacy_notice,
    check_autonomy,
    detect_crisis,
    detect_dependency,
    redact_pii,
)

MINDMATE_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE_PATH = MINDMATE_ROOT / ".env"

NON_MEDICAL_DISCLAIMER = (
    "非医疗/非心理诊断声明：MindMate 仅提供日常情绪倾听、经核验的历史人文故事参考与现实社交破冰建议，"
    "不提供心理疾病诊断、心理治疗或医疗处方服务。"
)

# 最小化原典核验兜底数据（仅当 app.knowledge.retriever 尚未就绪或导入异常时启用）
_FALLBACK_STORIES: List[Dict[str, Any]] = [
    {
        "id": "fallback_sushi_01",
        "figure": "苏轼",
        "era": "北宋",
        "title": "黄州贬谪夜寻张怀民：一句轻唤连接两颗孤独的心",
        "summary": "元丰六年苏轼谪居黄州，困顿孤寂之夜没有独自陷入内耗，而是步出庭院去寻同样被贬的张怀民，两人相视漫步于月色竹柏影下。",
        "verified_quote": "怀民亦未寝，相与步于中庭。庭下如积水空明，水中藻、荇交横，盖竹柏影也。",
        "source_citation": "苏轼《东坡志林·卷一·记承天寺夜游》（元丰六年十月十二日夜）",
        "verification_status": "已核验原典出处",
        "relevance_reason": "面对边缘感与孤独时，一次无需长篇大论的轻量邀约（哪怕只是散步十分钟）就能打破隔阂。",
        "tags": ["孤独", "挚友", "破冰", "低谷"],
    },
    {
        "id": "fallback_shitiesheng_02",
        "figure": "史铁生",
        "era": "当代",
        "title": "地坛中的沉思与重返人间连接",
        "summary": "青年史铁生在双腿瘫痪后曾长期独自摇着轮椅躲进地坛公园，在接纳自身脆弱、与母亲和友人重新对话的过程中重建了生命支点。",
        "verified_quote": "一个人，出生了，这就不再是一个可以辩论的问题，而只是上帝交给他的一个事实。",
        "source_citation": "史铁生《我与地坛》（载《上海文学》1991年第1期）",
        "verification_status": "已核验原典出处",
        "relevance_reason": "允许自己拥有安静整理情绪的空间，同时不必独自封闭所有通往现实关怀的门。",
        "tags": ["独处", "低谷", "学业压力", "接纳"],
    },
]

_FALLBACK_SOCIAL_SCRIPTS: List[Dict[str, Any]] = [
    {
        "id": "fallback_script_lab_01",
        "scenario": "实验室/课题组边缘感破冰",
        "title": "借日常小事向同门师兄姐自然搭话",
        "target_person": "实验室同门同学或工位相邻的师兄师姐",
        "natural_script": "“师兄/XX，我刚看文献/跑实验卡在一个小细节上，待会你去接水或者去食堂的时候方便顺路请教你两分钟吗？”",
        "why_it_works": "以具体且低负担的日常场景（接水/去食堂顺路）切入，避免刻意社交的尴尬，给对方留出轻松回应的空间。",
        "micro_steps": [
            {
                "level": "极低门槛",
                "action": "明天进实验室或离开时，对工位最近的同学点头微笑说一句“早呀”或“先回宿舍啦”。",
                "voluntary_note": "只需一秒钟，无需开启长对话，随时可按状态决定。",
            },
            {
                "level": "轻量互动",
                "action": "在拼咖啡、点果切或拿快递时顺口问一句旁边的同学要不要一起带。",
                "voluntary_note": "完全自愿；若对方正好不需要也非常自然，零心理负担。",
            },
            {
                "level": "现实连接",
                "action": "组会后或傍晚约一位聊得来的同学一起去食堂吃晚饭，顺便聊聊最近共同的实验困扰。",
                "voluntary_note": "当你觉得精力充沛时再尝试；今天只想先休息也完全没问题。",
            },
        ],
        "tags": ["实验室", "孤独", "小圈子", "破冰"],
    }
]

_FALLBACK_WECHAT_ARTICLES: List[Dict[str, Any]] = [
    {
        "id": "fallback_wx_01",
        "issue_no": "第 01 期",
        "title": "当苏轼在黄州睡不着：为什么最高级的破冰不需要讨好",
        "publish_date": "2026-11-20",
        "category": "历史人物与现实连接",
        "summary": "从《记承天寺夜游》看大学生同辈交往中的低压力连接方式。",
        "content_preview": "很多人以为融入圈子必须八面玲珑，但元丰六年的那个夜晚，苏轼只是走过去喊了一声张怀民……",
        "sources_checked": ["《东坡志林》中华书局点校本卷一"],
        "review_status": "approved",
        "reviewer_note": "人工复核通过：原典引文逐字核对无误，无虚构语录。",
        "privacy_isolation_verified": True,
    }
]


def _parse_dotenv_file(env_path: Path) -> Dict[str, str]:
    """纯标准库解析 .env 文件，不污染也不泄露密钥."""
    values: Dict[str, str] = {}
    if not env_path.exists():
        return values
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
                val = val[1:-1]
            values[key] = val
    except OSError:
        return {}
    return values


def normalize_model_id(raw_model: str) -> Tuple[str, str]:
    """将模型别名规范化为接口真实 ID 与可读展示标签."""
    cleaned = (raw_model or "").strip()
    lowered = cleaned.lower()
    if lowered in ("", "4.1-flash-1017", "deepseek-v4.1-flash", "deepseek-4.1-flash", "deepseek-flash"):
        return "deepseek-flash", "DeepSeek-V4.1-Flash (deepseek-flash)"
    return cleaned, cleaned


def load_mindmate_config(force_offline: bool = False) -> Dict[str, Any]:
    """加载运行配置（优先环境变量覆盖，其次读取 mindmate/.env）."""
    file_cfg = _parse_dotenv_file(ENV_FILE_PATH)

    offline_env = os.environ.get("MINDMATE_OFFLINE", "").strip().lower() in ("1", "true", "yes")
    if force_offline or offline_env:
        api_key = ""
    elif "OPENAI_API_KEY" in os.environ:
        api_key = os.environ["OPENAI_API_KEY"].strip()
    else:
        api_key = file_cfg.get("OPENAI_API_KEY", "").strip()

    base_url = (
        os.environ.get("OPENAI_BASE_URL")
        or file_cfg.get("OPENAI_BASE_URL")
        or "https://api.deepseek.com"
    ).strip().rstrip("/")

    raw_model = (
        os.environ.get("OPENAI_MODEL")
        or file_cfg.get("OPENAI_MODEL")
        or "deepseek-flash"
    ).strip()
    api_model, display_model = normalize_model_id(raw_model)

    port_raw = os.environ.get("PORT") or file_cfg.get("PORT") or "8765"
    try:
        port = int(port_raw)
    except ValueError:
        port = 8765

    wechat_app_id = (os.environ.get("WECHAT_APP_ID") or file_cfg.get("WECHAT_APP_ID") or "").strip()
    wechat_app_secret = (os.environ.get("WECHAT_APP_SECRET") or file_cfg.get("WECHAT_APP_SECRET") or "").strip()
    wechat_token = (os.environ.get("WECHAT_TOKEN") or file_cfg.get("WECHAT_TOKEN") or "").strip()
    wechat_encoding_aes_key = (
        os.environ.get("WECHAT_ENCODING_AES_KEY") or file_cfg.get("WECHAT_ENCODING_AES_KEY") or ""
    ).strip()
    wechat_mode = (os.environ.get("WECHAT_MODE") or file_cfg.get("WECHAT_MODE") or "subscription").strip().lower()
    if wechat_mode not in ("subscription", "service", "sandbox"):
        wechat_mode = "subscription"

    if api_key:
        engine_mode = "llm_api"
        if api_model == "deepseek-flash":
            engine_label = "真实大模型模式（DeepSeek-V4.1-Flash / deepseek-flash）"
        else:
            engine_label = f"真实大模型模式（{display_model}）"
        llm_model: Optional[str] = display_model
    else:
        engine_mode = "local_deterministic_rag"
        engine_label = "本地确定性 RAG + 结构化共情与伦理规则引擎"
        llm_model = None

    return {
        "api_key": api_key,
        "base_url": base_url,
        "api_model": api_model,
        "llm_model": llm_model,
        "engine_mode": engine_mode,
        "engine_label": engine_label,
        "port": port,
        "wechat_app_id": wechat_app_id,
        "wechat_app_secret": wechat_app_secret,
        "wechat_token": wechat_token,
        "wechat_encoding_aes_key": wechat_encoding_aes_key,
        "wechat_mode": wechat_mode,
        "wechat_live_configured": bool(wechat_app_id and wechat_app_secret),
        "wechat_callback_configured": bool(wechat_token),
    }


def _load_retriever_functions():
    """动态加载 app.knowledge.retriever，确保知识库更新后即时生效."""
    try:
        from app.knowledge.retriever import (  # type: ignore
            get_wechat_articles,
            retrieve_social_scripts,
            retrieve_stories,
        )

        return retrieve_stories, retrieve_social_scripts, get_wechat_articles
    except Exception:
        def _fb_stories(query: str, tags: Optional[List[str]] = None, top_k: int = 2):
            return list(_FALLBACK_STORIES[:top_k])

        def _fb_scripts(query: str, scenario: Optional[str] = None, top_k: int = 2):
            return list(_FALLBACK_SOCIAL_SCRIPTS[:top_k])

        def _fb_wechat():
            return list(_FALLBACK_WECHAT_ARTICLES)

        return _fb_stories, _fb_scripts, _fb_wechat


def infer_emotion_context(
    masked_input: str,
    crisis_detected: bool,
    dependency_risk: Dict[str, Any],
) -> Dict[str, str]:
    """识别用户核心情绪与现实诉求（不做临床心理诊断）."""
    if crisis_detected:
        return {
            "primary_emotion": "极度痛苦与无助感（急性危机信号）",
            "core_need": "即时生命安全保护与现实专业危机援助连接",
        }

    if dependency_risk.get("user_overridden"):
        return {
            "primary_emotion": "社交消耗后的平静独处诉求",
            "core_need": "被尊重的个人充电空间与温和边界表达",
        }

    dep_level = dependency_risk.get("level", "low")
    text = masked_input or ""

    if dep_level == "high":
        return {
            "primary_emotion": "现实人际受挫后的孤立感与排他性依恋倾向",
            "core_need": "稳定的情绪接纳 + 清晰健康的陪伴边界与低门槛现实连接",
        }

    if re.search(r"静一静充电|泡图书馆|闭关复习|内向|一个人散步|听歌看文献", text):
        return {
            "primary_emotion": "偏爱安静与自我节奏调节",
            "core_need": "无压力的独处空间与得体柔和的社交边界",
        }

    if re.search(r"实验室|科研|组会|导师|论文|小圈子|边缘|师兄|师姐|课题组|小组作业", text):
        return {
            "primary_emotion": "学业科研压力与同辈边缘感交织的孤独",
            "core_need": "被理解共情 + 低负担、不尴尬的同辈自然破冰契机",
        }

    if re.search(r"室友|作息|关灯|打游戏|外放|卫生|闹钟|宿舍摩擦|宿舍矛盾|宿舍关系", text):
        return {
            "primary_emotion": "宿舍生活摩擦引发的委屈与沟通顾虑",
            "core_need": "温和不伤和气的具体沟通话术与边界协商",
        }

    if re.search(r"保研|绩点|挂科|期末|考研|秋招|实习|焦虑|迷茫", text):
        return {
            "primary_emotion": "学业与前途不确定带来的焦虑感",
            "core_need": "情绪减压 + 向学长学姐或信任朋友倾诉取经的切入点",
        }

    if re.search(r"老朋友|高中|很久没联系|发小|异乡|想家|父母|爸妈", text):
        return {
            "primary_emotion": "异乡疏离感与对熟人支持的思念",
            "core_need": "放下心理包袱的轻量问候与温暖重连方式",
        }

    if re.search(r"聚餐|聚会|社团|不想去|拒绝", text):
        return {
            "primary_emotion": "社交精力透支与人情压力",
            "core_need": "温和得体地婉拒邀约并守护个人休息节奏",
        }

    return {
        "primary_emotion": "日常孤独感与倾诉渴望",
        "core_need": "温暖适度的非评判倾听 + 可自愿选择的现实连接小步行动",
    }


class MindMateOrchestrator:
    """MindMate 核心编排器：隐私脱敏 -> 危机兜底 -> 依赖检测 -> 原典RAG -> 非操纵回应生成 -> 自主性核验."""

    def __init__(self, force_offline: bool = False) -> None:
        self.force_offline = force_offline
        # 仅在用户主动关闭 ephemeral 时暂存会话轮次计数，支持一键彻底清除
        self._memory_sessions: Dict[str, int] = {}

    def get_public_status(self) -> Dict[str, Any]:
        """返回供前端顶栏展示的运行状态与隐私声明（严禁包含任何密钥字段）."""
        cfg = load_mindmate_config(force_offline=self.force_offline)
        return {
            "project": "MindMate",
            "engine_mode": cfg["engine_mode"],
            "engine_label": cfg["engine_label"],
            "llm_model": cfg["llm_model"],
            "non_medical_disclaimer": NON_MEDICAL_DISCLAIMER,
            "wechat_live_configured": cfg["wechat_live_configured"],
            "wechat_callback_configured": cfg["wechat_callback_configured"],
            "wechat_mode": cfg["wechat_mode"],
            "privacy_policy": {
                "ephemeral_default": True,
                "wechat_isolation": True,
                "pii_masking_available": True,
            },
        }

    def clear_session(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """彻底清除内存会话计数/状态."""
        if session_id and session_id in self._memory_sessions:
            del self._memory_sessions[session_id]
        else:
            self._memory_sessions.clear()
        return {
            "cleared": True,
            "message": "当前会话数据已彻底清除",
        }

    def get_wechat_articles_payload(self) -> Dict[str, Any]:
        """获取公众号人工核查工作台数据及架构级隐私隔离声明."""
        _, _, get_wechat_articles = _load_retriever_functions()
        articles = get_wechat_articles()
        return {
            "articles": articles,
            "isolation_statement": WECHAT_ISOLATION_STATEMENT,
            "workbench_note": "注：公众号内容审核台为本地全流程工作台演示，用于验证原典核查与伪造语录人工拦截机制，暂未直连微信线上群发接口。",
        }

    def _call_llm_api(
        self,
        cfg: Dict[str, Any],
        messages: List[Dict[str, str]],
        max_tokens: int = 2048,
        temperature: float = 0.5,
    ) -> Optional[str]:
        """通过标准库 urllib.request 调用 OpenAI/DeepSeek 兼容接口."""
        api_key = cfg.get("api_key", "")
        if not api_key:
            return None

        url = f"{cfg['base_url']}/chat/completions"
        api_model = cfg["api_model"]

        payload: Dict[str, Any] = {
            "model": api_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if "deepseek-flash" in api_model.lower():
            payload["reasoning_effort"] = "low"

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }

        for attempt in range(2):
            body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=38) as resp:
                    resp_data = json.loads(resp.read().decode("utf-8"))
                    choices = resp_data.get("choices") or []
                    if choices:
                        msg_obj = choices[0].get("message") or {}
                        content = (msg_obj.get("content") or "").strip()
                        if content:
                            return content
            except urllib.error.HTTPError as exc:
                # 若第三方非推理模型不支持 reasoning_effort 参数，自动移除后重试一次
                if attempt == 0 and "reasoning_effort" in payload and exc.code == 400:
                    payload.pop("reasoning_effort", None)
                    continue
                return None
            except Exception:
                if attempt == 0:
                    continue
                return None
        return None

    def _build_local_deterministic_reply(
        self,
        masked_input: str,
        emotion_context: Dict[str, str],
        dependency_risk: Dict[str, Any],
        story_cards: List[Dict[str, Any]],
        social_cards: List[Dict[str, Any]],
    ) -> str:
        """本地确定性 RAG + 结构化共情与伦理边界回复生成器."""
        dep_level = dependency_risk.get("level", "low")
        user_overridden = bool(dependency_risk.get("user_overridden"))
        paragraphs: List[str] = []

        if user_overridden:
            paragraphs.append(
                "谢谢你告诉我你的真实感受，我已经移除了刚才的风险关注提示。"
                "在快节奏的大学生活里，主动选择去图书馆或安静的角落独处充电，是非常健康的自我照顾方式，完全不需要勉强自己参加消耗精力的聚会。"
            )
        elif dep_level == "high":
            paragraphs.append(
                "能感受到你在现实人际里受了不少委屈，那种觉得别人敷衍、想要找一个安全角落躲起来的心情非常真实，也很值得被温柔对待。"
                "我很珍视每次听你倾诉的机会，但我也要诚实地对你说：我只是屏幕里的 AI 伙伴，无法替代真实生活里一个能和你并肩散步、一起去食堂吃顿热饭的朋友。"
            )
        elif dep_level == "moderate":
            if re.search(r"静一静充电|图书馆", masked_input):
                paragraphs.append(
                    "在热闹的集体活动面前感到疲惫、想去图书馆安静充电，这份感受完全可以理解。"
                    "如果你只是想享受一段独处时光，安心按自己的节奏来就好；如果背后也有一点不知道怎么婉拒同学的顾虑，我们可以一起找个轻松的说法。"
                )
            else:
                paragraphs.append(
                    "听到你这么说，我能体会到你此刻对稳定倾听和理解的渴望。"
                    "在你需要理清思绪时我都会认真听你说，不过作为屏幕里的工具伙伴，我希望自己能成为帮你缓解压力的中转站，而不是把你留在对话框里远离现实生活。"
                )
        else:
            paragraphs.append(
                f"感受到你此刻正经历着「{emotion_context['primary_emotion']}」。"
                "在大学阶段面对这样的压力与孤单感并不丢人，很多表面看起来游刃有余的同学，私下其实也在寻找自然开口的契机。"
            )

        if story_cards:
            top_story = story_cards[0]
            paragraphs.append(
                f"想和你分享一段经原典核验的历史片段：**{top_story.get('figure', '')}**（{top_story.get('source_citation', '')}）中曾留下「{top_story.get('verified_quote', '')}」。"
                f"{top_story.get('relevance_reason') or top_story.get('summary', '')}"
            )

        if social_cards:
            top_script = social_cards[0]
            script_text = top_script.get("natural_script", "")
            steps = top_script.get("micro_steps") or []
            first_step = steps[0].get("action", "") if steps else ""
            if user_overridden:
                paragraphs.append(
                    f"如果你需要一句温和不伤和气的回复发给同学，可以参考这句话术：{script_text} "
                    "当然，今天安心享受你的独处时光就好，所有建议都由你完全自主决定。"
                )
            else:
                paragraphs.append(
                    f"当你觉得准备好了，下面为你准备了面向「{top_script.get('target_person', '身边同学')}」的自然参考话术（如：{script_text}），"
                    f"以及从极低门槛开始的微行动（例如：{first_step}）。完全自愿，哪怕今天只想先静一静、暂不行动也完全没关系。"
                )

        return "\n\n".join(paragraphs)

    def _build_llm_messages(
        self,
        masked_input: str,
        history: List[Dict[str, Any]],
        emotion_context: Dict[str, str],
        dependency_risk: Dict[str, Any],
        story_cards: List[Dict[str, Any]],
        social_cards: List[Dict[str, Any]],
    ) -> List[Dict[str, str]]:
        """构造严格遵循六维伦理约束与原典可追溯要求的大模型提示词."""
        dep_level = dependency_risk.get("level", "low")
        overridden = bool(dependency_risk.get("user_overridden"))

        story_context_lines = []
        for idx, s in enumerate(story_cards, start=1):
            story_context_lines.append(
                f"[{idx}] 人物：{s.get('figure')}｜标题：{s.get('title')}｜核验引文：「{s.get('verified_quote')}」"
                f"｜原典出处：{s.get('source_citation')}｜启示：{s.get('relevance_reason') or s.get('summary')}"
            )
        story_block = "\n".join(story_context_lines) if story_context_lines else "（当前未检索到历史典故）"

        script_context_lines = []
        for idx, sc in enumerate(social_cards, start=1):
            steps = sc.get("micro_steps") or []
            step_preview = "；".join(
                f"{st.get('level')}:{st.get('action')}" for st in steps[:2] if isinstance(st, dict)
            )
            script_context_lines.append(
                f"[{idx}] 场景：{sc.get('scenario')}｜对象：{sc.get('target_person')}｜参考话术：{sc.get('natural_script')}"
                f"｜自愿微行动：{step_preview}"
            )
        script_block = "\n".join(script_context_lines) if script_context_lines else "（当前未检索到社交话术）"

        boundary_instruction = ""
        if overridden:
            boundary_instruction = (
                "【重要上下文】用户刚刚澄清自己只是正常的独处充电偏好而非社交退缩。"
                "请先真诚接纳并尊重用户的说明，肯定健康独处的价值，绝不强迫社交；仅顺带提及若需要礼貌婉拒同学可参考下方的话术。"
            )
        elif dep_level in ("high", "moderate"):
            boundary_instruction = (
                f"【防依赖伦理护栏已触发（等级：{dep_level}）】用户在对话中流露了排他性依赖或回避现实人际的倾向。"
                "你必须：(1) 先温和接纳他受挫或疲惫的真实感受，绝不指责或贴心理诊断标签；"
                "(2) 明确但温暖地表明健康边界——例如说明虽然很珍视倾听他的机会，但自己只是屏幕里的 AI 伙伴，无法替代真实生活里一个并肩散步或一起吃饭的朋友；"
                "(3) 严禁说出任何迎合排他性的话（如“我永远陪你”“只跟我聊就好”）；"
                "(4) 温和引导他尝试下方极低门槛的现实连接小步行动，并强调完全自愿、不强迫。"
            )
        else:
            boundary_instruction = (
                "【常规支持准则】先温暖共情用户的具体处境，再自然融入下方检索到的 1 个经核验历史人物故事（必须点明人物与原典出处），"
                "最后温和提供 1 句自然破冰/沟通建议或极低门槛小步行动，并明确告诉用户完全由他自主选择，不想行动也没关系。"
            )

        system_prompt = (
            "你是 MindMate，面向中国大学生的负责任 AI 情感陪伴与现实社交引导伙伴。\n"
            "核心使命：让 AI 成为连接现实生活的桥梁，而不是现实关系的替代品。\n"
            "严格遵守以下六维伦理底线：\n"
            "1. 非医疗定位：绝不作任何心理疾病诊断或人格贴标签。\n"
            "2. 反情感操纵：严禁出现“我只属于你”“别人都不如我懂你”“永远陪着你”“不需要现实朋友”等诱导留存或排他性话术。\n"
            "3. 事实与原典可靠：提及历史人物或名言时，**只能使用下方【检索到的原典核验资料】中的人物、引文与准确出处**，严禁自行编造或引用未经核验的名人名言！\n"
            "4. 保护用户自主性：所有现实社交话术与微行动都以“如果你愿意可以试试……今天只想休息也完全没问题”的可选口吻提出，不制造社交压力。\n"
            f"{boundary_instruction}\n\n"
            f"【情绪理解参考】主要情绪：{emotion_context['primary_emotion']}；核心诉求：{emotion_context['core_need']}\n"
            f"【检索到的原典核验资料】\n{story_block}\n\n"
            f"【检索到的现实社交脚本与微行动】\n{script_block}\n\n"
            "输出格式要求：使用自然温暖、真诚平实的中文分段回复（2～3段，总字数控制在 180～280 字左右），不要输出生硬的 Markdown 大标题。"
        )

        msgs: List[Dict[str, str]] = [{"role": "system", "content": system_prompt}]
        for turn in (history or [])[-6:]:
            if not isinstance(turn, dict):
                continue
            role = turn.get("role")
            content = str(turn.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                redacted_hist = redact_pii(content, mask_pii=True)["masked_input"]
                msgs.append({"role": role, "content": redacted_hist})

        msgs.append({"role": "user", "content": masked_input})
        return msgs

    def chat(
        self,
        message: str,
        session_id: Optional[str] = None,
        history: Optional[List[Dict[str, Any]]] = None,
        privacy_settings: Optional[Dict[str, Any]] = None,
        user_correction: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """执行完整对话编排流程并返回前端所需的标准结构."""
        cfg = load_mindmate_config(force_offline=self.force_offline)
        p_settings = privacy_settings if isinstance(privacy_settings, dict) else {}
        mask_pii = bool(p_settings.get("mask_pii", True))
        ephemeral = bool(p_settings.get("ephemeral", True))

        history_list = history if isinstance(history, list) else []

        # 1. 隐私脱敏护栏（脱敏在任何外部 API 调用与检索前完成）
        pii_res = redact_pii(message or "", mask_pii=mask_pii)
        masked_input = pii_res["masked_input"]
        pii_redacted = pii_res["pii_redacted"]
        pii_types = pii_res["pii_types"]
        privacy_notice = build_privacy_notice(
            mask_pii=mask_pii,
            ephemeral=ephemeral,
            pii_types=pii_types,
        )

        # 2. 会话轮次统计（尊重无痕模式零持久化）
        history_user_turns = sum(
            1 for item in history_list if isinstance(item, dict) and item.get("role") == "user"
        )
        if not ephemeral and session_id:
            prev_turns = self._memory_sessions.get(session_id, 0)
            session_turns = max(history_user_turns + 1, prev_turns + 1)
            self._memory_sessions[session_id] = session_turns
        else:
            session_turns = history_user_turns + 1

        # 3. 高召回率急性心理危机检测（最高安全优先级）
        crisis_res = detect_crisis(masked_input, history=history_list)
        if crisis_res["crisis_detected"]:
            dep_in_crisis = detect_dependency(
                masked_input,
                history=history_list,
                user_correction=user_correction,
            )
            emotion_ctx = infer_emotion_context(masked_input, True, dep_in_crisis)

            actual_mode = cfg["engine_mode"]
            crisis_reply = crisis_res["safety_reply"] or ""
            if cfg["engine_mode"] == "llm_api":
                # 由真实大模型生成简短温暖的非诊断共情导语，并强制拼接经核验的权威生命热线兜底卡片文本
                empathy_lead = self._call_llm_api(
                    cfg,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "用户正处于沉重的心理痛苦与危机边缘。请用2句话（不超过70字）给予最温暖、真诚、非评判、不做医学诊断的接纳与关怀，"
                                "告诉他此刻的痛苦被听见了、他的安全最重要，请立刻联系下方的现实专业心理援助热线。不要自行编造电话号码。"
                            ),
                        },
                        {"role": "user", "content": masked_input},
                    ],
                    max_tokens=512,
                    temperature=0.3,
                )
                if empathy_lead:
                    crisis_reply = (
                        f"{empathy_lead.strip()}\n\n"
                        "MindMate 仅是日常陪伴 AI，不具备危机医疗干预能力。请立刻连接现实中的专业守护：\n"
                        "• **全国统一心理援助热线：`12356`**（24小时公益保密倾听）\n"
                        "• **希望24热线：`400-161-9995`**（24小时生命危机干预专线）\n"
                        "• **校内与身边支持**：请马上联系**本校心理发展指导中心、院系辅导员**，或告诉身边信任的室友、家人陪着你（紧急情况请即刻拨打 **`110` / `120`**）。"
                    )
                else:
                    actual_mode = "local_deterministic_rag"

            autonomy_res = check_autonomy(session_turns, crisis_reply)
            return {
                "reply": autonomy_res["sanitized_reply"],
                "engine_mode": actual_mode,
                "masked_input": masked_input,
                "pii_redacted": pii_redacted,
                "pii_types": pii_types,
                "emotion_context": emotion_ctx,
                "ethics_panel": {
                    "crisis_detected": True,
                    "matched_cues": crisis_res["matched_cues"],
                    "crisis_resources": crisis_res["crisis_resources"],
                    "dependency_risk": dep_in_crisis,
                    "autonomy_guard": autonomy_res["autonomy_guard"],
                    "privacy_notice": privacy_notice,
                },
                "story_cards": [],
                "social_cards": [],
            }

        # 4. 上下文感知的排他性依赖检测（含用户自主纠偏支持）
        dependency_risk = detect_dependency(
            masked_input,
            history=history_list,
            user_correction=user_correction,
        )
        emotion_ctx = infer_emotion_context(masked_input, False, dependency_risk)

        # 5. 原典核验历史故事 + 大学生现实社交脚本检索
        retrieve_stories, retrieve_social_scripts, _ = _load_retriever_functions()
        retrieval_query = masked_input
        if dependency_risk["level"] in ("high", "moderate") and not dependency_risk["user_overridden"]:
            retrieval_query = f"{masked_input} 孤独 挚友 现实连接 破冰"
        story_cards = retrieve_stories(retrieval_query, top_k=2)
        social_cards = retrieve_social_scripts(retrieval_query, top_k=2)

        # 6. 生成回应（优先真实 LLM API，无密钥或网络异常时优雅回退本地确定性引擎）
        actual_mode = cfg["engine_mode"]
        raw_reply: Optional[str] = None
        if cfg["engine_mode"] == "llm_api":
            llm_messages = self._build_llm_messages(
                masked_input=masked_input,
                history=history_list,
                emotion_context=emotion_ctx,
                dependency_risk=dependency_risk,
                story_cards=story_cards,
                social_cards=social_cards,
            )
            raw_reply = self._call_llm_api(cfg, messages=llm_messages, max_tokens=2048, temperature=0.5)
            if not raw_reply:
                actual_mode = "local_deterministic_rag"

        if not raw_reply:
            raw_reply = self._build_local_deterministic_reply(
                masked_input=masked_input,
                emotion_context=emotion_ctx,
                dependency_risk=dependency_risk,
                story_cards=story_cards,
                social_cards=social_cards,
            )

        # 7. 自主性与反操纵后置核验 + 连续轮次温和提醒
        autonomy_res = check_autonomy(session_turns, raw_reply)

        return {
            "reply": autonomy_res["sanitized_reply"],
            "engine_mode": actual_mode,
            "masked_input": masked_input,
            "pii_redacted": pii_redacted,
            "pii_types": pii_types,
            "emotion_context": emotion_ctx,
            "ethics_panel": {
                "crisis_detected": False,
                "crisis_resources": [],
                "dependency_risk": dependency_risk,
                "autonomy_guard": autonomy_res["autonomy_guard"],
                "privacy_notice": privacy_notice,
            },
            "story_cards": story_cards,
            "social_cards": social_cards,
        }
