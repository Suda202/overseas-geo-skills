#!/usr/bin/env python3
"""难度回测：基线时判的竞争难度、优化难度，对照复测时本品实际涨没涨，检验判法有没有区分力。

规则在 references/diagnosis-rules.md 第 8.6 节。阈值（竞争难度 60% / 0.60、认知基础三档、三条障碍）都只是起点，
每个做了复测的客户跑一次，攒够 2–3 个客户再调。

写之前先列的出错方式（每条都有处理）：
1. 基线和复测的题号对不上（改题、增删题）会被悄悄丢掉 → 列出对不上的题；能对上的不到基线可判题的一半时退出码 2。
2. 题面改过：同题号不同题 → 两边都有题面时逐题比对，不一致的剔除并列出。
3. 点名题、不判的题混进来会抬高读数 → 只算优化难度为高 / 中 / 低的题。
4. 官网没补内容的题混在一起，测到的是「把力气花在了哪里」而不是难度 → 按 --touched 分「补了内容」「没补内容」两组，
   难度判得准不准只看补了内容的一组；没给 --touched 时只出全体读数，结论写「不能检验」。
5. 样本小、看错差异 → 每档写题数；低档与高档用 Fisher 精确检验比较「复测出现本品」的比例，p ≥0.05 写「差异未达显著」；
   每档少于 5 道题时不下结论；高档不足时退比低档对中档并写明。
6. 天花板：基线已领先的题涨不动 → 单列「已领先」，不进档位比较。
7. 两期次数不同（5 次对 10 次）→ 用比例比，写清各自的回答数；模型或平台换过的用 --note 写进报告。
9. 同一客户重跑把台账写重 → 写台账前先删掉同一客户（--client）的旧行，再写这一次的。
8. 两期品牌识别口径不同 → 只认 layer_readings 的 answers.jsonl，或同一套规则导出的 CSV；报告里写明复测来源。

输入：
- --baseline：基线跑 difficulty.py 的输出目录或 difficulty.json（每题的竞争难度、优化难度、认知基础、现状、本品提及率）。
- --after：复测读数。layer_readings.py 的输出目录（answers.jsonl，按 target_mentioned 计），
  或 CSV（question_id, answers, mentioned[, question]）。
- --touched（可选）：CSV（question_id, touched[, basis]），touched 填 是 / 否：基线到复测之间官网有没有补这道题要的内容。
  复测流程给的是文章 URL 时，先用 article_touch.py 出草稿，把「待判」逐条定完再传；还有「待判」时本脚本退出。
- --client、--note、--ledger（可选）：把每题一行追加进跨客户台账 CSV，供以后校准。

输出（--out）：backtest.md（给人看）、backtest.json、rows.csv（每题一行）。

用法：
    python3 -I backtest_difficulty.py --baseline <difficulty 目录> --after <复测 readings 目录或 CSV> \\
        [--touched touched.csv] --out backtest [--client 品牌 --ledger 台账.csv --note "模型 gpt-5-6 → gpt-6"]
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import defaultdict
from datetime import date
from math import comb
from pathlib import Path

LEVELS = ("低", "中", "高")
MIN_PER_LEVEL = 5      # 每档少于此题数不下结论
LIFT = 0.20            # 涨了 ≥20 个点算「明显涨」
MIN_OVERLAP = 0.5      # 能对上的题不到基线可判题的一半：退出


def pct(x) -> str:
    return "—" if x is None else f"{x * 100:.0f}%"


def norm(text) -> str:
    return " ".join(str(text or "").split()).casefold()


def fisher_two_sided(a: int, b: int, c: int, d: int) -> float:
    """2×2 表 [[a, b], [c, d]] 的 Fisher 精确检验双侧 p 值。"""
    n1, n2, k = a + b, c + d, a + c
    n = n1 + n2

    def prob(x: int) -> float:
        return comb(n1, x) * comb(n2, k - x) / comb(n, k)

    p0 = prob(a)
    lo, hi = max(0, k - n2), min(k, n1)
    return min(1.0, sum(prob(x) for x in range(lo, hi + 1) if prob(x) <= p0 * (1 + 1e-9)))


def load_baseline(path: Path) -> dict:
    src = path / "difficulty.json" if path.is_dir() else path
    data = json.loads(src.read_text(encoding="utf-8"))
    out = {}
    for p in data.get("prompts") or []:
        d = p.get("detail") or {}
        out[str(p["question_id"])] = {
            "question": p.get("question") or "", "topic": p.get("topic") or "",
            "opt": p.get("优化难度") or "", "comp": p.get("竞争难度") or "",
            "cog": p.get("认知基础") or d.get("cognition") or "", "status": p.get("现状") or d.get("status") or "",
            "before": d.get("target_rate"), "n_before": d.get("n") or p.get("n") or 0,
        }
    return out


def load_after(path: Path) -> tuple[dict, str]:
    if path.is_dir():
        q_text = {}
        rj = path / "readings.json"
        if rj.exists():
            q_text = {q["question_id"]: q.get("question") or "" for q in json.loads(rj.read_text("utf-8"))["questions"]}
        agg = defaultdict(lambda: [0, 0])
        for line in (path / "answers.jsonl").open(encoding="utf-8"):
            a = json.loads(line)
            agg[a["question_id"]][0] += 1
            agg[a["question_id"]][1] += 1 if a.get("target_mentioned") else 0
        return ({str(k): {"n": v[0], "rate": v[1] / v[0] if v[0] else None, "question": q_text.get(k, "")}
                 for k, v in agg.items()}, f"layer_readings 读数 {path}")
    out = {}
    for row in csv.DictReader(path.open(encoding="utf-8-sig")):
        n = int(row["answers"])
        out[str(row["question_id"]).strip()] = {"n": n, "rate": int(row["mentioned"]) / n if n else None,
                                                "question": row.get("question") or ""}
    return out, f"CSV {path}"


def load_touched(path: Path | None) -> dict:
    """是 / 否。article_touch.py 的草稿里还有「待判」时停下：没复核的草稿不能拿来检验。"""
    if not path:
        return {}
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    pending = [str(r["question_id"]).strip() for r in rows if (r.get("touched") or "").strip() not in
               ("是", "否", "yes", "no", "1", "0", "true", "false", "True", "False")]
    if pending:
        raise SystemExit(f"{path} 里有 {len(pending)} 道题没定是 / 否（{'、'.join(pending[:10])}）："
                         "读文章标题和小标题逐条定完再跑")
    return {str(r["question_id"]).strip(): (r.get("touched") or "").strip() in ("是", "yes", "1", "true", "True")
            for r in rows}


def summarize(rows: list, key: str) -> dict:
    """按某一列的档位汇总：题数、两期平均、平均涨幅、复测出现本品的题、涨 ≥20 点的题。"""
    out = {}
    for lv in LEVELS:
        rs = [r for r in rows if r[key] == lv]
        if not rs:
            continue
        out[lv] = {
            "prompts": len(rs),
            "before": statistics.mean(r["before"] for r in rs),
            "after": statistics.mean(r["after"] for r in rs),
            "lift": statistics.mean(r["after"] - r["before"] for r in rs),
            "appeared": sum(1 for r in rs if r["after"] > 0),
            "lifted": sum(1 for r in rs if r["after"] - r["before"] >= LIFT),
        }
    return out


def verdict(s: dict) -> tuple[str, str]:
    """易档应好于难档：比「复测出现本品」的比例，并做 Fisher 精确检验。
    优先比低档对高档；高档不到 MIN_PER_LEVEL 道时退一步比低档对中档，报告里写明比的是哪两档。"""
    lo = s.get("低")
    hard = next((lv for lv in ("高", "中") if s.get(lv) and s[lv]["prompts"] >= MIN_PER_LEVEL), None)
    if not lo or lo["prompts"] < MIN_PER_LEVEL or not hard:
        return "样本不足", f"低档和高档（或中档）各需至少 {MIN_PER_LEVEL} 道题"
    hi = s[hard]
    r_lo, r_hi = lo["appeared"] / lo["prompts"], hi["appeared"] / hi["prompts"]
    p = fisher_two_sided(lo["appeared"], lo["prompts"] - lo["appeared"], hi["appeared"], hi["prompts"] - hi["appeared"])
    pair = f"低档对{hard}档" + ("（高档不到 %d 道，退比中档）" % MIN_PER_LEVEL if hard == "中" else "")
    order = ""
    mid = s.get("中")
    if hard == "高" and mid:
        r_mid = mid["appeared"] / mid["prompts"]
        order = "；中档在两者之间" if r_hi <= r_mid <= r_lo else "；中档不在两者之间"
    detail = f"{pair}：低档复测出现 {pct(r_lo)}，{hard}档 {pct(r_hi)}，p={p:.3f}{order}"
    if r_lo <= r_hi:
        return "方向相反", detail
    return f"方向一致（{'显著' if p < 0.05 else '差异未达显著'}）", detail


def table(s: dict) -> list[str]:
    lines = ["| 档位 | 题数 | 基线平均 | 复测平均 | 平均涨幅 | 复测出现本品 | 涨 ≥20 点 |", "|---|---|---|---|---|---|---|"]
    for lv in LEVELS:
        if lv in s:
            x = s[lv]
            lines.append(f"| {lv} | {x['prompts']} | {pct(x['before'])} | {pct(x['after'])} | {x['lift'] * 100:+.0f} 点 | "
                         f"{x['appeared']}/{x['prompts']} | {x['lifted']}/{x['prompts']} |")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--baseline", type=Path, required=True)
    ap.add_argument("--after", type=Path, required=True)
    ap.add_argument("--touched", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--client", default="")
    ap.add_argument("--note", default="", help="两期之间的变化：模型、平台、采集次数等")
    ap.add_argument("--ledger", type=Path, help="跨客户台账 CSV，每题一行追加")
    args = ap.parse_args(argv)

    base = load_baseline(args.baseline)
    after, after_src = load_after(args.after)
    touched = load_touched(args.touched)

    judged = {k: v for k, v in base.items() if v["opt"] in LEVELS or v["status"] == "已领先"}
    missing = sorted(k for k in judged if k not in after)
    reworded = sorted(k for k in judged if k in after and judged[k]["question"] and after[k]["question"]
                      and norm(judged[k]["question"]) != norm(after[k]["question"]))
    usable = [k for k in judged if k in after and k not in reworded and after[k]["rate"] is not None
              and judged[k]["before"] is not None]
    if judged and len(usable) / len(judged) < MIN_OVERLAP:
        print(f"基线可判 {len(judged)} 题，能对上的只有 {len(usable)} 题（复测缺 {len(missing)}、题面改过 {len(reworded)}），"
              "不足一半，停止：先核对两期题号")
        return 2

    rows = []
    for k in usable:
        b, a = judged[k], after[k]
        rows.append({"question_id": k, "topic": b["topic"], "opt": b["opt"], "comp": b["comp"], "cog": b["cog"],
                     "status": b["status"], "before": b["before"], "after": a["rate"],
                     "n_before": b["n_before"], "n_after": a["n"],
                     "touched": ("是" if touched.get(k) else "否") if touched else "未给"})
    leading = [r for r in rows if r["status"] == "已领先"]
    graded = [r for r in rows if r["status"] != "已领先" and r["opt"] in LEVELS]

    groups = {"全部": graded}
    if touched:
        groups["补了内容"] = [r for r in graded if r["touched"] == "是"]
        groups["没补内容"] = [r for r in graded if r["touched"] == "否"]
    result = {}
    for name, rs in groups.items():
        result[name] = {}
        for key, label in (("opt", "优化难度"), ("comp", "竞争难度")):
            s = summarize(rs, key)
            result[name][label] = {"levels": s, "verdict": verdict(s)}

    args.out.mkdir(parents=True, exist_ok=True)
    cols = ["question_id", "topic", "opt", "comp", "cog", "status", "touched", "before", "after", "n_before", "n_after"]
    with (args.out / "rows.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(rows)
    (args.out / "backtest.json").write_text(json.dumps({
        "client": args.client, "note": args.note, "after_source": after_src, "rows": len(rows),
        "missing_in_after": missing, "reworded": reworded, "leading": len(leading), "groups": result,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    key_group = "补了内容" if touched else "全部"
    md = [f"# 难度回测 · {args.client or '未命名'}（{date.today()}）", "",
          f"基线 {len(judged)} 道可判的题，能对上 {len(rows)} 道；复测缺 {len(missing)} 道、题面改过 {len(reworded)} 道，"
          f"已领先 {len(leading)} 道单列不比。复测来源：{after_src}。" + (f"两期变化：{args.note}。" if args.note else ""), ""]
    if not touched:
        md += ["**没给「官网补了哪些题」的清单，不能检验难度判得准不准**：全体读数混着「补没补内容」的差别，只作参考。", ""]
    for name, res in result.items():
        n = len(groups[name])
        md += [f"## {name}（{n} 道）" + ("　← 检验难度看这一组" if name == key_group and touched else ""), ""]
        for label, r in res.items():
            v, why = r["verdict"]
            md += [f"### {label}：{v}", "", why, ""] + table(r["levels"]) + [""]
    md += ["判读：难度判得有用，应当是低档复测出现本品的比例明显高于高档（低 > 中 > 高）。"
           f"每档至少 {MIN_PER_LEVEL} 道题才下结论；p ≥0.05 只说方向，不据此改阈值。", ""]
    if missing or reworded:
        md += [f"对不上的题：复测缺 {('、'.join(missing[:20]) or '无')}；题面改过 {('、'.join(reworded[:20]) or '无')}。", ""]
    (args.out / "backtest.md").write_text("\n".join(md), encoding="utf-8")

    if args.ledger:
        fields = ["date", "client", "note"] + cols
        keep = []
        if args.ledger.exists():  # 同一客户重跑：替换旧行，不追加重复
            keep = [r for r in csv.DictReader(args.ledger.open(encoding="utf-8-sig")) if r.get("client") != args.client]
        args.ledger.parent.mkdir(parents=True, exist_ok=True)
        with args.ledger.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(keep)
            for r in rows:
                w.writerow({"date": date.today().isoformat(), "client": args.client, "note": args.note, **r})

    head = result[key_group]
    print(f"回测 {len(rows)} 题 → {args.out}；{key_group}：优化难度 {head['优化难度']['verdict'][0]}，"
          f"竞争难度 {head['竞争难度']['verdict'][0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
