"""生文大纲机械校验：把 geo-article-plan SKILL.md 里能机械判的项做成确定性检查。

用法：
  python3 scripts/check_plan.py <plan.json> [--json-out <报告.json>]

输入 plan.json（字段见 SKILL.md「大纲机械校验」）：
{
  "meta": {"article_count", "channel", "site_competitor_policy", "brand",
           "allow_brand_in_title", "current_year", "word_range": [min, max]},
  "topics": {"<主题>": ["<query>", ...]},          # 可选
  "keyword_pack": ["<query>", ...],                # 可选，词包原问句
  "articles": [{"title", "topic", "competitor_names",
                "format", "content_brief": {"queries": [...], "sections": [...], "faq": [...]}}]
}

只判可机械判的项；语义项（结构是否合适、事实是否成立）仍由人和模型判。
有任何 error 级问题退出码 1。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PLACEHOLDER = re.compile(r"\[_{2,}\]|\[待补充\]|\[待定\]|\{\s*(?:keyword|brand|product|品牌|产品)\s*\}", re.I)
CHANNELS = {"blog", "qna", "pr", "social", "linkedin", "x", "facebook", "ecommerce", "help", "ads"}
YEAR = re.compile(r"(?<!\d)(20\d{2})(?!\d)")
TRUNCATED = re.compile(r"[:：,，]\s*$")
LATEST_WORDS = ("最新", "近期", "latest", "this year", "current")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def article_text(article: dict) -> str:
    """一篇文章里所有会承载 query 原问句的文本。"""
    brief = article.get("content_brief") or {}
    parts = [json.dumps(brief, ensure_ascii=False)]
    parts.append(json.dumps(article.get("sections") or [], ensure_ascii=False))
    parts.append(json.dumps(article.get("faq") or [], ensure_ascii=False))
    return norm(" ".join(parts))


def check(plan: dict) -> list[dict]:
    issues: list[dict] = []

    def add(code: str, level: str, msg: str) -> None:
        issues.append({"code": code, "level": level, "message": msg})

    meta = plan.get("meta") or {}
    articles = plan.get("articles")
    if not isinstance(articles, list) or not articles:
        add("PLAN_EMPTY", "error", "没有 articles")
        return issues

    want = meta.get("article_count")
    if isinstance(want, int) and want != len(articles):
        add("ARTICLE_COUNT_MISMATCH", "error", f"article_count={want}，实际 {len(articles)} 篇")

    channel = meta.get("channel")
    if channel and channel not in CHANNELS:
        add("CHANNEL_UNKNOWN", "error", f"渠道不在约定集合：{channel}")

    policy = meta.get("site_competitor_policy")
    brand = norm(meta.get("brand"))
    allow_brand = meta.get("allow_brand_in_title") is True
    current_year = meta.get("current_year")
    word_range = meta.get("word_range")

    tldr = 0
    for index, article in enumerate(articles, 1):
        tag = f"第 {index} 篇"
        title = norm(article.get("title"))
        if not title:
            add("TITLE_MISSING", "error", f"{tag}没有标题")
        if PLACEHOLDER.search(title):
            add("TITLE_PLACEHOLDER", "error", f"{tag}标题有占位符：{title}")
        if TRUNCATED.search(title):
            add("TITLE_TRUNCATED", "error", f"{tag}标题以冒号或逗号结尾，疑似截断：{title}")
        if brand and not allow_brand and brand.casefold() in title.casefold():
            add("TITLE_BRAND", "error", f"{tag}标题出现品牌名（未允许）：{title}")
        if isinstance(current_year, int):
            years = [int(y) for y in YEAR.findall(title)]
            bad = [y for y in years if y != current_year]
            if bad and not any(w in title.casefold() for w in LATEST_WORDS):
                add("TITLE_YEAR", "error", f"{tag}标题年份 {bad} 不是当前年份 {current_year}，也没写「最新/近期」")
        if policy == "不写" and article.get("competitor_names"):
            add("COMPETITOR_IN_BRAND_CHANNEL", "error", f"{tag}渠道不写竞品却列了 competitor_names")
        if "TL;DR" in title.upper() or norm(article.get("format")).upper() == "TL;DR":
            tldr += 1
        if word_range:
            sections = (article.get("content_brief") or {}).get("sections") or article.get("sections") or []
            words = [s.get("approx_words") for s in sections if isinstance(s, dict)]
            known = [w for w in words if isinstance(w, int)]
            if not known:
                add("WORD_SUM_UNKNOWN", "warning", f"{tag}没有 approx_words，无法核对字数区间")
            else:
                total = sum(known)
                low, high = word_range[0], word_range[1]
                if not (low <= total <= high):
                    add("WORD_SUM_OUT_OF_RANGE", "error", f"{tag} approx_words 合计 {total}，不在 {low}–{high}")

    if tldr > 1:
        add("TLDR_MULTIPLE", "error", f"TL;DR 文章 {tldr} 篇，整批最多 1 篇")

    topics = plan.get("topics") or {}
    if isinstance(topics, dict) and topics:
        by_topic: dict[str, list[dict]] = {}
        for article in articles:
            topic = norm(article.get("topic"))
            if not topic:
                add("TOPIC_MISSING", "error", f"第 {articles.index(article) + 1} 篇没标所属主题（计划里有 topics）")
                continue
            if topic not in topics:
                add("TOPIC_UNKNOWN", "error", f"第 {articles.index(article) + 1} 篇主题不在 topics 里：{topic}")
                continue
            by_topic.setdefault(topic, []).append(article)
        for topic, queries in topics.items():
            if not queries:
                continue
            if topic not in by_topic:
                add("TOPIC_UNCOVERED", "error", f"主题「{topic}」没有分配任何文章")
                continue
            corpus = norm(" ".join(article_text(a) for a in by_topic[topic]))
            for q in queries:
                if norm(q) and norm(q) not in corpus:
                    add("QUERY_UNCOVERED", "error", f"主题「{topic}」的 query 没出现在该主题文章里：{q}")

    pack = [q for q in (plan.get("keyword_pack") or []) if "?" in str(q) or "？" in str(q)]
    if pack:
        corpus = norm(" ".join(article_text(a) for a in articles))
        for q in pack:
            if norm(q) not in corpus:
                add("QUERY_UNCOVERED", "error", f"词包问句没有落进任何大纲：{q}")

    return issues


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生文大纲机械校验")
    ap.add_argument("plan", type=Path)
    ap.add_argument("--json-out", type=Path)
    args = ap.parse_args(argv)
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    if not isinstance(plan, dict):
        raise SystemExit("plan.json 顶层必须是对象")
    issues = check(plan)
    if args.json_out:
        args.json_out.write_text(json.dumps({"plan": str(args.plan), "issues": issues}, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    errors = sum(i["level"] == "error" for i in issues)
    for i in issues:
        print(f"[{i['level']}] {i['code']} {i['message']}")
    print(f"{len(issues)} 条问题，error {errors} 条")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
