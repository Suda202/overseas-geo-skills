#!/usr/bin/env python3
"""把优化难度接进 report-data.json，并写成品牌方看得懂的话。

难度怎么判归 geo-gap-diagnosis（scripts/difficulty.py，规则在它的 references/diagnosis-rules.md 第 8 节）；
这里只读它的 difficulty.json，把档位和读数换成对客说法，渲染层原样展示，不再计算。

对客说法的规则（Suda 2026-11-30 第四版）：
- 竞争难度（高 / 中 / 低）：这道题的推荐名单被几家品牌占得多牢，与品牌方无关；说明写「AI 推荐最多的三家占了 X% 的
  推荐、每次推荐的品牌换得多不多、每次大约推荐几家」。
- 优化难度（高 / 中 / 低）：只改官网，把本品做进回答有多难。原因六种——AI 推荐的多是别的品类、竞品的关键参数更强、
  AI 主要引用第三方网站、AI 还不认识本品（以上判高），AI 在相关问题里见过本品（判中），AI 已经提到过本品（判低）。
- 现状另写一句；已是提及最多的品牌之一的题不进「建议先做」。主题另给竞争格局标签和说明。
- 不出内部用语（轮换位、固定竞品、可改变性、阈值、预判、达标、守住、Jaccard、集中度）。只评估不点名本品的题。不写能涨多少。

题按题面对到报告里的题（meta.questions 的 en），对不上的列出来。主题名取报告里的主题名（difficulty.json 的主题可能是编号）。

写进 report-data.json 顶层 ``difficulty``：
    {"basis": "...", "preliminary": bool,
     "prompts": {"<qid>": {"comp": "高|中|低|", "comp_text", "opt": "高|中|低|", "opt_reason", "opt_text",
                           "status_text", "first"}},
     "topics": [{"topic", "comp", "comp_text", "opt", "opt_text", "status_text", "pattern", "pattern_text", "first": [qid…]}]}

用法：
    python3 attach_difficulty.py --report report-data.json --difficulty <difficulty 目录或 difficulty.json> --out report-data.json
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

LEVELS = ("高", "中", "低")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def pct(x) -> str:
    if x is None:
        return "—"
    return "0%" if x == 0 else f"{x * 100:.0f}%"


def names(items: list) -> str:
    """品牌名两侧留空格（中英混排）：「PropertyGuru、99.co 和 Carousell」。"""
    items = [str(x) for x in items if x]
    return "、".join(items[:-1]) + " 和 " + items[-1] if len(items) > 1 else (items[0] if items else "")


def seen(brand: str, rate) -> str:
    return f"{brand} 目前没有出现在回答里" if not rate else f"{brand} 目前出现在 {pct(rate)} 的回答里"


def seats(x: float) -> str:
    if x < 1:
        return "几乎没有"
    return f"约 {int(x + 0.5)} 个"


def comp_text(d: dict) -> str:
    """竞争难度说明：前三家占多少推荐、名单换得多不多、每次推荐几家。不出「集中度」「Jaccard」这类词。"""
    if not d.get("slots") and not d.get("mean_slots"):
        return "AI 回答这道题时多数不推荐具体品牌。"
    parts = [f"AI 推荐最多的三家品牌占了 {pct(d.get('top3'))} 的推荐"]
    j = d.get("jaccard")
    if j is not None:
        parts.append("每次推荐的品牌基本相同" if j >= 0.6 else "每次推荐的品牌有一半左右相同"
                     if j >= 0.4 else "每次推荐的品牌换得较多")
    parts.append(f"每次大约推荐 {d.get('mean_slots') or d.get('slots') or 0:.0f} 个品牌")
    fixed = d.get("fixed") or []
    tail = f"，其中 {names(fixed)} 几乎每次都在" if fixed else ""
    return "，".join(parts) + tail + "。"


def status_text(d: dict, brand: str) -> str:
    rate, leader, lr = d.get("target_rate"), d.get("leader"), d.get("leader_rate")
    lead = f"提及最多的竞品是 {leader}（{pct(lr)}）" if leader else ""
    if d.get("status") == "已领先":
        return f"{brand} 已经出现在 {pct(rate)} 的回答里，是 AI 提及最多的品牌之一。"
    if rate:
        return f"{brand} 出现在 {pct(rate)} 的回答里" + (f"，{lead}。" if lead else "。")
    return f"{brand} 目前没有出现在回答里" + (f"，{lead}。" if lead else "。")


def opt_reason(code: str, d: dict, brand: str) -> tuple[str, str]:
    """优化难度的原因：返回 (原因短句, 说明)。原因短句供主题层归类计数，不带品牌名和数字。"""
    if code == "category":
        if not d.get("slots"):
            return ("AI 推荐的多是别的品类",
                    "AI 回答这道题时基本不推荐具体品牌；只改官网，AI 也不会因此开始点名品牌。")
        return ("AI 推荐的多是别的品类",
                f"这道题 AI 推荐的多是别的品类，{brand} 这类产品很少被考虑；只改官网改变不了 AI 对品类的选择。")
    if code == "spec":
        attr = d.get("change_attr") or ""
        what = f"「{attr}」" if attr else "关键参数"
        return ("竞品的关键参数更强",
                f"这道题看重{what}，竞品公开的参数比 {brand} 更强；官网写得再清楚，参数差距也还在。")
    if code == "third_party":
        return ("AI 主要引用第三方网站",
                "这道题 AI 主要引用媒体、论坛等第三方网站，很少引用品牌官网；只改官网，AI 不一定读到。")
    page = (d.get("change_pages") or "").split()
    ref = f"可以参照 AI 常引用的竞品页面：{page[0]}" if page else "官网补上这道题要的内容，就有机会被 AI 引用"
    if code in ("known", "open"):
        return ("AI 已经提到过本品", f"AI 回答这道题时已经提到过 {brand}，只改官网没有明显障碍；{ref}。")
    if code == "weak":
        return ("AI 在相关问题里见过本品", f"这道题还没提到 {brand}，但同主题别的问题提到过，或官网被引用过；{ref}。")
    return ("AI 还不认识本品",
            f"这道题和同主题别的问题都没提到 {brand}，官网也没被引用；要先让 AI 把 {brand} 和这类需求关联起来，{ref}。")


# 主题竞争格局（Indig 口径，difficulty.py 判）：对客标签。只说明这个主题好不好抢，不影响优化难度（Suda 2026-11-30）
PATTERN_LABEL = {"单一主导": "一家主导", "一家固定": "一家固定", "多家固定": "几家固定",
                 "有领先者": "有领先者", "未定": "格局未定", "多数回答不点品牌": "很少点名品牌"}


def topic_comp_text(t: dict) -> str:
    """主题的竞争情况：跨问题有没有固定被推荐的品牌。只作说明，不出档。"""
    d = t.get("detail") or {}
    pat, fixed, leader = d.get("pattern"), d.get("fixed") or [], d.get("leader")
    if pat == "多数回答不点品牌":
        return "AI 回答这个主题的问题时很少推荐具体品牌。"
    if pat == "单一主导":
        return f"{fixed[0]} 在大多数问题里都被推荐，而且领先其他品牌较多。"
    if pat == "一家固定":
        return f"{fixed[0]} 在大多数问题里都被推荐。"
    if pat == "多家固定":
        return f"{names(fixed)} 在大多数问题里都被推荐。"
    if pat == "有领先者" and leader:
        return f"{leader} 在一半以上的问题里被推荐。"
    return "不同问题推荐的品牌不太一样。"


def reason_summary(entries: list) -> str:
    """主题的优化难度原因：按原因归类、按题数从多到少。"""
    if not entries:
        return ""
    c = Counter(e["opt_reason"] for e in entries)
    return "；".join(f"{r}（{n} 道）" for r, n in c.most_common()) + "。"


def majority(levels: list) -> str:
    """主题档：高或低过半才定高或低，否则中。"""
    c = Counter(x for x in levels if x in LEVELS)
    n = sum(c.values())
    if not n:
        return ""
    return "高" if c["高"] * 2 > n else "低" if c["低"] * 2 > n else "中"


def comp_summary(entries: list) -> str:
    c = Counter(e["comp"] for e in entries if e["comp"])
    if not c:
        return "这个主题的问题 AI 很少推荐具体品牌。"
    return "；".join(f"竞争{k} {c[k]} 道" for k in ("高", "中", "低") if c[k]) + "。"


def topic_status(entries: list, brand: str) -> str:
    c = Counter(e["status"] for e in entries)
    words = {"已领先": "已是提及最多的品牌之一", "已出现": f"{brand} 已出现但不是最多", "未出现": f"{brand} 没出现"}
    parts = [f"{words[k]} {c[k]} 道" for k in ("已领先", "已出现", "未出现") if c[k]]
    return "；".join(parts) + "。" if parts else ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--difficulty", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    src = args.difficulty / "difficulty.json" if args.difficulty.is_dir() else args.difficulty
    diff = json.loads(src.read_text(encoding="utf-8"))
    data = json.loads(args.report.read_text(encoding="utf-8"))
    meta = data["meta"]
    brand = meta.get("brand") or diff.get("target") or "本品"

    by_text = {norm(q.get("en")): q for q in meta.get("questions") or []}
    by_id = {str(q.get("question_id")): q for q in meta.get("questions") or [] if q.get("question_id")}
    qid_of, missing = {}, []
    for p in diff.get("prompts") or []:
        q = by_id.get(str(p["question_id"])) or by_text.get(norm(p.get("question")))
        if q:
            qid_of[p["question_id"]] = q
        else:
            if p.get("n"):  # 没有有效回答的题本来就不在报告里
                missing.append(p["question_id"])

    prompts = {}
    for p in diff.get("prompts") or []:
        q = qid_of.get(p["question_id"])
        if not q:
            continue
        d = p.get("detail") or {}
        opt = p.get("优化难度")
        if not p.get("n") or opt not in LEVELS:
            continue  # 点名题、没有有效回答：不评估，问题明细里这一格是空的
        reason, text = opt_reason(d.get("opt_code") or "", d, brand)
        comp = p.get("竞争难度") if p.get("竞争难度") in LEVELS else ""
        prompts[str(q["qid"])] = {
            "comp": comp, "comp_text": comp_text(d) if comp else "AI 回答这道题时很少推荐具体品牌，暂不评估。",
            "opt": opt, "opt_reason": reason, "opt_text": text,
            "status": d.get("status") or "", "status_text": status_text(d, brand),
            "first": opt in ("低", "中") and d.get("status") != "已领先",
        }

    topics = []
    for t in diff.get("topics") or []:
        qs = [qid_of[x] for x in (t.get("detail") or {}).get("question_ids", []) if x in qid_of]
        if not qs:
            continue
        name = Counter(q.get("topic") for q in qs).most_common(1)[0][0]
        entries = [e for e in (prompts.get(str(q["qid"])) for q in qs) if e]
        topics.append({
            "topic": name,
            "comp": majority([e["comp"] for e in entries]), "comp_text": comp_summary(entries),
            "opt": majority([e["opt"] for e in entries]), "opt_text": reason_summary(entries),
            "status_text": topic_status(entries, brand),
            "pattern": PATTERN_LABEL.get((t.get("detail") or {}).get("pattern"), ""),
            "pattern_text": topic_comp_text(t),
            # 建议先做：优化难度低的在前、中的在后
            "first": [q["qid"] for lv in ("低", "中") for q in qs
                      if (prompts.get(str(q["qid"])) or {}).get("first") and prompts[str(q["qid"])]["opt"] == lv],
        })

    preliminary = any(p.get("预判") for p in diff.get("prompts") or [])
    data["difficulty"] = {
        "basis": "按全部平台的回答合并判断，不随平台筛选变化；只评估不点名品牌的问题（发现、替代、问题解决）。",
        "preliminary": preliminary,
        "prompts": prompts,
        "topics": topics,
    }
    args.out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"难度接入：题 {len(prompts)}、主题 {len(topics)}；题面对不上 {len(missing)} 道"
          + (f"（{'、'.join(missing[:10])}）" if missing else "") + f" → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
