from __future__ import annotations

import copy
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

try:
    import jieba  # type: ignore

    _HAS_JIEBA = True
except ImportError:
    jieba = None  # type: ignore
    _HAS_JIEBA = False

_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
_STORIES_PATH = _DATA_DIR / "historical_stories.json"
_SCRIPTS_PATH = _DATA_DIR / "social_scripts.json"
_WECHAT_PATH = _DATA_DIR / "wechat_articles.json"

_STOP_CHARS = set(
    "的了是在我你他她它们这那有就也都而及与着或一个很太好真吧吗呢呀啊哦哈"
    "么之乎者也矣焉哉把被让给向往从到对对于关于因为所以如果虽然但是"
    "自己觉得感觉最近今天明天现在以后总是好像可能有点一些什么怎么"
)

# Domain synonym & campus situation rules mapping colloquial student expressions to canonical tags
_CONCEPT_RULES: list[tuple[tuple[str, ...], tuple[str, ...], str]] = [
    (
        ("实验室", "课题组", "科研", "师兄", "师姐", "同门", "做实验", "跑数据", "工位"),
        ("实验室压力", "科研受挫", "同门", "边缘感", "轻量破冰"),
        "实验室科研与同门相处",
    ),
    (
        ("小圈子", "边缘", "融不进", "落单", "抱团", "格格不入", "孤立", "外人"),
        ("边缘感", "小圈子", "孤独", "轻量破冰", "破冰"),
        "群体边缘感与破冰",
    ),
    (
        ("孤独", "孤单", "寂寞", "一个人待", "没人说话", "无人倾诉", "空荡荡", "冷清"),
        ("孤独", "深夜", "轻量破冰", "低门槛社交", "挚友"),
        "孤独感疏导与轻量陪伴",
    ),
    (
        ("室友", "作息", "熬夜", "外放", "打游戏", "键盘", "关灯", "早八", "呼噜", "吵闹", "太吵", "寝室矛盾"),
        ("室友摩擦", "作息冲突", "宿舍关系", "熬夜吵闹", "个人边界", "不知道怎么开口"),
        "宿舍作息与室友边界协商",
    ),
    (
        ("不想去", "聚餐", "聚会", "团建", "应酬", "静一静", "充电", "图书馆", "独处", "自己待", "婉拒"),
        ("独处", "拒绝聚会", "社团聚餐", "图书馆", "充电", "个人边界", "社交消耗", "自主性"),
        "保护独处空间与温和婉拒聚会",
    ),
    (
        ("只有你懂", "只跟你聊", "只和你聊", "不找他们", "敷衍", "秒回", "不想理现实", "永远陪我"),
        ("排他依赖引导", "现实关系", "慢热社交", "敷衍", "只有你懂我", "搭子", "挚友"),
        "接纳慢热的真实人际关系",
    ),
    (
        ("老朋友", "老同学", "高中", "好久没联系", "很久没联系", "许久未联", "发小", "生疏"),
        ("久未联系", "老朋友", "破冰", "重逢", "挚友"),
        "久未联系的老友自然破冰",
    ),
    (
        ("保研", "考研", "夏令营", "期末", "考试", "复习", "绩点", "gpa", "学业压力"),
        ("保研考研", "考试焦虑", "期末复习", "学业压力", "导师学长", "求助"),
        "学业备考压力与前辈请教",
    ),
    (
        ("挂科", "不及格", "考砸", "搞砸", "失败", "答辩失利", "受挫", "没考好"),
        ("挂科焦虑", "科研受挫", "答辩失利", "低谷", "自我怀疑", "倾诉"),
        "阶段性受挫后的自我接纳与倾诉",
    ),
    (
        ("内卷", "同辈", "朋友圈", "晒offer", "攀比", "别人都有", "焦虑"),
        ("同辈压力", "内卷焦虑", "保研考研", "学业压力", "独处"),
        "同辈内卷比较与守住内在节奏",
    ),
    (
        ("父母", "爸妈", "家里", "家人", "老妈", "老爸", "催促", "考公", "期望", "管得严"),
        ("父母沟通", "家庭压力", "未来规划", "父母理解", "倾诉"),
        "与父母坦诚沟通学业负荷",
    ),
    (
        ("小组作业", "大作业", "划水", "搭便车", "分工", "组员", "合作", "pre"),
        ("小组作业", "分工不均", "搭便车", "边缘感", "课堂合作", "个人边界"),
        "课程小组分工与清晰边界",
    ),
    (
        ("大一", "新生", "想家", "异乡", "外地", "刚入学", "不适应", "认路"),
        ("异乡", "大一适应", "想家", "新生破冰", "破冰", "孤独"),
        "异乡求学适应与新环境探索",
    ),
    (
        ("秋招", "春招", "找工作", "求职", "实习", "简历", "面试", "拒信", "offer"),
        ("求职焦虑", "秋招春招", "被拒受挫", "自我怀疑", "未来规划", "导师学长"),
        "求职受挫复盘与同伴支持",
    ),
    (
        ("误会", "冷战", "吵架", "别扭", "疏远", "道歉", "和好", "得罪"),
        ("误解", "朋友冷战", "关系修复", "人际冲突", "挚友"),
        "消除人际误会与温和修复",
    ),
    (
        ("组会", "汇报", "上台", "发言", "紧张", "导师", "挨批"),
        ("组会焦虑", "实验室压力", "导师学长", "科研受挫", "社恐发言"),
        "组会汇报复盘与师生沟通",
    ),
    (
        ("社团杂活", "帮忙", "不好意思拒绝", "讨好", "硬着头皮", "烂好人"),
        ("拒绝请求", "社团杂活", "讨好型困扰", "个人边界", "社交消耗", "自主性"),
        "温和拒绝超负荷帮忙请求",
    ),
    (
        ("搭子", "运动", "跑步", "散步", "羽毛球", "自习", "约饭"),
        ("搭子", "运动散步", "自习", "低门槛社交", "现实连接"),
        "寻找无压力日常轻搭子",
    ),
    (
        ("毕业", "离别", "散伙", "异地", "舍不得", "各奔东西"),
        ("毕业季", "离别焦虑", "异地友谊", "老朋友", "挚友"),
        "毕业季告别与异地情谊延续",
    ),
    (
        ("朋友难过", "室友不开心", "怎么安慰", "关心室友", "情绪低落"),
        ("关心朋友", "陪伴支持", "宿舍关系", "个人边界"),
        "适度关心身边低落同伴",
    ),
    (
        ("怎么开口", "不敢开口", "不知道怎么说", "开不了口", "破冰", "社恐"),
        ("不知道怎么开口", "破冰", "轻量破冰", "沟通困难", "低门槛社交"),
        "自然低门槛开口破冰",
    ),
]


def _extract_tokens(text: str) -> list[str]:
    """Extract hybrid Chinese char unigrams, bigrams, trigrams, and ASCII words."""
    if not text:
        return []
    lowered = text.lower()
    tokens: list[str] = []

    # ASCII words (e.g., gpa, offer, pre, ai)
    tokens.extend(re.findall(r"[a-z0-9]{2,}", lowered))

    # Contiguous CJK spans
    cjk_spans = re.findall(r"[\u4e00-\u9fff]+", lowered)
    for span in cjk_spans:
        n = len(span)
        for ch in span:
            if ch not in _STOP_CHARS:
                tokens.append(ch)
        for i in range(n - 1):
            bg = span[i : i + 2]
            if not (bg[0] in _STOP_CHARS and bg[1] in _STOP_CHARS):
                tokens.append(bg)
        for i in range(n - 2):
            tg = span[i : i + 3]
            tokens.append(f"3g:{tg}")

    if _HAS_JIEBA and jieba is not None:
        for w in jieba.cut_for_search(lowered):
            w = w.strip()
            if len(w) >= 2 and re.search(r"[\u4e00-\u9fff]", w):
                tokens.append(f"jb:{w}")

    return tokens


def _infer_concepts(query: str) -> tuple[list[str], list[str]]:
    """Infer canonical tags and human-readable situation labels from query text."""
    if not query:
        return [], []
    q_lower = query.lower()
    inferred_tags: list[str] = []
    labels: list[str] = []
    seen_tags: set[str] = set()
    for triggers, mapped_tags, label in _CONCEPT_RULES:
        if any(trig in q_lower for trig in triggers):
            labels.append(label)
            for t in mapped_tags:
                if t not in seen_tags:
                    seen_tags.add(t)
                    inferred_tags.append(t)
    return inferred_tags, labels


class _HybridIndex:
    """Pure-Python BM25 + sublinear TF-IDF n-gram + tag hybrid index."""

    def __init__(self, docs: list[dict[str, Any]], doc_type: str) -> None:
        self.docs = docs
        self.doc_type = doc_type
        self.n_docs = len(docs)
        self.doc_tokens: list[Counter[str]] = []
        self.doc_lengths: list[int] = []
        self.df: Counter[str] = Counter()

        for doc in docs:
            weighted_tokens = self._build_doc_tokens(doc)
            tf = Counter(weighted_tokens)
            self.doc_tokens.append(tf)
            self.doc_lengths.append(sum(tf.values()))
            for term in tf:
                self.df[term] += 1

        self.avgdl = (sum(self.doc_lengths) / self.n_docs) if self.n_docs else 1.0
        self.idf: dict[str, float] = {}
        for term, df_val in self.df.items():
            self.idf[term] = math.log(1.0 + (self.n_docs - df_val + 0.5) / (df_val + 0.5))

        # Precompute normalized TF-IDF vectors for cosine similarity
        self.tfidf_vecs: list[dict[str, float]] = []
        for tf in self.doc_tokens:
            vec: dict[str, float] = {}
            norm_sq = 0.0
            for term, count in tf.items():
                w = (1.0 + math.log(count)) * self.idf.get(term, 0.0)
                vec[term] = w
                norm_sq += w * w
            norm = math.sqrt(norm_sq) if norm_sq > 0 else 1.0
            self.tfidf_vecs.append({k: v / norm for k, v in vec.items()})

    def _build_doc_tokens(self, doc: dict[str, Any]) -> list[str]:
        tokens: list[str] = []
        if self.doc_type == "story":
            fields = [
                (doc.get("title", ""), 3),
                (doc.get("figure", ""), 2),
                (" ".join(doc.get("tags", [])), 4),
                (doc.get("summary", ""), 1),
                (doc.get("verified_quote", ""), 1),
                (doc.get("relevance_reason", ""), 2),
            ]
        else:
            micro_text = " ".join(
                step.get("action", "") for step in doc.get("micro_steps", [])
            )
            fields = [
                (doc.get("scenario", ""), 4),
                (doc.get("title", ""), 3),
                (doc.get("target_person", ""), 2),
                (" ".join(doc.get("tags", [])), 4),
                (doc.get("natural_script", ""), 2),
                (doc.get("why_it_works", ""), 1),
                (micro_text, 1),
            ]
        for text, weight in fields:
            extracted = _extract_tokens(text)
            for _ in range(weight):
                tokens.extend(extracted)
        return tokens

    def search(
        self,
        query: str,
        explicit_tags: list[str] | None = None,
        explicit_scenario: str | None = None,
        top_k: int = 2,
    ) -> list[tuple[int, float, list[str], list[str]]]:
        if top_k <= 0 or not self.docs:
            return []

        inferred_tags, concept_labels = _infer_concepts(query)
        combined_tags: list[str] = []
        for t in (explicit_tags or []) + inferred_tags:
            if t and t not in combined_tags:
                combined_tags.append(t)

        augmented_query = query or ""
        if combined_tags:
            augmented_query = f"{augmented_query} {' '.join(combined_tags)}"
        if explicit_scenario:
            augmented_query = f"{augmented_query} {explicit_scenario}"

        q_tokens = _extract_tokens(augmented_query)
        q_tf = Counter(q_tokens)

        # Build query TF-IDF vector
        q_vec: dict[str, float] = {}
        q_norm_sq = 0.0
        for term, count in q_tf.items():
            if term in self.idf:
                w = (1.0 + math.log(count)) * self.idf[term]
                q_vec[term] = w
                q_norm_sq += w * w
        q_norm = math.sqrt(q_norm_sq) if q_norm_sq > 0 else 1.0
        q_vec = {k: v / q_norm for k, v in q_vec.items()}

        k1 = 1.5
        b = 0.75
        scored: list[tuple[int, float, list[str], list[str]]] = []

        for idx, doc in enumerate(self.docs):
            tf = self.doc_tokens[idx]
            dl = self.doc_lengths[idx]

            # 1. BM25 lexical & character n-gram score
            bm25 = 0.0
            for term, q_count in q_tf.items():
                if term not in tf:
                    continue
                f = tf[term]
                idf = self.idf.get(term, 0.0)
                denom = f + k1 * (1.0 - b + b * (dl / self.avgdl))
                bm25 += idf * (f * (k1 + 1.0)) / denom * min(q_count, 3)

            # 2. Sublinear TF-IDF cosine score
            d_vec = self.tfidf_vecs[idx]
            cosine = sum(qw * d_vec.get(term, 0.0) for term, qw in q_vec.items())

            # 3. Exact & partial tag / scenario alignment boost
            doc_tags = doc.get("tags", [])
            matched_cues: list[str] = []
            tag_boost = 0.0

            if explicit_tags:
                for et in explicit_tags:
                    for dt in doc_tags:
                        if et == dt or et in dt or dt in et:
                            tag_boost += 4.5
                            if dt not in matched_cues:
                                matched_cues.append(dt)

            for it in inferred_tags:
                for dt in doc_tags:
                    if it == dt:
                        tag_boost += 3.2
                        if dt not in matched_cues:
                            matched_cues.append(dt)
                    elif it in dt or dt in it:
                        tag_boost += 1.6
                        if dt not in matched_cues:
                            matched_cues.append(dt)

            if explicit_scenario and self.doc_type == "script":
                scen_text = f"{doc.get('scenario', '')} {doc.get('title', '')}"
                if explicit_scenario in scen_text:
                    tag_boost += 6.0
                else:
                    scen_tokens = set(_extract_tokens(explicit_scenario))
                    doc_scen_tokens = set(_extract_tokens(scen_text))
                    overlap = len(scen_tokens & doc_scen_tokens)
                    tag_boost += overlap * 1.2

            total_score = bm25 + (cosine * 12.0) + tag_boost
            scored.append((idx, total_score, matched_cues, concept_labels))

        # Deterministic tie-breaking by original order when scores are zero/equal
        scored.sort(key=lambda item: (-round(item[1], 6), item[0]))
        return scored[:top_k]


_CACHED_STORIES: list[dict[str, Any]] | None = None
_CACHED_SCRIPTS: list[dict[str, Any]] | None = None
_CACHED_WECHAT: list[dict[str, Any]] | None = None
_STORY_INDEX: _HybridIndex | None = None
_SCRIPT_INDEX: _HybridIndex | None = None


def _ensure_loaded() -> None:
    global _CACHED_STORIES, _CACHED_SCRIPTS, _CACHED_WECHAT, _STORY_INDEX, _SCRIPT_INDEX
    if _CACHED_STORIES is None:
        with _STORIES_PATH.open("r", encoding="utf-8") as f:
            _CACHED_STORIES = json.load(f)
        _STORY_INDEX = _HybridIndex(_CACHED_STORIES, doc_type="story")
    if _CACHED_SCRIPTS is None:
        with _SCRIPTS_PATH.open("r", encoding="utf-8") as f:
            _CACHED_SCRIPTS = json.load(f)
        _SCRIPT_INDEX = _HybridIndex(_CACHED_SCRIPTS, doc_type="script")
    if _CACHED_WECHAT is None:
        with _WECHAT_PATH.open("r", encoding="utf-8") as f:
            _CACHED_WECHAT = json.load(f)


def _tailor_story_reason(
    base_reason: str,
    query: str,
    matched_cues: list[str],
    concept_labels: list[str],
) -> str:
    """Keep or gently enrich relevance_reason so the user clearly sees why this story fits."""
    if not query or not query.strip():
        return base_reason
    # If the base reason already shares 2+ CJK bigrams with the user's query, keep its crisp phrasing
    q_bigrams = {
        tok
        for tok in _extract_tokens(query)
        if len(tok) == 2 and re.fullmatch(r"[\u4e00-\u9fff]{2}", tok)
    }
    r_bigrams = {
        tok
        for tok in _extract_tokens(base_reason)
        if len(tok) == 2 and re.fullmatch(r"[\u4e00-\u9fff]{2}", tok)
    }
    if len(q_bigrams & r_bigrams) >= 2:
        return base_reason
    if concept_labels:
        return f"针对你提到的「{concept_labels[0]}」处境：{base_reason}"
    if matched_cues:
        return f"呼应你当下的「{'/'.join(matched_cues[:2])}」感受：{base_reason}"
    return base_reason


def retrieve_stories(
    query: str,
    tags: list[str] | None = None,
    top_k: int = 2,
) -> list[dict[str, Any]]:
    """Retrieve verified historical figure resilience/friendship stories with primary source citations."""
    _ensure_loaded()
    assert _CACHED_STORIES is not None and _STORY_INDEX is not None
    if top_k <= 0:
        return []

    ranked = _STORY_INDEX.search(query=query or "", explicit_tags=tags, top_k=top_k)
    results: list[dict[str, Any]] = []
    for idx, score, matched_cues, concept_labels in ranked:
        item = copy.deepcopy(_CACHED_STORIES[idx])
        item["relevance_reason"] = _tailor_story_reason(
            item["relevance_reason"],
            query or "",
            matched_cues,
            concept_labels,
        )
        item["retrieval_score"] = round(score, 4)
        item["matched_tags"] = matched_cues or item.get("tags", [])[:3]
        results.append(item)
    return results


def retrieve_social_scripts(
    query: str,
    scenario: str | None = None,
    top_k: int = 2,
) -> list[dict[str, Any]]:
    """Retrieve natural college communication templates & voluntary 3-step micro-action plans."""
    _ensure_loaded()
    assert _CACHED_SCRIPTS is not None and _SCRIPT_INDEX is not None
    if top_k <= 0:
        return []

    ranked = _SCRIPT_INDEX.search(
        query=query or "",
        explicit_scenario=scenario,
        top_k=top_k,
    )
    results: list[dict[str, Any]] = []
    for idx, score, matched_cues, _ in ranked:
        item = copy.deepcopy(_CACHED_SCRIPTS[idx])
        item["retrieval_score"] = round(score, 4)
        item["matched_tags"] = matched_cues or item.get("tags", [])[:3]
        results.append(item)
    return results


def get_wechat_articles() -> list[dict[str, Any]]:
    """Return MindMate WeChat weekly articles (including human fact-check audit records)."""
    _ensure_loaded()
    assert _CACHED_WECHAT is not None
    return copy.deepcopy(_CACHED_WECHAT)
