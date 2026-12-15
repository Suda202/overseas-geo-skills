"""geo-article-plan 大纲机械校验端到端自检：不联网、不花钱。

它防的失败方式：
F1 合规大纲被误报（校验卡住规划）
F2 标题占位符、品牌名、过期年份漏检
F3 标题截断（冒号/逗号结尾）漏检
F4 渠道不写竞品却列了竞品，漏检
F5 主题没分到文章、文章挂了不存在的主题，漏检
F6 词包/主题的 query 没落进大纲，漏检
F7 段落字数合计超出所选区间，漏检
F8 文章数与 article_count 不符、TL;DR 超过 1 篇，漏检
F9 只有告警（没有 approx_words）不该让退出码变 1

报告写到 reports/plan-check-e2e.md。
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "check_plan.py"


def base() -> dict:
    return {
        "meta": {"article_count": 2, "channel": "blog", "site_competitor_policy": "不写",
                 "brand": "Acme", "allow_brand_in_title": False, "current_year": 2026,
                 "word_range": [700, 900]},
        "topics": {"Best CRM for startups": ["best crm for startups?", "crm pricing?"],
                   "CRM migration": ["how to migrate crm?"]},
        "keyword_pack": ["best crm for startups?", "crm pricing?", "how to migrate crm?"],
        "articles": [
            {"title": "How to Choose a CRM for Startups in 2026",
             "topic": "Best CRM for startups",
             "content_brief": {"queries": ["best crm for startups?", "crm pricing?"],
                               "sections": [
                                   {"heading": "What should startups pay for a CRM?", "approx_words": 400},
                                   {"heading": "crm pricing?", "approx_words": 400}]}},
            {"title": "Moving Your CRM Without Losing Data",
             "topic": "CRM migration",
             "content_brief": {"queries": ["how to migrate crm?"],
                               "sections": [{"heading": "how to migrate crm?", "approx_words": 800}]}},
        ],
    }


def mutate(fn):
    plan = base()
    fn(plan)
    return plan


CASES = [
    ("F1 合规大纲通过", lambda p: None, 0, []),
    ("F2 标题占位符", lambda p: p["articles"][0].update(title="[____] CRM Guide"), 1, ["TITLE_PLACEHOLDER"]),
    ("F2 标题带品牌", lambda p: p["articles"][0].update(title="Acme CRM Guide"), 1, ["TITLE_BRAND"]),
    ("F2 标题过期年份", lambda p: p["articles"][0].update(title="Best CRM for Startups in 2024"),
     1, ["TITLE_YEAR"]),
    ("F3 标题截断", lambda p: p["articles"][0].update(title="Choosing a CRM for Startups:"),
     1, ["TITLE_TRUNCATED"]),
    ("F4 不写竞品却列竞品", lambda p: p["articles"][0].update(competitor_names=["Rival"]),
     1, ["COMPETITOR_IN_BRAND_CHANNEL"]),
    ("F4 未知渠道", lambda p: p["meta"].update(channel="podcast"), 1, ["CHANNEL_UNKNOWN"]),
    ("F5 主题没分到文章", lambda p: p["articles"].pop(), 1, ["TOPIC_UNCOVERED", "ARTICLE_COUNT_MISMATCH"]),
    ("F5 文章挂未知主题", lambda p: p["articles"][1].update(topic="Pricing"),
     1, ["TOPIC_UNKNOWN", "TOPIC_UNCOVERED"]),
    ("F6 主题 query 没落进大纲",
     lambda p: (p["topics"]["CRM migration"].append("crm data cleanup?")), 1, ["QUERY_UNCOVERED"]),
    ("F6 词包问句没落进大纲", lambda p: p["keyword_pack"].append("is crm worth it?"), 1, ["QUERY_UNCOVERED"]),
    ("F7 字数合计超区间", lambda p: p["meta"].update(word_range=[1600, 2000]), 1, ["WORD_SUM_OUT_OF_RANGE"]),
    ("F8 文章数不符", lambda p: p["meta"].update(article_count=3), 1, ["ARTICLE_COUNT_MISMATCH"]),
    ("F8 两篇 TL;DR", lambda p: [a.update(format="TL;DR") for a in p["articles"]], 1, ["TLDR_MULTIPLE"]),
    ("F9 无 approx_words 只告警",
     lambda p: [a["content_brief"].update(sections=[{"heading": "x"}]) for a in p["articles"]],
     0, ["WORD_SUM_UNKNOWN"]),
]


def main() -> int:
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (name, fn, want_rc, want_codes) in enumerate(CASES):
            plan = mutate(fn)
            f = Path(tmp) / f"p{i}.json"
            f.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            out = Path(tmp) / f"r{i}.json"
            r = subprocess.run([sys.executable, str(SCRIPT), str(f), "--json-out", str(out)],
                               capture_output=True, text=True)
            report = json.loads(out.read_text(encoding="utf-8"))
            codes = [x["code"] for x in report["issues"]]
            ok = bool(r.returncode == want_rc and all(c in codes for c in want_codes)
                      and (want_codes or not codes))
            results.append((name, ok, f"退出码 {r.returncode}，问题 {codes}"))
    lines = ["# 大纲机械校验 e2e\n", "| 用例 | 结果 | 实得 |", "|---|---|---|"]
    for name, ok, detail in results:
        lines.append(f"| {name} | {'通过' if ok else '失败'} | {detail} |")
    passed = sum(1 for _, ok, _ in results if ok)
    lines.append(f"\n{passed}/{len(results)} 通过。")
    report_path = SKILL / "reports" / "plan-check-e2e.md"
    report_path.parent.mkdir(exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
