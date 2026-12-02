"""把分析师写的诊断内容接进 report-data.json 顶层 ``diagnosis`` 键。

诊断与行动的判断（主题优先级、冲突、缺的页面、行动清单）由分析师读报告后写成
diagnosis.json；本脚本只做接入，不改写内容，渲染层原样展示。缺字段照常写入，
由渲染层按空表处理，不在这里报错。

diagnosis.json 结构（字段都是可选的）：
    {"scope_note": "...",
     "module_insights": {"overview": {"headline": "...", "points": [...]}, ...},
     "topics": [{"topic", "priority", "status", "gap", "next"}],
     "conflicts": [{"item", "ai_says", "site_says", "impact", "fix"}],
     "missing_pages": [{"page", "for_topic", "evidence", "reference"}],
     "actions": [{"action", "owner", "priority", "topic", "measure"}]}

用法：
    python3 attach_diagnosis.py --report report-data.json --diagnosis diagnosis.json --out report-data.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="把诊断与行动写入 report-data.json")
    parser.add_argument("--report", type=Path, required=True, help="report-data.json 路径")
    parser.add_argument("--diagnosis", type=Path, required=True, help="分析师写的 diagnosis.json")
    parser.add_argument("--out", type=Path, required=True, help="输出路径（可与 --report 相同）")
    return parser.parse_args(argv)


def check_missing_pages(diagnosis: dict) -> None:
    """非阻断自检：写「新建」的行动要说明已核对现有站点。"""
    rows = diagnosis.get("missing_pages") or []
    suspects = []
    for i, row in enumerate(rows, start=1):
        page = str(row.get("page") or "")
        evidence = str(row.get("evidence") or "")
        if ("新建" in page or "新增" in page) and not any(k in evidence for k in ("已查", "核对", "现有页", "现有")):
            suspects.append((i, page[:48]))
    if suspects:
        print("警告：以下行动写「新建」，但 evidence 未说明已核对现有站点（写清单前先拉 sitemap 与产品/方案/案例页核对）：")
        for i, page in suspects:
            print(f"  {i}. {page}")
    inv = diagnosis.get("site_inventory")
    if isinstance(inv, list) and inv:
        print(f"已登记核对站点页面：{len(inv)} 条")


# 「品牌没有 / 不在」类否定断言。断言错了会直接生成错的行动（2026-12-02 IOTCOMM：名录里其实有本品，
# 诊断写成「不在名录」，行动清单让品牌方去做已经做过的认证）。这里不判对错，只把句子列出来逼核对。
ABSENCE = re.compile(
    r"不在[^，。；]{0,12}(名录|名单|目录|榜单|列表)|未(获|取得|通过)?认证|没有[^，。；]{0,8}认证"
    r"|没有(出现|被提到|提到)|都没(有)?出现|完全没|从未(出现|被)|未被提及|进不了名单")
# 目标品牌在该主题有提及时，不能写「没出现」类断言
NOT_SEEN = re.compile(r"不在[^，。；]{0,8}名单|没有出现|都没(有)?出现|完全没(有)?(被)?(提到|出现)|未被提及|没被提到|从未出现")
# conflicts 只放 AI 说错或说不清的；AI 没说就不是冲突
AI_SILENT = re.compile(r"尚未|没有(引用|提到|提及)|未(引用|提到|提及)|没提")


def topic_mentions(report: dict) -> dict:
    """按 report-data 明细数每个主题里目标品牌被提及的回答数。"""
    questions = {int(q["qid"]): q.get("topic") or "" for q in (report.get("meta") or {}).get("questions") or []
                 if str(q.get("qid", "")).isdigit()}
    counts: dict = {}
    for key, row in (report.get("details") or {}).items():
        try:
            qid = int(key.split("|")[2].partition("-r")[0])
        except (IndexError, ValueError):
            continue
        topic = questions.get(qid)
        if topic is None:
            continue
        hit = any(b.get("target") for b in row.get("brands") or [])
        counts[topic] = counts.get(topic, 0) + (1 if hit else 0)
    return counts


def iter_texts(diagnosis: dict):
    mi = diagnosis.get("module_insights") or {}
    for name, block in mi.items():
        if isinstance(block, dict):
            yield f"诊断卡 {name}", str(block.get("headline") or "")
            for i, pt in enumerate(block.get("points") or [], 1):
                yield f"诊断卡 {name} 第 {i} 条", str(pt)
    for t in diagnosis.get("topics") or []:
        for field in ("gap", "next", "opt_priority_basis", "changeability_basis"):
            yield f"主题「{t.get('topic')}」{field}", str(t.get(field) or "")
    for i, row in enumerate(diagnosis.get("missing_pages") or [], 1):
        for field in ("page", "evidence"):
            yield f"行动清单第 {i} 条 {field}", str(row.get(field) or "")


def check_claims(report: dict, diagnosis: dict) -> None:
    """非阻断自检：否定断言、与读数矛盾的「没出现」、AI 没说话的冲突、主题名对不上。"""
    known = [t for t in ((report.get("meta") or {}).get("topics") or [])]
    for t in diagnosis.get("topics") or []:
        if known and t.get("topic") not in known:
            print(f"警告：主题诊断里的「{t.get('topic')}」不是报告主题（报告主题：{'、'.join(known)}）")

    mentions = topic_mentions(report)
    for t in diagnosis.get("topics") or []:
        n = mentions.get(t.get("topic"), 0)
        if not n:
            continue
        for field in ("gap", "next", "opt_priority_basis", "changeability_basis"):
            text = str(t.get(field) or "")
            m = NOT_SEEN.search(text)
            if m:
                print(f"警告：主题「{t.get('topic')}」里目标品牌被提及 {n} 条回答，{field} 却写「{m.group(0)}」，"
                      "回到素材包「本品被提及的回答」核对")

    hits = [(where, m.group(0), text) for where, text in iter_texts(diagnosis) for m in [ABSENCE.search(text)] if m]
    if hits:
        print("提醒：以下是「品牌没有 / 不在」类断言，确认每条都查过一手来源"
              "（官网原文、名录或目录页原文，用品牌名、别名和官网域名搜，不只用公司全称）：")
        for where, word, text in hits:
            print(f"  - {where}：「{word}」… {text[:60]}")

    for i, row in enumerate(diagnosis.get("conflicts") or [], 1):
        said = str(row.get("ai_says") or "")
        if AI_SILENT.search(said):
            print(f"警告：冲突第 {i} 条「{row.get('item')}」的 AI 说法是「{said[:30]}」——AI 没说就不是冲突，"
                  "官网自身口径不一致改放行动清单（统一关键数字）")


def main() -> int:
    args = parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    diagnosis = json.loads(args.diagnosis.read_text(encoding="utf-8"))
    report["diagnosis"] = diagnosis
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    check_missing_pages(diagnosis)
    check_claims(report, diagnosis)
    topics = len((diagnosis.get("topics") or [])) if isinstance(diagnosis, dict) else 0
    conflicts = len((diagnosis.get("conflicts") or [])) if isinstance(diagnosis, dict) else 0
    pages = len((diagnosis.get("missing_pages") or [])) if isinstance(diagnosis, dict) else 0
    actions = len((diagnosis.get("actions") or [])) if isinstance(diagnosis, dict) else 0
    print(f"诊断接入：主题 {topics} / 冲突 {conflicts} / 缺页 {pages} / 行动 {actions} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
