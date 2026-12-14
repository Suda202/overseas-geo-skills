#!/usr/bin/env python3
"""对比题胜率：出判读批次、收回校验、统计（2026-12-14）。

谁胜是语义判断，由模型按 references/win-rate.md 逐条判；本脚本只做确定性的事：
认对比题、认题面里的本品和对手、清正文、切批、校验判读、计数。计数规则只在
geo_presales_core/comparison.py。

prepare
    题库里意图为对比（competitor）的题 × 采集目录里每条有效回答 → comparison-batches/batch-NNN.jsonl。
    每行：key、region、platform、question_id、repeat、question、target、opponent、candidates、body。
    题面里认不出本品、或认不出对手的题不出批次（列在 stdout，回选词改题面）。
merge
    读 comparison-verdicts/*.jsonl（模型交回：{"key", "winner": 候选品牌名|"tie", "quote", "reason"}），
    逐条校验：key 在批次里、winner 是候选之一或 tie、非平局的 quote 逐字出现在正文。
    合格的写 comparison-verdicts.json，不合格的写 comparison-rejected.jsonl 退回重判；有退回或漏判时退出码 1。
metrics
    comparison-verdicts.json → 总胜率与按对手的胜率（含平局 / 去掉平局两个数）。

用法：
    python3 comparison_verdicts.py prepare --bank <题库.csv|json> --crawl-dir <采集目录> \
        --lexicon <词表.json> --target <目标品牌> --out <输出目录>
    python3 comparison_verdicts.py merge   --out <输出目录>
    python3 comparison_verdicts.py metrics --out <输出目录> [--target <目标品牌>]
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from geo_presales_core.comparison import TIE, is_comparison_intent, tally  # noqa: E402
from geo_presales_core.crawler import answer_validity  # noqa: E402
from sentiment_sentences import (  # noqa: E402
    answer_prompt, answer_text, brands_in_unit, iter_crawl_files, load_lexicon, strip_answer_text)

ITEMS = "comparison-items.json"
VERDICTS = "comparison-verdicts.json"
HEAD, TAIL = 6000, 3000   # 长回答留头尾：结论常在开头或结尾


def load_questions(path: Path) -> list[dict]:
    """按行序返回 [{question_id, text, intent}]；与采集文件名 NNNN 的行序对齐（同 sentiment_sentences）。"""
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        return [{"question_id": str(r.get("id") or r.get("question_id") or "").strip() or f"{i:04d}",
                 "text": str(r.get("query") or r.get("user_question") or "").strip(),
                 "intent": r.get("diagnosis_intent") or r.get("diagnostic_intent") or ""}
                for i, r in enumerate(rows, 1)]
    bank = json.loads(path.read_text(encoding="utf-8"))
    return [{"question_id": str(q.get("question_id") or f"{i:04d}"),
             "text": str(q.get("user_question") or q.get("question_text") or q.get("query") or "").strip(),
             "intent": q.get("diagnostic_intent") or q.get("diagnosis_intent") or q.get("intent") or ""}
            for i, q in enumerate(bank["questions"], 1)]


def squash(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def answer_key(region, platform, question_id, repeat) -> str:
    return f"{region or ''}|{platform}|{question_id}|{repeat or 1}"


def prepare(args) -> int:
    questions = load_questions(args.bank)
    brands = load_lexicon(str(args.lexicon))
    if args.target not in {b["name"] for b in brands}:
        raise SystemExit(f"词表里没有目标品牌 {args.target!r}")
    sides: dict[int, tuple[list[str], str]] = {}
    skipped = []
    for idx, q in enumerate(questions, 1):
        if not is_comparison_intent(q["intent"]):
            continue
        named = [b["name"] for b in brands_in_unit(q["text"], brands)]
        rivals = [n for n in named if n != args.target]
        if args.target not in named or not rivals:
            skipped.append(f"{q['question_id']} 题面认不出{'本品' if args.target not in named else '对手'}：{q['text']}")
            continue
        sides[idx] = ([args.target, *rivals], " / ".join(rivals))
    items, invalid = [], 0
    for platform, region, idx, repeat, path in iter_crawl_files(str(args.crawl_dir)):
        if idx not in sides:
            continue
        q = questions[idx - 1]
        task = json.loads(Path(path).read_text(encoding="utf-8")).get("task_result") or {}
        prompt = answer_prompt(task)
        if prompt and prompt != q["text"]:
            raise SystemExit(f"{path} 的题面与题库第 {idx} 行不一致，先核对题库版本")
        raw = answer_text(task, platform)
        if not answer_validity(raw)[0]:
            invalid += 1
            continue
        body = strip_answer_text(raw).strip()
        if len(body) > HEAD + TAIL:
            body = body[:HEAD] + "\n[……中间省略]\n" + body[-TAIL:]
        candidates, opponent = sides[idx]
        items.append({"key": answer_key(region, platform, q["question_id"], repeat), "region": region or "",
                      "platform": platform, "question_id": q["question_id"], "repeat": repeat or 1,
                      "question": q["text"], "target": args.target, "opponent": opponent,
                      "candidates": candidates, "body": body})
    out = args.out
    batch_dir = out / "comparison-batches"
    batch_dir.mkdir(parents=True, exist_ok=True)
    for old in batch_dir.glob("batch-*.jsonl"):
        old.unlink()
    for i in range(0, len(items), args.batch_size):
        with (batch_dir / f"batch-{i // args.batch_size + 1:03d}.jsonl").open("w", encoding="utf-8") as fh:
            for it in items[i:i + args.batch_size]:
                fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    (out / ITEMS).write_text(json.dumps({"target": args.target, "items": len(items), "skipped": skipped},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"对比题 {len(sides)} 道，待判回答 {len(items)} 条（无效回答 {invalid} 条不判），"
          f"{(len(items) + args.batch_size - 1) // args.batch_size} 批，在 {batch_dir}")
    for line in skipped:
        print("  跳过 " + line)
    return 0


def merge(args) -> int:
    meta = json.loads((args.out / ITEMS).read_text(encoding="utf-8"))
    batches = {}
    for path in sorted((args.out / "comparison-batches").glob("batch-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                it = json.loads(line)
                batches[it["key"]] = it
    verdicts, rejected = {}, []
    for path in sorted((args.out / "comparison-verdicts").glob("*.jsonl")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                rejected.append({"file": path.name, "line": n, "reason": f"JSON 解析失败：{exc}"})
                continue
            item = batches.get(rec.get("key"))
            winner, quote = str(rec.get("winner") or "").strip(), str(rec.get("quote") or "").strip()
            problem = ("批次里没有这条回答" if not item
                       else f"winner {winner!r} 不是候选品牌也不是 tie" if winner not in item["candidates"] + [TIE]
                       else "非平局必须给 quote，且逐字出现在正文" if winner != TIE and (not quote or squash(quote) not in squash(item["body"]))
                       else "")
            if problem:
                rejected.append({"file": path.name, "line": n, "key": rec.get("key"), "reason": problem})
                continue
            verdicts[item["key"]] = {k: item[k] for k in ("key", "region", "platform", "question_id", "repeat", "opponent")}
            verdicts[item["key"]].update(winner=winner, quote=quote, reason=str(rec.get("reason") or ""))
    pending = sorted(set(batches) - set(verdicts))
    (args.out / VERDICTS).write_text(json.dumps({"target": meta["target"], "verdicts": list(verdicts.values())},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    with (args.out / "comparison-rejected.jsonl").open("w", encoding="utf-8") as fh:
        for r in rejected:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"合格 {len(verdicts)} 条，退回 {len(rejected)} 条，未判 {len(pending)} 条")
    if pending:
        print("  未判：" + "、".join(pending[:10]) + (" ……" if len(pending) > 10 else ""))
    return 1 if rejected or pending else 0


def metrics(args) -> int:
    data = json.loads((args.out / VERDICTS).read_text(encoding="utf-8"))
    target = args.target or data["target"]
    result = tally(data["verdicts"], target)
    o = result["overall"]
    print(f"{target} 对比题 {o['n']} 条：胜 {o['wins']}、负 {o['losses']}、平 {o['ties']}；"
          f"胜率 {o['rate']}（去掉平局），含平局 {o['rate_with_ties']}")
    for r in result["by_opponent"]:
        print(f"  对 {r['name']}：{r['n']} 条，胜 {r['wins']} 负 {r['losses']} 平 {r['ties']}，胜率 {r['rate']}，含平局 {r['rate_with_ties']}")
    if args.out_metrics:
        args.out_metrics.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--bank", type=Path, required=True)
    p.add_argument("--crawl-dir", type=Path, required=True)
    p.add_argument("--lexicon", type=Path, required=True)
    p.add_argument("--target", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--batch-size", type=int, default=25)
    m = sub.add_parser("merge")
    m.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("metrics")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--target")
    s.add_argument("--out-metrics", type=Path)
    args = ap.parse_args(argv)
    return {"prepare": prepare, "merge": merge, "metrics": metrics}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
