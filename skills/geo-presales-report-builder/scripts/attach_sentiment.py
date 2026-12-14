"""把 Claim 层情感判读结果接入 report-data.json 的情感板块。

读 geo-metrics `sentiment_sentences.py claims-assemble` 产出的 claims.json，按报告切片（国家 / 平台 / 主题）
装进每个切片的 sentiment 字段、明细列、抽屉面板和页面现算用的 facts。

计数和占比全部在 geo-metrics `geo_presales_core/sentiment.py`：Claim 信号去重、正向 ÷（正向 + 负向）、
跨平台等权、主题 × 品牌矩阵、逐题正负计数。本脚本只决定装到哪个切片、哪个字段，不自己数。
2026-12-14 删除句级降级路径（判读句 labels、prep_sentiment_handoff.py），只剩 Claim 层一条路。

用法：
    python3 attach_sentiment.py --report report-data.json --claims claims.json \
        --brands "Bewinch,Coway,Sterra,Novita,Waterdrop" --target Bewinch \
        --out report-data.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

SKILLS_ROOT = Path(os.environ.get(
    "GEO_PRESALES_SKILLS_ROOT", str(Path(__file__).resolve().parents[2])))
JUDGE_SCRIPTS = SKILLS_ROOT / "geo-metrics" / "scripts"
if str(JUDGE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(JUDGE_SCRIPTS))
from geo_presales_core.sentiment import (  # noqa: E402
    brand_signal_stats, claim_signals, norm_claim_text, positive_share,
    question_signal_counts, theme_brand_matrix)

# 报告平台显示名 → 采集目录里的平台名
from geo_presales_core.platforms import LABEL_TO_DIR as _LABEL_TO_DIR  # noqa: E402

# 展示名 → 采集目录名，取 geo-metrics 平台登记表
PLATFORM_INTERNAL = dict(_LABEL_TO_DIR)

def clean_text(value: str) -> str:
    """去掉 markdown 记号，判读句里常见 **加粗**、无序列表符与反引号。"""
    text = str(value or "")
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"^\s*[-*+]\s+", "", text)
    text = re.sub(r"^\s*#+\s*", "", text)
    return re.sub(r"\s+", " ", text).strip()


def load_claims_file(path) -> list[dict]:
    """读 Claim 层产物（geo-metrics sentiment_sentences.py claims-assemble 的输出）。"""
    if path is None:
        return []
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    claims = payload.get("claims") if isinstance(payload, dict) else payload
    if not isinstance(claims, list):
        raise SystemExit(f"{path} 应为 claims 数组，或 {{\"claims\": [...]}}")
    return claims


def _norm_qid_repeat(value) -> tuple[str, int | None]:
    """Split detail/report question id into (base question_id, repeat)."""
    text = str(value or "").strip()
    match = re.fullmatch(r"(\d+)(?:-r(\d+))?", text)
    if not match:
        return text, None
    return match.group(1).zfill(4), int(match.group(2)) if match.group(2) is not None else None


def _qid_with_repeat(question_id, repeat) -> str:
    qid = str(question_id or "").strip()
    if qid.isdigit():
        qid = qid.zfill(4)
    if repeat is None:
        return qid
    return f"{qid}-r{int(repeat):02d}"


def _answer_key_text(region, platform, question_id, repeat) -> str:
    return f"{region}|{platform}|{_qid_with_repeat(question_id, repeat)}"


def _rate_value(value) -> float:
    """「77.8%」→ 77.8；「—」/None → -1（排最后）。"""
    try:
        return float(str(value).rstrip("%"))
    except (TypeError, ValueError):
        return -1.0

def build_claims_sentiment(claims: list[dict], brands: list[str], target: str) -> dict | None:
    """一个切片的情感块。claims 传已按切片过滤的全部 claim。

    口径（Claim 信号去重、正向占比、跨平台等权、主题矩阵）都在 geo-metrics core sentiment.py，
    这里只把它的结果排成报告字段。
    """
    if not claims:
        return None

    signals = claim_signals(claims, brands)
    brand_stats = brand_signal_stats(signals, brands)
    per_answer: dict[str, list] = {}
    for c in signals:
        answer_id = str(c.get('idx'))
        if c.get('repeat') is not None:
            answer_id = f"{answer_id}-r{int(c.get('repeat')):02d}"
        per_answer.setdefault(f"{c.get('region','')}|{c.get('platform','')}|{answer_id}", []).append({
            "brand": c.get("brand"),
            "claim": c.get("claim"),
            "attribute": c.get("attribute"),
            "theme": c.get("theme"),
            "sentiment": c.get("sentiment"),
            "evidence_text": c.get("evidence_text"),
            "question_id": c.get("question_id"),
        })

    target_stats = brand_stats.get(target, {})

    def claim_groups(direction: str) -> list[dict]:
        """目标品牌在该切片的观点组：label 取 Attribute，count 取去重信号数，
        并挂一条最有代表性的证据句（取该 Attribute 下第一条带 evidence_text 的 claim）。"""
        evidence_by_attr: dict[str, dict] = {}
        for c in claims:
            if c.get("brand") != target or c.get("sentiment") != direction:
                continue
            attr = c.get("attribute") or ""
            if attr in evidence_by_attr:
                continue
            text = str(c.get("evidence_text") or "").strip()
            if not text:
                continue
            evidence_by_attr[attr] = {
                "sentence": text,
                "region": c.get("region"),
                "platform": c.get("platform"),
                "question_id": c.get("question_id"),
            }
        rows = [a for a in target_stats.get("by_attribute", []) if a.get("sentiment") == direction]
        out = []
        for a in rows:
            attr = a.get("attribute") or ""
            out.append({"label": attr, "count": a.get("occurrence", 0),
                        "evidence": evidence_by_attr.get(attr, {})})
        return out

    return {
        "metric_basis": "claim_signals",
        "summary": {
            "total": target_stats.get("signal_total", 0),
            "pos": target_stats.get("positive_signals", 0),
            "neu": 0,
            "neg": target_stats.get("negative_signals", 0),
            "pos_rate": target_stats.get("pos_rate", "—"),
            "neg_rate": "—" if target_stats.get("pos_rate") in (None, "—")
                        else positive_share(target_stats.get("negative_signals", 0),
                                  target_stats.get("positive_signals", 0)),
            "pos_rate_cross_platform": target_stats.get("pos_rate_cross_platform", "—"),
            "platforms_with_signal": target_stats.get("platforms_with_signal", 0),
        },
        "claims": {"pos": claim_groups("positive"), "neg": claim_groups("negative")},
        # 品牌情感占比表（columns/rows），verify 要求存在；
        # 每条品牌的正负信号数取自同一份 per_brand_attr 聚合，保证与 summary 自洽。
        # 2026-11-27 Suda：同一模块内按正向占比从大到小排（原来是可见度提及率顺序），
        # 无信号品牌按「—」排最后；目标品牌带 ★。
        "matrix": {
            "columns": ["正向率", "正向信号", "负向信号"],
            "rows": [
                {"brand": b, "target": b == target,
                 "values": [brand_stats[b]["pos_rate"],
                            str(brand_stats[b]["positive_signals"]),
                            str(brand_stats[b]["negative_signals"])]}
                for b in sorted((b for b in brands if b in brand_stats),
                                key=lambda b: (-_rate_value(brand_stats[b].get("pos_rate")), b))
            ],
        },
        "by_brand": brand_stats,
        "theme_matrix": theme_brand_matrix(claims, brands),
        "answer_sentiment": per_answer,
    }


def empty_sentiment(brands: list[str], target: str) -> dict:
    """切片里没有任何 claim 时的占位块：结构与 verify / 渲染要求一致，数字全是 0 和「—」。"""
    return {
        "summary": {"total": 0, "pos": 0, "neu": 0, "neg": 0, "pos_rate": "—", "neg_rate": "—"},
        "claims": {"pos": [], "neg": []},
        "matrix": {"columns": ["正向占比"],
                   "rows": [{"brand": b, "target": b == target, "values": ["—"]} for b in brands]},
        "theme_matrix": None,
        "by_brand": {b: {"positive": 0, "negative": 0, "pos_rate": "—"} for b in brands},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="把 Claim 层情感判读结果接入报告数据")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--claims", type=Path, required=True,
                        help="Claim 层产物（geo-metrics sentiment_sentences.py claims-assemble 输出）")
    parser.add_argument("--brands", required=True, help="逗号分隔的展示品牌")
    parser.add_argument("--target", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    brands = [b.strip() for b in args.brands.split(",") if b.strip()]
    claims = load_claims_file(args.claims)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    meta = report.get("meta", {})

    # question_id → 主题；claims 里的 question_id 是补零字符串，meta.questions 用整数
    topic_of = {f"{int(q['qid']):04d}": q.get("topic") for q in meta.get("questions", [])}
    # 意图类型切片（topic 位写「类型:发现」）按题的意图类型过滤（2026-11-07 修：之前按主题名比对，类型切片情感全空）
    type_prefix = meta.get("type_topic_prefix") or "类型:"
    label_of = {f"{int(q['qid']):04d}": q.get("intent") for q in meta.get("questions", [])}
    # question_id → 后端 diagnostic_intent；情感列只回写「sentiment 适用范围」的题
    # （口径 shared/canonical-intent-mapping.md：discovery / competitor / sentiment，
    # 对应中文 发现 / 竞品 / 评价），验证 / 准确性 / 品类认知题显示「—」。
    intent_of = {f"{int(q['qid']):04d}": q.get("diagnostic_intent")
                 for q in meta.get("questions", [])}
    SENTIMENT_INTENTS = {"discovery", "competitor", "sentiment"}
    print(f"Claim 层聚合：{len(claims)} 条 claim（Claim 信号口径，回答内按 semantic claim 去重 + 跨平台等权）")

    def make_predicate(region: str, platform_display: str, topic: str):
        internal = PLATFORM_INTERNAL.get(platform_display) if platform_display else None
        def predicate(claim: dict) -> bool:
            if region and claim.get("region") != region:
                return False
            if internal and claim.get("platform") != internal:
                return False
            qid = str(claim.get("question_id"))
            if topic.startswith(type_prefix):
                if label_of.get(qid) != topic[len(type_prefix):]:
                    return False
            elif topic and topic_of.get(qid) != topic:
                return False
            return True
        return predicate

    for key, slice_value in report["slices"].items():
        region, platform_display, topic = (key.split("|") + ["", "", ""])[:3]
        predicate = make_predicate(region, platform_display, topic)
        slice_value["sentiment"] = build_claims_sentiment(
            [c for c in claims if predicate(c)], brands, args.target) or empty_sentiment(brands, args.target)

    headline = report["slices"].get("||")
    if headline:
        print(f"头部聚合口径：{headline['sentiment'].get('metric_basis') or '无信号'}")

    # 明细表「正向情感占比」列（目标品牌）与抽屉「品牌对比」（展示品牌）：按切片粒度取逐题正负信号数。
    # 单 region+单平台切片 → 只算该 (region, platform, qid)；混合切片 → 池化该维度。
    # 计数在 geo-metrics question_signal_counts，口径同情感模块（Claim 信号，回答内去重）。
    per_question = question_signal_counts(claims, brands)
    target_counts = (per_question.get(args.target)
                     or question_signal_counts(claims, [args.target]).get(args.target, {}))

    filled_records = 0
    for slice_key, slice_value in report["slices"].items():
        region, platform_display, _ = (slice_key.split("|") + ["", "", ""])[:3]
        internal = (PLATFORM_INTERNAL.get(platform_display) or "") if platform_display else ""
        for rec in slice_value.get("records", []):
            qid_str = str(rec["qid"]).zfill(4)
            if intent_of.get(qid_str) not in SENTIMENT_INTENTS:
                rec["sentiment"] = None
                continue
            key = (region, internal, qid_str)
            pos_n, neg_n = target_counts.get(key, (0, 0))
            if pos_n + neg_n > 0:
                rec["sentiment"] = positive_share(pos_n, neg_n)
                filled_records += 1
            else:
                rec["sentiment"] = None
            if per_question:
                rec["brand_sentiment"] = {
                    brand: positive_share(*table[key])
                    for brand, table in per_question.items() if key in table
                }

    # 抽屉「品牌情感」面板：按单条回答（region|平台显示名|qid）挂每个品牌的
    # 正/负观点与依据句，直接从 claims 取。
    def fill_drawer(payload_by_answer: dict[str, dict]) -> None:
        for detail_key, detail_value in report.get("details", {}).items():
            region, platform_display, qid = (detail_key.split("|") + ["", "", ""])[:3]
            internal = PLATFORM_INTERNAL.get(platform_display) if platform_display else None
            if not (region and internal and qid):
                continue
            base_qid, repeat = _norm_qid_repeat(qid)
            detail_value["sentiment"] = payload_by_answer.get(
                _answer_key_text(region, internal, base_qid, repeat), {"brands": []})

    if claims:
        grouped: dict[str, dict[str, dict]] = defaultdict(
            lambda: defaultdict(lambda: {"pos_claims": [], "neg_claims": []}))
        for c in claim_signals(claims, brands):
            brand, direction = c.get("brand"), c.get("sentiment")
            answer_key = _answer_key_text(c.get('region', ''), c.get('platform', ''),
                                          c.get('question_id', ''), c.get('repeat'))
            bucket = "pos_claims" if direction == "positive" else "neg_claims"
            grouped[answer_key][brand][bucket].append({
                # 抽屉展示具体的 claim（逐回答的观点），attribute 另存备查
                "label": c.get("claim") or "",
                "claim": c.get("claim") or "",
                "attribute": c.get("attribute") or "",
                "sentence": clean_text(c.get("evidence_text") or ""),
            })
        fill_drawer({
            key: {"brands": [dict(entry, brand=brand) for brand, entry in per_brand.items()]}
            for key, per_brand in grouped.items()})

    # 页面多选筛选用的 Claim 事实（report-engine.js 按与 build_claims_sentiment / 明细列同一套规则现算）
    if claims and isinstance(report.get("facts"), dict):
        report["facts"]["claims"] = [{
            "r": c.get("region", ""), "p": c.get("platform", ""),
            "k": f"{c.get('idx')}|{c.get('repeat')}",
            "q": int(str(c.get("question_id") or "0") or 0),
            "b": c.get("brand"), "t": norm_claim_text(c.get("claim")),
            "d": c.get("sentiment") or "", "a": c.get("attribute") or "", "h": c.get("theme") or "",
            **({"e": str(c.get("evidence_text") or "").strip()}
               if c.get("brand") == args.target and str(c.get("evidence_text") or "").strip() else {}),
        } for c in claims]
        report["facts"]["sentiment"] = {
            "brands": brands, "target": args.target,
            "record_qids": [int(q) for q, intent in intent_of.items() if intent in SENTIMENT_INTENTS],
            "platform_internal": PLATFORM_INTERNAL,
        }

    meta["sentiment_claims_status"] = "complete"
    meta["sentiment_brands"] = brands
    meta["sentiment_note"] = (
        "情感判读了 %d 个品牌；情感模块与可见度用同一品牌集，未判读的品牌显示 —。"
        "正向率 = 正向Claim 信号 ÷（正向 + 负向Claim 信号），排除中性。" % len(brands))
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    head = report["slices"].get("||", report["slices"][next(iter(report["slices"]))])
    print(f"情感已接入 {len(report['slices'])} 个切片；头部切片（全部地区/全部平台/全部主题）：")
    head_sent = head["sentiment"]
    for brand in brands:
        row = (head_sent.get("by_brand") or {}).get(brand)
        if row and "positive_signals" in row:
            print(f"  {brand:12s} 正 {row['positive_signals']:>3}  负 {row['negative_signals']:>3}"
                  f"  正向率 {row['pos_rate']}（跨平台等权 {row['pos_rate_cross_platform']}，"
                  f"有信号平台 {row['platforms_with_signal']} 个）")
    print(f"写出 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
