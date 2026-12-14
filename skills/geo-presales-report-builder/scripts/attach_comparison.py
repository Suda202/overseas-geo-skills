#!/usr/bin/env python3
"""把对比题胜率接进 report-data.json（2026-12-14）。

判读在 geo-metrics comparison_verdicts.py（模型判、脚本校验），计数在 geo-metrics core comparison.tally；
本脚本只装字段：
  * 每个切片写 ``comparison``（tally 结果；切片里没有对比回答时为 None）；
  * ``facts.comparisons`` 逐条写判读，供页面多选现算（report-engine.js winRate，check_engine_parity.js 对账）；
  * ``details[区域|平台显示名|题号-rNN].comparison`` 写这条回答 AI 推荐了谁和原句，抽屉里展示；
  * ``meta.comparison_enabled``。

用法：
    python3 attach_comparison.py --report report-data.json --verdicts comparison-verdicts.json --out report-data.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SKILLS_ROOT = Path(os.environ.get("GEO_PRESALES_SKILLS_ROOT", str(Path(__file__).resolve().parents[2])))
if str(SKILLS_ROOT / "geo-metrics" / "scripts") not in sys.path:
    sys.path.insert(0, str(SKILLS_ROOT / "geo-metrics" / "scripts"))
from geo_presales_core.comparison import outcome_of, tally  # noqa: E402
from geo_presales_core.platforms import LABEL_TO_DIR  # noqa: E402

DIR_TO_LABEL = {}
for _label, _dir in LABEL_TO_DIR.items():
    DIR_TO_LABEL.setdefault(_dir, _label)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把对比题胜率接入报告数据")
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--verdicts", type=Path, required=True, help="geo-metrics comparison_verdicts.py merge 的输出")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    report = json.loads(args.report.read_text(encoding="utf-8"))
    data = json.loads(args.verdicts.read_text(encoding="utf-8"))
    target, verdicts = data["target"], data["verdicts"]
    meta = report.setdefault("meta", {})
    labels = set(meta.get("platforms") or [])
    qmeta = {int(q["qid"]): q for q in meta.get("questions") or []}
    type_prefix = meta.get("type_topic_prefix") or "类型:"

    rows = []
    for v in verdicts:
        label = DIR_TO_LABEL.get(v["platform"], v["platform"])
        qid = int(v["question_id"])
        if label not in labels or qid not in qmeta:
            raise SystemExit(f"判读 {v['key']} 对不上报告（平台 {label} 或题号 {qid} 不在 meta 里），先确认用的是同一份题库和采集")
        rows.append({**v, "label": label, "qid": qid})

    for key, slice_value in report.get("slices", {}).items():
        region, platform, topic = (key.split("|") + ["", "", ""])[:3]
        picked = [r for r in rows
                  if (not region or r["region"] == region) and (not platform or r["label"] == platform)
                  and (not topic or (qmeta[r["qid"]].get("intent") == topic[len(type_prefix):]
                                     if topic.startswith(type_prefix) else qmeta[r["qid"]].get("topic") == topic))]
        slice_value["comparison"] = tally(picked, target) if picked else None

    if isinstance(report.get("facts"), dict):
        report["facts"]["comparisons"] = [{"r": r["region"], "p": r["label"], "q": r["qid"], "o": r["opponent"],
                                           "w": outcome_of(r["winner"], target)} for r in rows]
        report["facts"]["comparison_target"] = target

    filled = 0
    details = report.get("details") or {}
    for r in rows:
        # 详情键用采集文件名：多次采集是 0003-r01，单次采集是 0003
        base = f"{r['region']}|{r['label']}|{r['qid']:04d}"
        entry = details.get(f"{base}-r{int(r['repeat']):02d}")
        if entry is None and int(r["repeat"]) == 1:
            entry = details.get(base)
        if entry is not None:
            entry["comparison"] = {"winner": r["winner"], "opponent": r["opponent"], "quote": r.get("quote") or "",
                                   "outcome": outcome_of(r["winner"], target)}
            filled += 1
    meta["comparison_enabled"] = bool(rows)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    head = (report.get("slices") or {}).get("||") or {}
    o = (head.get("comparison") or {}).get("overall") or tally(rows, target)["overall"]
    print(f"胜率已接入：{len(rows)} 条判读，回答详情 {filled} 条；全部切片 胜 {o['wins']} 负 {o['losses']} 平 {o['ties']}，"
          f"胜率 {o['rate']}，含平局 {o['rate_with_ties']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
