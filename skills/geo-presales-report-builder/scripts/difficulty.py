#!/usr/bin/env python3
"""读数 → 每道提示词、每个主题的「优化难度」，给品牌方挑主题、给我们判断能不能把效果做上去。

规则只有一份：references/diagnosis-rules.md 第 8 节；外部依据见 references/evidence-base.md「难度」。
售前、3 次试跑、正式基线都能跑；有效回答不到 ``min_valid`` 条的题只算预判。

输入：
- ``--readings``：layer_readings.py 的输出目录（readings.json 取题、主题、同类品牌；answers.jsonl 取逐条回答的品牌）。
- ``--changeability``（可选）：geo-monitoring/scripts/changeability_domains.py 的 changeability.csv。
  给了才判「只改官网能不能改变」，没给时优化难度只看竞争格局和本品现状，依据里写明。

两个判断（Suda 2026-11-30 第四版），都只判不点名本品的题，规则在 diagnosis-rules.md 第 8 节：

- 竞争难度（高 / 中 / 低）：这道题的市场竞争程度，与客户无关，同一题对谁都一样。看前三品牌集中度
  （前三家同类品牌出现次数 ÷ 全部同类品牌出现次数）和推荐稳定性（多次回答品牌集合的平均 Jaccard）；
  每答列几家写进依据。参照 Semrush Topic Difficulty（竞品强度 × 可得位置）。
- 优化难度（高 / 中 / 低）：这个品牌只改官网（不考虑第三方发文）把自己做进回答有多难。
  先看有没有结构性障碍（品类错位、硬规格劣势、第三方主导 → 高），没有障碍再看品牌认知基础：
  本题出现过 → 低；本题没出现过、但同主题同市场别的题出现过或本品官网被引过 → 中；都没有 → 高。
  Bewinch 0923→1023 复测（官网发 32 篇文章）三档复测出现的比例 12/14、5/12、5/16。
现状（本品提及率、领先竞品）照实写；没有有效回答才不判，回答少照判，不到 7 条标「预判」。

只判不点名本品的题（发现、替代、问题解决）；评估、对比、验证、交易、售后题面点了名，写「不适用」。

输出（``--out``）：prompts.csv（每题一行）、topics.csv（每主题一行）、difficulty.md（给人看的两张表）、difficulty.json。

用法：
    python3 -I difficulty.py --readings <readings 目录> [--changeability changeability.csv] --out difficulty
"""
from __future__ import annotations

import argparse
import csv
import itertools
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "geo-metrics" / "scripts"))
from geo_presales_core.platforms import LABELS_ZH  # noqa: E402

PARAMS = {
    "min_valid": 7,          # 有效回答少于此数只算预判（正式基线每格 7 次）
    "no_brand": 0.20,        # 同类品牌（含本品）出现的回答占比低于此值：品类错位，判高（与障碍读数 category_min 同值）
    "fixed_leader": 0.80,    # 领先竞品出现在 ≥80% 的回答里（Indig：5 道题里至少 4 道）……
    "sov_lead": 0.05,        # ……且同类品牌提及次数占比领先第二名 ≥5 个百分点，算「头部固定」
    "has_leader": 0.50,      # 领先竞品出现在 ≥50% 的回答里，算「有领先者」
    "lead_close": 0.05,      # 现状：本品提及率 ≥20% 且不落后领先竞品超过 5 个点，标「已领先」，不进建议先做（Indig 领先差距口径）
    "in_pool": 0.20,         # 「已领先」还要求本品提及率至少此值
    "comp_high_top3": 0.60,  # 竞争难度高：前三品牌集中度 ≥60% 且推荐稳定性 ≥0.60
    "comp_high_jac": 0.60,
    "comp_low_top3": 0.40,   # 竞争难度低：前三品牌集中度 <40% 且推荐稳定性 <0.50
    "comp_low_jac": 0.50,
    "topic_cover": 0.80,     # 主题：某竞品在 ≥80% 的题里「出现」（该题提及率 ≥50%）算固定；只有一家且份额领先 ≥5 点 → 单一主导
    "topic_emerging": 0.50,  # 主题：领先品牌在 ≥50% 的题里出现 → 有领先者
}
NAMED = {"evaluation", "sentiment", "competitor", "comparison", "verification", "validation", "trust",
         "transactional", "support", "accuracy"}
PLATFORM_ZH = dict(LABELS_ZH)  # 平台登记表在 geo-metrics core platforms.py


def pct(x) -> str:
    if x is None:
        return "—"
    return "0%" if x == 0 else f"{x * 100:.0f}%"


def is_named(q: dict) -> bool:
    if q.get("named"):
        return True
    return str(q.get("prompt_type") or "").strip().casefold().replace(" ", "_") in NAMED


def load_changeability(path: Path | None) -> dict:
    if not path:
        return {}
    out = {}
    for row in csv.DictReader(open(path, encoding="utf-8-sig")):
        # 2026-11-30 起 changeability.csv 只给 barrier（障碍 / 无障碍 / 未判 / 不适用）；旧文件的 suggested=低 等同障碍
        barrier = (row.get("barrier") or "").strip()
        if not barrier:
            barrier = {"低": "障碍", "高": "无障碍", "中": "无障碍"}.get((row.get("suggested") or "").strip(), "未判")
        level = "低" if barrier == "障碍" else ""   # 下游沿用 level=="低" 表示有障碍
        out[row["question_id"]] = {"level": level, "step": (row.get("step") or "").strip(),
                                   "reason": (row.get("reason") or "").strip(),
                                   "attribute": (row.get("attribute_ref") or "").strip(),
                                   "pages": (row.get("top_competitor_pages") or "").strip()}
    return out


def competition(answers: list, target: str, same: set) -> dict:
    """一组回答的竞争读数：领先竞品、出现率、同类品牌提及次数占比、每答列几家。"""
    n = len(answers)
    per_answer = [[b for b in a["brands"] if b in same] for a in answers]
    named_any = sum(1 for bs in per_answer if bs)
    counts = [len(set(bs)) for bs in per_answer]
    mention = Counter(b for bs in per_answer for b in set(bs))
    total = sum(mention.values())
    rivals = [(b, c) for b, c in mention.most_common() if b != target]
    rate = lambda c: c / n if n else 0.0
    share = lambda c: c / total if total else 0.0
    lead = rivals[0] if rivals else (None, 0)
    second = rivals[1] if len(rivals) > 1 else (None, 0)
    return {
        "n": n,
        "named_any": rate(named_any),
        "slots": statistics.median(counts) if counts else 0,
        "target_rate": rate(mention.get(target, 0)),
        "leader": lead[0], "leader_rate": rate(lead[1]), "second": second[0], "second_rate": rate(second[1]),
        "leader_sov": share(lead[1]), "second_sov": share(second[1]),
        "top3_sov": share(sum(c for _, c in rivals[:3])),
        "rivals": len(rivals),
        # 固定出现的竞品：≥80% 的回答都有它（Indig「5 道里至少 4 道」用到单题的多次回答上）
        "fixed": [b for b, k in rivals if n and k / n >= PARAMS["fixed_leader"]],
        "mean_slots": statistics.mean(counts) if counts else 0,
        # 前三品牌集中度：同类品牌（含本品）里出现最多的三家占全部出现次数
        "top3_all": share(sum(c for _, c in mention.most_common(3))),
        # 推荐稳定性：两两回答品牌集合的平均 Jaccard（arXiv 2604.07585）；不到 2 条点了品牌的回答记 None
        "jaccard": (statistics.mean(pairs) if (pairs := [len(set(a) & set(b)) / len(set(a) | set(b))
                                                          for a, b in itertools.combinations(per_answer, 2)
                                                          if set(a) | set(b)]) else None),
    }


def pattern_of(c: dict) -> str:
    P = PARAMS
    if c["named_any"] < P["no_brand"]:
        return "答案不点品牌"
    if c["fixed"]:
        return "头部固定"
    if c["leader_rate"] >= P["has_leader"]:
        return "有领先者"
    return "分散"


def competition_text(c: dict) -> str:
    """竞争情况：谁几乎每次都在、每答列几家。只写进依据，不定档（Bewinch 复测里轮换位没有预测力）。"""
    if c["slots"] == 0:
        return f"多数回答不点品牌（{pct(c['named_any'])} 的回答点了同类品牌）"
    fixed = c["fixed"]
    head = (f"{'、'.join(fixed)} 每次都在（≥80% 的回答）" if fixed
            else f"没有每次都在的竞品，提及最多的 {c['leader']} {pct(c['leader_rate'])}")
    return f"{head}；每条回答列 {c['slots']:g} 家"


def competition_level(c: dict) -> tuple[str, str]:
    """竞争难度：与客户无关。前三品牌集中度 × 推荐稳定性；回答基本不点品牌时不判。"""
    P = PARAMS
    if c["named_any"] < P["no_brand"]:
        return "不判", f"只有 {pct(c['named_any'])} 的回答点了同类品牌"
    t3, j = c["top3_all"], c["jaccard"]
    jtxt = "只有 1 次回答，稳定性没算" if j is None else f"推荐稳定性 {j:.2f}"
    why = f"前三品牌占 {pct(t3)} 的推荐；{jtxt}；每次回答平均列 {c['mean_slots']:.1f} 家"
    if j is None:  # 单次回答：只按集中度判，最多判中，不判高
        return ("低" if t3 < P["comp_low_top3"] else "中"), why
    if t3 >= P["comp_high_top3"] and j >= P["comp_high_jac"]:
        return "高", why
    if t3 < P["comp_low_top3"] and j < P["comp_low_jac"]:
        return "低", why
    return "中", why


def cognition_of(c: dict, topic_seen: bool, cited: bool) -> tuple[str, str]:
    """品牌认知基础：本题出现过 → 有；本题没出现、但同主题别的题出现过或本品官网被引过 → 弱；都没有 → 无。"""
    if c["target_rate"] > 0:
        return "有", f"本题 {pct(c['target_rate'])} 的回答提到本品"
    if topic_seen or cited:
        what = "、".join(x for x, ok in (("同主题、同市场别的题提到过本品", topic_seen), ("本品官网被引用过", cited)) if ok)
        return "弱", f"本题没提到本品，但{what}"
    return "无", "本题和同主题、同市场别的题都没提到本品，官网也没被引用"


def status_of(c: dict) -> tuple[str, str]:
    """现状：本品在不在回答里、离领先竞品多远。照实写，不定档。"""
    P = PARAMS
    t, L = c["target_rate"], c["leader_rate"]
    lead = f"；提及最多的竞品 {c['leader']} {pct(L)}" if c["leader"] else ""
    if t >= P["in_pool"] and t >= L - P["lead_close"]:
        return "已领先", f"本品 {pct(t)}{lead}"
    if t > 0:
        return "已出现", f"本品 {pct(t)}{lead}"
    return "未出现", f"本品没有出现在回答里{lead}"


def optimization_level(c: dict, change: dict | None, cog: tuple[str, str]) -> tuple[str, str, str]:
    """只改官网（不考虑第三方发文）把本品做进回答有多难。先看障碍，没有障碍再看品牌认知基础。"""
    P = PARAMS
    step = (change or {}).get("step", "")
    if c["named_any"] < P["no_brand"]:
        what = ("AI 回答这道题基本不推荐品牌" if c["slots"] == 0 else "AI 推荐的多是别的品类")
        return "高", "category", f"品类错位：只有 {pct(c['named_any'])} 的回答出现同类品牌，{what}；只改官网改变不了"
    if change and change["level"] == "低":
        if step == "品类错位":
            return "高", "category", f"品类错位：{change['reason'][:80]}"
        if step == "硬规格劣势":
            return "高", "spec", f"硬规格劣势：{change['reason'][:80]}"
        return "高", "third_party", f"第三方主导：{change['reason'][:80]}"
    pages = (change or {}).get("pages") or ""
    ref = f"；可参照被引最多的竞品页 {pages.split()[0]}" if pages else ""
    note = ("（没给只改官网的障碍读数，只判了品类错位）" if not change
            else "（引用太少，没判是否第三方主导）" if step == "引用样本不足" else "")
    level, why = cog
    opt = {"有": "低", "弱": "中", "无": "高"}[level]
    code = {"有": "known", "弱": "weak", "无": "unknown"}[level]
    return opt, code, f"没有挡路的障碍{note}；品牌认知基础{level}：{why}{ref}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--readings", type=Path, required=True)
    ap.add_argument("--changeability", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    data = json.loads((args.readings / "readings.json").read_text(encoding="utf-8"))
    meta, questions = data["meta"], data["questions"]
    target = meta["target"]
    same = set(meta.get("same_category_brands") or []) | {target}
    answers = [json.loads(line) for line in (args.readings / "answers.jsonl").open(encoding="utf-8")]
    by_q = defaultdict(list)
    for a in answers:
        by_q[a["question_id"]].append(a)
    change = load_changeability(args.changeability)
    # 品牌认知基础要看同主题别的题、本品官网有没有被引
    seen_q = {qid for qid, aa in by_q.items() if any(target in a.get("brands", []) for a in aa)}
    # 同主题要同市场：AI 对品牌的认知按市场分（Bewinch 新加坡提到过、马来西亚没提到过，不能互相算）
    region_of = {qid: Counter(a.get("region") or "" for a in aa).most_common(1)[0][0] for qid, aa in by_q.items() if aa}
    topic_of = {q["question_id"]: (q.get("topic") or "", region_of.get(q["question_id"], ""))
                for q in questions if not is_named(q)}
    cited_q = {qid for qid, aa in by_q.items() if any(a.get("official_cited") for a in aa)}

    rows = []
    for q in questions:
        qid = q["question_id"]
        ans = by_q.get(qid, [])
        base = {"question_id": qid, "topic": q.get("topic") or "", "prompt_type": q.get("prompt_type") or "",
                "priority": q.get("priority") or "", "question": q.get("question") or "", "n": len(ans)}
        if is_named(q):
            rows.append(dict(base, 竞争难度="不适用", 竞争格局="—", 竞争情况="题面点名本品", 现状="—", 现状说明="", 优化难度="不适用",
                             优化依据="题面点名本品", 预判=""))
            continue
        if not ans:
            rows.append(dict(base, 竞争难度="不判", 竞争格局="—", 竞争情况="", 现状="—", 现状说明="", 优化难度="不判",
                             优化依据="没有有效回答", 预判=""))
            continue
        c = competition(ans, target, same)
        plats = defaultdict(list)
        for a in ans:
            plats[a["platform"]].append(a)
        slots_by = " · ".join(f"{PLATFORM_ZH.get(p, p)} {competition(v, target, same)['slots']:g}"
                              for p, v in sorted(plats.items()))
        pat = pattern_of(c)
        status, status_txt = status_of(c)
        comp, comp_why = competition_level(c)
        topic_seen = any(x in seen_q for x, t in topic_of.items() if t == topic_of.get(qid) and x != qid)
        cog = cognition_of(c, topic_seen, qid in cited_q)
        opt, opt_code, opt_why = optimization_level(c, change.get(qid), cog)
        rows.append(dict(base, 竞争难度=comp, 竞争依据=comp_why, 竞争格局=pat, 竞争情况=competition_text(c),
                         现状=status, 现状说明=status_txt, 认知基础=cog[0],
                         优化难度=opt, 优化依据=opt_why,
                         本品提及率=pct(c["target_rate"]), 领先竞品=c["leader"] or "—", 领先竞品提及率=pct(c["leader_rate"]),
                         领先份额差=pct(c["leader_sov"] - c["second_sov"]), 前三竞品份额=pct(c["top3_sov"]),
                         每答列几家=f"{c['slots']:g}", 分平台每答列几家=slots_by,
                         只改官网的障碍=(change.get(qid) or {}).get("step", "未给"),
                         预判="预判" if len(ans) < PARAMS["min_valid"] else "", _c=c,
                         # 结构化读数：基线报告用它写给品牌方看的说法（geo-presales-report-builder attach_difficulty.py）
                         detail={"opt_code": opt_code, "status": status, "leader_rate": c["leader_rate"],
                                 "comp": comp, "top3": c["top3_all"], "jaccard": c["jaccard"],
                                 "mean_slots": c["mean_slots"], "cognition": cog[0],
                                 "change_reason": (change.get(qid) or {}).get("reason", ""),
                                 "change_pages": (change.get(qid) or {}).get("pages", ""), "n": c["n"], "slots": c["slots"], "fixed": c["fixed"],
                                 "free": max(c["slots"] - len(c["fixed"]), 0), "named_any": c["named_any"],
                                 "target_rate": c["target_rate"], "leader": c["leader"],
                                 "change_level": (change.get(qid) or {}).get("level", ""),
                                 "change_step": (change.get(qid) or {}).get("step", ""),
                                 "change_attr": (change.get(qid) or {}).get("attribute", "")}))

    # ---- 主题 ----
    topics = []
    for topic in dict.fromkeys(r["topic"] for r in rows):
        rs = [r for r in rows if r["topic"] == topic and "_c" in r]
        if not rs:
            continue
        ans = [a for r in rs for a in by_q[r["question_id"]]]
        c = competition(ans, target, same)
        # Indig：某品牌在一道题里「出现」= 这道题里提及率 ≥50%；领先品牌按出现的题数排
        appear = Counter()
        for r in rs:
            qa = by_q[r["question_id"]]
            per = Counter(b for a in qa for b in set(a["brands"]) if b in same and b != target)
            for b, k in per.items():
                if k / len(qa) >= 0.5:
                    appear[b] += 1
        n_q = len(rs)
        fixed = [b for b, k in appear.most_common() if k / n_q >= PARAMS["topic_cover"]]
        leader, cover = (appear.most_common(1)[0] if appear else (None, 0))
        lead_gap = c["leader_sov"] - c["second_sov"]
        if c["named_any"] < PARAMS["no_brand"] or c["slots"] == 0:
            pat = "多数回答不点品牌"
        elif len(fixed) == 1 and lead_gap >= PARAMS["sov_lead"]:
            pat = "单一主导"            # Indig 的 clear owner
        elif len(fixed) == 1:
            pat = "一家固定"            # 每道题都在，但份额没拉开第二名
        elif fixed:
            pat = "多家固定"
        elif cover / n_q >= PARAMS["topic_emerging"]:
            pat = "有领先者"
        else:
            pat = "未定"
        if fixed:
            lead_txt = f"{'、'.join(fixed)} 在 ≥80% 的题里都出现；同类品牌提及次数占比第一领先第二 {pct(lead_gap)}"
        elif leader:
            lead_txt = f"提及最多的 {leader} 在 {cover}/{n_q} 道题里出现；同类品牌提及次数占比第一领先第二 {pct(lead_gap)}"
        else:
            lead_txt = "没有竞品在任何一道题里过半出现"

        def vote(col: str) -> tuple[str, str]:
            """主题档 = 题的多数档：高或低过半才定高或低，否则中；不取平均。"""
            d = Counter(r[col] for r in rs)
            judged = d["高"] + d["中"] + d["低"]
            level = ("不判" if not judged else "高" if d["高"] * 2 > judged
                     else "低" if d["低"] * 2 > judged else "中")
            return level, " · ".join(f"{k} {d[k]}" for k in ("低", "中", "高", "不判") if d[k])

        comp, comp_dist = vote("竞争难度")
        opt, opt_dist = vote("优化难度")
        st = Counter(r.get("现状") for r in rs)
        topics.append({
            "topic": topic, "prompts": n_q, "竞争难度": comp, "竞争难度分布": comp_dist,
            "优化难度": opt, "优化难度分布": opt_dist,
            "现状": " · ".join(f"{k} {st[k]}" for k in ("已领先", "已出现", "未出现") if st[k]),
            "本品提及率": pct(c["target_rate"]), "竞争格局": pat, "竞争依据": lead_txt,
            "每答列几家": f"{c['slots']:g}",
            # 可先做：优化难度低的题在前、中的在后；已领先的不放
            "可先做的题": "、".join(r["question_id"] for lv in ("低", "中") for r in rs
                                if r["优化难度"] == lv and r.get("现状") != "已领先") or "—",
            "预判": "预判" if any(r["预判"] for r in rs) else "",
            "detail": {"pattern": pat, "fixed": fixed, "leader": leader, "cover": cover, "prompts": n_q,
                       "lead_gap": lead_gap, "named_any": c["named_any"], "slots": c["slots"],
                       "question_ids": [r["question_id"] for r in rs]},
        })

    args.out.mkdir(parents=True, exist_ok=True)
    prompt_cols = ["question_id", "topic", "prompt_type", "priority", "n", "预判", "竞争难度", "竞争依据",
                   "优化难度", "优化依据", "认知基础", "现状", "现状说明", "竞争格局", "竞争情况", "本品提及率", "领先竞品", "领先竞品提及率", "领先份额差", "前三竞品份额",
                   "每答列几家", "分平台每答列几家", "只改官网的障碍", "question"]
    with open(args.out / "prompts.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, prompt_cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    with open(args.out / "topics.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, [k for k in topics[0] if k != "detail"] if topics else ["topic"], extrasaction="ignore")
        w.writeheader()
        w.writerows(topics)
    clean = [{k: v for k, v in r.items() if k != "_c"} for r in rows]
    (args.out / "difficulty.json").write_text(json.dumps({"params": PARAMS, "target": target, "prompts": clean,
                                                          "topics": topics}, ensure_ascii=False, indent=1),
                                              encoding="utf-8")
    md = [f"# 竞争难度与优化难度 · {target}", "",
          "竞争难度＝这道题的市场竞争程度，与客户无关（前三品牌集中度 × 推荐稳定性）。"
          "优化难度＝本品只改官网（不考虑第三方发文）进回答有多难：先看结构性障碍，没有障碍再看品牌认知基础。"
          "业务优先级另看。标「预判」的题有效回答不到 7 条。", "", "## 主题", "",
          "| 主题 | 题数 | 竞争难度 | 优化难度 | 现状 | 竞争格局 | 竞争依据 | 可先做的题 |",
          "|---|---|---|---|---|---|---|---|"]
    md += [f"| {t['topic']} | {t['prompts']} | {t['竞争难度']}（{t['竞争难度分布']}） | "
           f"{t['优化难度']}（{t['优化难度分布']}）{'，预判' if t['预判'] else ''} | "
           f"{t['现状']} | {t['竞争格局']} | {t['竞争依据']} | {t['可先做的题']} |" for t in topics]
    md += ["", "## 提示词", "", "| 题号 | 主题 | 竞争难度 | 竞争依据 | 优化难度 | 优化依据 | 现状 |",
           "|---|---|---|---|---|---|---|"]
    md += [f"| {r['question_id']}{'（预判）' if r['预判'] else ''} | {r['topic']} | {r['竞争难度']} | "
           f"{r.get('竞争依据', '')} | {r['优化难度']} | {r['优化依据']} | {r['现状']}：{r.get('现状说明', '')} |"
           for r in rows]
    (args.out / "difficulty.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"题 {len(rows)}：竞争难度 {dict(Counter(r['竞争难度'] for r in rows))}；优化难度 {dict(Counter(r['优化难度'] for r in rows))}；主题 {len(topics)} → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
