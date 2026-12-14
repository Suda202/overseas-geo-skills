#!/usr/bin/env python3
"""按主题汇总高引用页与 AI 推荐理由，作为生文 Content Brief 的素材。

只读缺口诊断（geo-presales-report-builder）已有产物，不重新采集、不重新抓取：
  <diag>/readings/answers.jsonl、readings.json   每条回答的引用 URL、点名品牌
  <diag>/labels/labels.json                       每条回答 × 品牌的推荐标注与原句（可缺）
  <diag>/pagegap/page_gap.json、pages/<sha1>.txt  被引页抓取结果与正文（可缺）

每个主题输出：
  - top_pages：被引回答数排前的页面（含平台数、是否官网/竞品站/第三方、页面上有没有本品与几家竞品、正文开头）
  - reasons：AI 推荐各品牌时的原句（D-TOP / D-REC），本品单列
  - target_status：本品在该主题回答里的标注分布
  - fact_errors：AI 写错本品事实的原句与正确值
用法：
  python3 -I topic_citation_brief.py --diag <诊断目录> --out <输出目录> [--top 8] [--reasons 12]
输出：<out>/topic_brief.json、<out>/topic_brief.md
"""
from __future__ import annotations

import argparse
import ast
import collections
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlparse


def as_list(v):
    if isinstance(v, list):
        return v
    if not v:
        return []
    try:
        x = ast.literal_eval(v)
        return x if isinstance(x, list) else []
    except (ValueError, SyntaxError):
        return []


def norm(u: str) -> str:
    p = urlparse(u.strip())
    return f"{p.scheme}://{p.netloc.lower().removeprefix('www.')}{p.path.rstrip('/')}{'?' + p.query if p.query else ''}" if p.netloc else u.strip()


def page_kind(url: str, text: str) -> str:
    """先按 URL 判，URL 判不出再看正文开头；只是粗分，Brief 里人工可改。"""
    u = url.lower().replace("_", "-")
    return _kind(u) or _kind(text[:200].lower()) or "其他"


def _kind(s: str) -> str:
    for kind, keys in (("社区讨论", ("reddit.com", "forum", "/r/", "quora.com")),
                       ("视频", ("youtube.com", "youtu.be")),
                       ("对比", (" vs ", "-vs-", " versus ", "comparison", "compare")),
                       ("测评", ("review",)),
                       ("榜单", ("best-", "best ", "top ", "/best")),
                       ("电商/商品页", ("amazon.", "/products/", "/product/", "/p/", "/dp/", "/shop", "shopify")),
                       ("指南/教程", ("guide", "how-to", "how to"))):
        if any(k in s for k in keys):
            return kind
    if re.search(r"(?<![a-z])top-", s):
        return "榜单"
    return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--diag", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--reasons", type=int, default=12)
    a = ap.parse_args()
    d = a.diag

    readings = json.loads((d / "readings/readings.json").read_text())
    target = readings["meta"].get("target", "")
    qmeta = {q["question_id"]: q for q in readings["questions"]}

    labels = {}
    lf = d / "labels/labels.json"
    if lf.exists():
        labels = json.loads(lf.read_text())
    fact_errors = labels.get("_fact_errors", []) if isinstance(labels, dict) else []

    pages, page_dir = {}, d / "pagegap/pages"
    pf = d / "pagegap/page_gap.json"
    if pf.exists():
        pages = {norm(u): v for u, v in json.loads(pf.read_text()).get("pages", {}).items()}
        raw_urls = {norm(u): u for u in json.loads(pf.read_text()).get("pages", {})}
    else:
        raw_urls = {}

    def body(u: str) -> str:
        ru = raw_urls.get(norm(u), u)
        f = page_dir / (hashlib.sha1(ru.encode()).hexdigest() + ".txt")
        return f.read_text("utf-8", "replace") if f.exists() else ""

    T = collections.defaultdict(lambda: {"questions": set(), "answers": 0, "cites": collections.defaultdict(
        lambda: {"answers": 0, "platforms": set(), "questions": set(), "role": ""}),
        "reasons": collections.defaultdict(list), "status": collections.Counter()})

    for line in (d / "readings/answers.jsonl").open():
        if not line.strip():
            continue
        r = json.loads(line)
        q = qmeta.get(r["question_id"], {})
        topic = q.get("topic") or "(无主题)"
        t = T[topic]
        t["questions"].add(r["question_id"])
        t["answers"] += 1
        for role, key in (("官网", "official_cited_urls"), ("竞品站", "competitor_cited_urls"), ("第三方", "third_cited_urls")):
            for u in set(map(norm, as_list(r.get(key)))):
                c = t["cites"][u]
                c["answers"] += 1
                c["platforms"].add(r["platform"])
                c["questions"].add(r["question_id"])
                c["role"] = c["role"] or role
        lab = labels.get(r["answer_id"]) if isinstance(labels, dict) else None
        if isinstance(lab, dict):
            for brand, v in lab.items():
                if brand == target:
                    t["status"][v.get("code", "")] += 1
                if v.get("code") in ("D-TOP", "D-REC") and v.get("quote"):
                    t["reasons"][brand].append({"code": v["code"], "quote": v["quote"], "constraint": v.get("constraint", ""),
                                                "question_id": r["question_id"], "platform": r["platform"]})
        elif r.get("target_mentioned") in (True, "True", "true"):
            t["status"]["提及(未标注)"] += 1

    out = {"target": target, "topics": []}
    for topic in sorted(T):
        t = T[topic]
        ranked = sorted(t["cites"].items(), key=lambda kv: (-kv[1]["answers"], -len(kv[1]["platforms"])))[: a.top]
        top = []
        for u, c in ranked:
            pg = pages.get(u, {})
            txt = body(u)
            top.append({"url": raw_urls.get(u, u), "cited_answers": c["answers"], "platforms": sorted(c["platforms"]),
                        "questions": len(c["questions"]), "role": c["role"], "kind": page_kind(u, txt),
                        "fetched": pg.get("status", "未抓取"), "target_on_page": pg.get("target_on_page"),
                        "competitors_on_page": pg.get("competitors_on_page", []), "excerpt": " ".join(txt.split())[:400]})
        reasons = {b: v[: a.reasons] for b, v in sorted(t["reasons"].items(), key=lambda kv: -len(kv[1]))}
        errs = [e for e in fact_errors if (qmeta.get(e.get("question_id"), {}).get("topic") or "(无主题)") == topic]
        out["topics"].append({"topic": topic, "questions": sorted(t["questions"]), "answers": t["answers"],
                              "target_status": dict(t["status"]), "top_pages": top,
                              "reasons": reasons, "fact_errors": errs})

    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "topic_brief.json").write_text(json.dumps(out, ensure_ascii=False, indent=2))
    md = [f"# 主题高引用页与推荐理由（{target}）", "",
          "素材供生文 Content Brief 用：哪些页面被 AI 反复引用、AI 推荐别家时给的理由、AI 写错的本品事实。", ""]
    for tp in out["topics"]:
        md += [f"## {tp['topic']}（{len(tp['questions'])} 题，{tp['answers']} 条回答）", "",
               "本品标注分布：" + ("、".join(f"{k} {v}" for k, v in tp["target_status"].items()) or "无"), "",
               "| 被引回答数 | 平台 | 类型 | 来源 | 本品在页上 | 页上竞品 | URL |", "|---|---|---|---|---|---|---|"]
        for p in tp["top_pages"]:
            md.append(f"| {p['cited_answers']} | {','.join(p['platforms'])} | {p['kind']} | {p['role']} | "
                      f"{'是' if p['target_on_page'] else ('否' if p['target_on_page'] is False else '未知')} | "
                      f"{'、'.join(p['competitors_on_page'][:5])} | {p['url']} |")
        md.append("")
        for b, rs in list(tp["reasons"].items())[:6]:
            md.append(f"- **{b}**（{len(rs)} 条推荐原句，列前 3）：" + "；".join(f"「{x['quote'][:120]}」" for x in rs[:3]))
        for e in tp["fact_errors"][:5]:
            md.append(f"- 事实错误：「{e['quote'][:80]}」→ {e['correct']}")
        md.append("")
    (a.out / "topic_brief.md").write_text("\n".join(md))
    print(f"主题 {len(out['topics'])} 个 → {a.out / 'topic_brief.md'}")


if __name__ == "__main__":
    main()
