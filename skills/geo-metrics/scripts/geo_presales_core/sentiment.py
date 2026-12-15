"""正向情感占比的唯一实现（Claim 信号口径，2026-09-20 定稿；2026-11-13 收成一份）。

claims-metrics（sentiment_sentences.py）、售前报告和监测基线的情感接入（attach_sentiment.py）
都调这里，不各写一份：

  * 最小单位 = 回答（地区 × 平台 × 题号 × 第几次） × 品牌 × claim × 方向；
  * 同一回答内同品牌、同 claim 文本、同方向只计 1 次（语义归一在抽取环节做，这里按文本兜底）；
    同一 Attribute 下不同 claim 各计一次；跨回答分别计数；
  * 只认正向、负向两种方向，不设中性；
  * 正向占比 = 正向信号 ÷（正向 + 负向）；
  * Profound 等权口径（2026-12-15）：任一汇总、品牌行、主题 × 品牌格、逐题，都先在每个平台内用该平台
    正向 + 负向信号算正向率、负向率，再对有信号的平台等权平均（升序排序后顺序累加，JS 同法）；
    无信号平台不补 0，全无信号显示「—」（记录为 None）；计数仍是各平台求和，范围不变；
  * 主题 × 品牌矩阵（theme_brand_matrix）和逐题正负计数（question_signal_counts）也在这里数，
    报告侧只负责装进切片（2026-12-14 从 attach_sentiment.py 挪来）。

报告页面里的多选筛选在浏览器里现算（report-engine.js），用同一套规则，由 check_engine_parity.js 对账。
"""
from __future__ import annotations

from .metrics import platform_mean

DIRECTIONS = ("positive", "negative")

# 进情感样本的意图类型（后端 diagnostic_intent 值），唯一一份。来源：shared/canonical-intent-mapping.md
# 「统计指标」列含情感的五类：发现 discovery、替代 alternatives、对比 competitor、评估 sentiment（题库写
# evaluation）、信任 trust。问题解决、交易、售后、验证、准确性、品类认知不进。
SENTIMENT_INTENTS = frozenset({"discovery", "alternatives", "competitor", "sentiment", "trust"})
_INTENT_ALIASES = {"evaluation": "sentiment"}


def _intent_code(intent) -> str:
    code = str(intent or "").strip().casefold().removeprefix("intent:").strip().replace(" ", "_")
    return _INTENT_ALIASES.get(code, code)


def is_sentiment_intent(intent) -> bool:
    """这个意图类型的题要不要做情感（题库值或后端值都认，大小写、intent: 前缀不敏感）。"""
    return _intent_code(intent) in SENTIMENT_INTENTS


def default_question_types(intent) -> str:
    """题库没写 question_types 时按意图补默认值；不做情感的意图返回空串。"""
    code = _intent_code(intent)
    if code not in SENTIMENT_INTENTS:
        return ""
    return "sentiment" if code in {"sentiment", "trust"} else "visibility,sentiment"


def norm_claim_text(text) -> str:
    """去重用的 claim 文本归一：压空白 + casefold。"""
    return " ".join(str(text or "").split()).casefold()


def answer_key(claim: dict) -> tuple:
    return (claim.get("region", ""), claim.get("platform", ""), claim.get("idx"), claim.get("repeat"))


def claim_signals(claims: list[dict], brands=None) -> list[dict]:
    """去重后的 Claim 信号（保留每个信号第一次出现的那条 claim）。brands 给了就只留这些品牌。"""
    wanted = set(brands) if brands is not None else None
    seen: set[tuple] = set()
    out = []
    for c in claims:
        brand = c.get("brand")
        direction = c.get("sentiment")
        if direction not in DIRECTIONS or (wanted is not None and brand not in wanted):
            continue
        key = (brand, answer_key(c), norm_claim_text(c.get("claim")), direction)
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def positive_share(pos: int, neg: int) -> str:
    """单一样本池的正向占比（合计口径）。等权口径用 platform_rates / rate_text。"""
    total = pos + neg
    return f"{pos / total * 100:.1f}%" if total else "—"


def platform_rates(by_platform: dict) -> dict:
    """{平台: (正, 负)} → 等权占比与参与平台数。只有正+负>0 的平台参与。"""
    pairs = list(by_platform.values())
    return {
        "pos": platform_mean((pos, pos + neg) for pos, neg in pairs),
        "neg": platform_mean((neg, pos + neg) for pos, neg in pairs),
        "platforms": sum(bool(pos + neg) for pos, neg in pairs),
    }


def rate_text(rate) -> str:
    """小数 → 「xx.x%」；None → 「—」。"""
    return "—" if rate is None else f"{rate * 100:.1f}%"


def brand_signal_stats(signals: list[dict], brands: list[str]) -> dict:
    """按品牌汇总信号：总数、正负、正向占比、跨平台等权、分平台、分 Attribute、分 Theme。"""
    per_platform: dict[tuple, dict] = {}
    per_attr: dict[tuple, int] = {}
    per_theme: dict[tuple, int] = {}
    for c in signals:
        brand, direction = c.get("brand"), c.get("sentiment")
        bucket = per_platform.setdefault((brand, c.get("platform", "")), {"pos": 0, "neg": 0})
        bucket["pos" if direction == "positive" else "neg"] += 1
        attr_key = (brand, c.get("attribute") or "", direction)
        per_attr[attr_key] = per_attr.get(attr_key, 0) + 1
        theme_key = (brand, c.get("theme") or "", direction)
        per_theme[theme_key] = per_theme.get(theme_key, 0) + 1

    stats = {}
    for brand in brands:
        pos = sum(v for (b, _a, s), v in per_attr.items() if b == brand and s == "positive")
        neg = sum(v for (b, _a, s), v in per_attr.items() if b == brand and s == "negative")
        eq = platform_rates({p: (v["pos"], v["neg"]) for (b, p), v in per_platform.items() if b == brand})
        stats[brand] = {
            "signal_total": pos + neg,
            "positive_signals": pos,
            "negative_signals": neg,
            # pos_rate_cross_platform 保留为同值兼容字段。
            "pos_rate": rate_text(eq["pos"]),
            "neg_rate": rate_text(eq["neg"]),
            "platforms_with_signal": eq["platforms"],
            "pos_rate_cross_platform": rate_text(eq["pos"]),
            "by_platform": {
                plat: {"positive": v["pos"], "negative": v["neg"],
                       "pos_rate": positive_share(v["pos"], v["neg"]),
                       "neg_rate": positive_share(v["neg"], v["pos"])}
                for (b, plat), v in sorted(per_platform.items()) if b == brand
            },
            "by_attribute": sorted(
                ({"attribute": a, "sentiment": s, "occurrence": v}
                 for (b, a, s), v in per_attr.items() if b == brand),
                key=lambda x: (-x["occurrence"], x["attribute"])),
            "by_theme": sorted(
                ({"theme": t, "sentiment": s, "occurrence": v}
                 for (b, t, s), v in per_theme.items() if b == brand),
                key=lambda x: (x["theme"], x["sentiment"])),
        }
    return stats


def theme_brand_matrix(claims: list[dict], brands: list[str]) -> dict:
    """Theme × 品牌矩阵：每格是该主题下的正负信号数、正向占比，以及信号数最多的 Attribute 作代表描述。

    主题顺序按 claims 里第一次出现；attribute → theme 是聚类 2 的全局映射（回装阶段保证唯一）。
    claims 传切片内的全部 claim，信号去重在这里做。
    """
    per_brand_attr: dict[tuple, int] = {}
    per_cell_platform: dict[tuple, dict] = {}   # (品牌, attribute) → {平台: [正, 负]}
    for c in claim_signals(claims, brands):
        key = (c.get("brand"), c.get("attribute") or "", c.get("sentiment"))
        per_brand_attr[key] = per_brand_attr.get(key, 0) + 1
        slot = 0 if c.get("sentiment") == "positive" else 1
        per_cell_platform.setdefault((c.get("brand"), c.get("attribute") or ""), {}) \
            .setdefault(c.get("platform", ""), [0, 0])[slot] += 1
    themes: list[str] = []
    attr_theme: dict = {}
    for c in claims:
        theme = c.get("theme")
        if theme and theme not in themes:
            themes.append(theme)
        attr_theme[c.get("attribute")] = theme
    matrix: dict[str, dict] = {theme: {} for theme in themes}
    for theme in themes:
        for brand in brands:
            rows = [(a, s, v) for (b, a, s), v in per_brand_attr.items()
                    if b == brand and attr_theme.get(a) == theme]
            if not rows:
                matrix[theme][brand] = {"pos": 0, "neg": 0, "top_attribute": "",
                                        "top_count": 0, "top_dir": "", "rate": "—", "neg_rate": "—"}
                continue
            top = max(rows, key=lambda r: (r[2], r[0]))
            pos = sum(v for _a, s, v in rows if s == "positive")
            neg = sum(v for _a, s, v in rows if s == "negative")
            cell_platform: dict[str, list] = {}
            for a in {r[0] for r in rows}:
                for plat, (pp, nn) in per_cell_platform.get((brand, a), {}).items():
                    acc = cell_platform.setdefault(plat, [0, 0])
                    acc[0] += pp
                    acc[1] += nn
            eq = platform_rates(cell_platform)
            matrix[theme][brand] = {
                "pos": pos, "neg": neg,
                "top_attribute": top[0], "top_count": top[2],
                "top_dir": "pos" if top[1] == "positive" else "neg",
                "rate": rate_text(eq["pos"]),
                "neg_rate": rate_text(eq["neg"]),
            }
    return {"themes": themes, "brands": list(brands), "matrix": matrix}


def question_signal_counts(claims: list[dict], brands: list[str]) -> dict:
    """逐题、逐品牌的正负信号数：{品牌: {(地区, 平台, 题号): [正, 负]}}。

    同一题按四种粒度各记一份，留空的维度表示池化：(地区, 平台, 题号)、(地区, "", 题号)、
    ("", 平台, 题号)、("", "", 题号)。平台是采集目录名，题号补零到 4 位。
    品牌按第一次出现的顺序排；没有信号的品牌不出现。
    """
    out: dict[str, dict] = {}
    for c in claim_signals(claims, brands):
        region, platform = c.get("region", ""), c.get("platform", "")
        qid = str(c.get("question_id") or "").zfill(4)
        slot = 0 if c.get("sentiment") == "positive" else 1
        table = out.setdefault(c.get("brand"), {})
        for key in ((region, platform, qid), (region, "", qid), ("", platform, qid), ("", "", qid)):
            table.setdefault(key, [0, 0])[slot] += 1
    return out


def question_signal_rates(claims: list[dict], brands: list[str]) -> dict:
    """逐题等权口径：{品牌: {(地区, 平台, 题号): {"pos": 小数|None, "neg": 小数|None, "counts": [正, 负]}}}。

    键的四种粒度同 question_signal_counts。池化平台（平台留空）时，先把每个平台内该题的正负数
    （池化地区则跨地区求和）算成该平台的正向率、负向率，再对有信号的平台等权平均；
    单平台键就是该平台自己的占比。counts 仍是求和计数。
    """
    per: dict[str, dict[tuple, dict[str, list]]] = {}
    for c in claim_signals(claims, brands):
        region, platform = c.get("region", ""), c.get("platform", "")
        qid = str(c.get("question_id") or "").zfill(4)
        slot = 0 if c.get("sentiment") == "positive" else 1
        table = per.setdefault(c.get("brand"), {})
        for key in ((region, platform, qid), (region, "", qid), ("", platform, qid), ("", "", qid)):
            table.setdefault(key, {}).setdefault(platform, [0, 0])[slot] += 1
    out: dict[str, dict] = {}
    for brand, table in per.items():
        out[brand] = {}
        for key, plats in table.items():
            eq = platform_rates({p: tuple(v) for p, v in plats.items()})
            out[brand][key] = {
                "pos": eq["pos"], "neg": eq["neg"],
                "counts": [sum(v[0] for v in plats.values()), sum(v[1] for v in plats.values())],
            }
    return out
