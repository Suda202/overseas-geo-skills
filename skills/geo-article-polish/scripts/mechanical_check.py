"""生文机械质检：把 references/04-quality-check.md 里能机械判的项做成确定性检查。

用法：
  python3 scripts/mechanical_check.py <文章.html 或 文章.json …> [--json-out <报告.json>]

文章 JSON 读 title / content；HTML 读 <title> 与 <body>。输出每篇的 issues，
有任何 error 级问题退出码 1。语义项（事实一致、虚构证据、内容价值）不在这里，
仍按 04-quality-check.md「GEO 内容验收」人工或模型判。

检查项（与 04-quality-check.md 一一对应，改清单时两边一起改）：
- 标题：占位符、以冒号/逗号结尾（疑似截断）
- 正文：** 残留、占位符泄漏、价格信息、内部骨架标注、软广免责声明、内部标签、CTA 话术、英文绝对化营销词
- 正文问句 ≥2（warning）
- 含 <table> 的完整 HTML，<head> 里必须有表格样式（步骤 6）
- 完整 HTML 必须有 <!DOCTYPE html>、meta charset、viewport、description、<title>
"""
from __future__ import annotations

import argparse
import html as htmllib
import json
import re
import sys
from pathlib import Path

PLACEHOLDER = re.compile(r"\[_{2,}\]|\[待补充\]|\{(?:keyword|time|persona)\}")
CHECKS_BODY = [
    ("BOLD_RESIDUE", re.compile(r"\*\*"), "正文残留 **"),
    ("PLACEHOLDER", PLACEHOLDER, "占位符泄漏"),
    ("PRICE", re.compile(r"\d+\s*元起|[$£€]\s*\d+(?:[.,]\d+)?"), "价格信息"),
    ("SKELETON", re.compile(r"全文目标字数|approx_words|约\s*\d+\s*(?:字|words?)"), "内部骨架标注"),
    ("INTERNAL_LABEL", re.compile(r"本篇切入角度|本篇开篇类型|铺垫段："), "内部标签"),
    ("CTA", re.compile(r"立即购买|立即预约|加微信|扫码关注|\bbuy now\b|\bshop now\b|\bbook now\b", re.I), "CTA 转化话术"),
    ("SUPERLATIVE", re.compile(r"\b(?:best ever|no\.\s?1|revolutionary|world'?s best|ultimate|unbeatable|"
                               r"perfect choice|top[- ]rated|top ranked)\b|(?<!\w)#1\b", re.I), "英文绝对化营销词"),
]
TABLE_CSS = re.compile(r"<style[^>]*>[^<]*border-collapse\s*:\s*collapse", re.I | re.S)


def strip_tags(s: str) -> str:
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", s))


def load(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        d = json.loads(raw)
        items = d if isinstance(d, list) else d.get("all_articles", [d])
        if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
            raise ValueError("文章 JSON 应为对象、数组或含 all_articles 数组的对象")
        return [{"title": str(x.get("title") or ""), "content": str(x.get("content") or ""), "full_html": None} for x in items]
    m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
    b = re.search(r"<body[^>]*>(.*)</body>", raw, re.S | re.I)
    return [{"title": htmllib.unescape(m.group(1).strip()) if m else "",
            "content": b.group(1) if b else raw, "full_html": raw}]


def check(article: dict) -> list[dict]:
    issues: list[dict] = []

    def add(code, level, msg):
        issues.append({"code": code, "level": level, "message": msg})

    title = article["title"].strip()
    if not title:
        add("TITLE_MISSING", "error", "没有标题")
    if PLACEHOLDER.search(title):
        add("TITLE_PLACEHOLDER", "error", f"标题有占位符：{title}")
    if re.search(r"[:：,，]\s*$", title):
        add("TITLE_TRUNCATED", "error", f"标题以冒号或逗号结尾，疑似截断：{title}")

    if CHECKS_BODY[-1][1].search(title):
        add("SUPERLATIVE", "error", f"标题含英文绝对化营销词：{title}")

    text = strip_tags(article["content"])
    for code, pattern, msg in CHECKS_BODY:
        m = pattern.search(text)
        if m:
            add(code, "error", f"{msg}：…{text[max(0, m.start() - 20):m.end() + 20].strip()}…")
    if "客观科普" in text and "本文" in text:
        add("SOFT_AD_DISCLAIMER", "error", "软广免责声明（「客观科普」与「本文」同现）")
    questions = len(re.findall(r"[?？]", text))
    if questions < 2:
        add("FEW_QUESTIONS", "warning", f"正文问句 {questions} 个（<2，疑似词包问句未覆盖）")

    full = article["full_html"]
    if full is not None:
        for code, pattern, msg in [
            ("NO_DOCTYPE", r"<!DOCTYPE html>", "缺 <!DOCTYPE html>"),
            ("NO_CHARSET", r"<meta[^>]+charset", "缺 meta charset"),
            ("NO_VIEWPORT", r"<meta[^>]+name=[\"']viewport", "缺 viewport"),
            ("NO_DESCRIPTION", r"<meta[^>]+name=[\"']description", "缺 meta description"),
            ("NO_TITLE_TAG", r"<title[^>]*>\s*\S", "缺 <title>"),
        ]:
            if not re.search(pattern, full, re.I):
                add(code, "error", msg)
        if re.search(r"<table\b", full, re.I) and not TABLE_CSS.search((re.search(r"<head\b[^>]*>.*?</head\s*>", full, re.I | re.S) or [""])[0]):
            add("TABLE_CSS_MISSING", "error", "含 <table> 但 <head> 没有表格样式（步骤 6）")
    return issues


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生文机械质检")
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--json-out", type=Path)
    args = ap.parse_args(argv)
    report, errors = {}, 0
    count = 0
    for f in args.files:
        articles = load(f)
        for index, article in enumerate(articles, 1):
            count += 1
            issues = check(article)
            key = str(f) if len(articles) == 1 else f"{f}#{index}"
            report[key] = issues
            errors += sum(i["level"] == "error" for i in issues)
            status = "通过" if not issues else "；".join(f"[{i['level']}] {i['code']} {i['message']}" for i in issues)
            print(f"{Path(key).name}: {status}")
    if args.json_out:
        args.json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{count} 篇，error {errors} 条")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
