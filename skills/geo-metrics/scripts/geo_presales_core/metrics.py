from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP

from .config import all_objects
from .deterministic import SOURCE_TYPES
from .shopping import compute_shopping_metrics
from .util import display_domain, sha256_obj


INTENT_PRIORITY = {"decision": 0, "comparison": 1, "recommendation": 2}


def _percent(numerator: int, denominator: int, digits: int = 0) -> dict:
    if denominator == 0:
        return {"numerator": numerator, "denominator": denominator, "raw": None, "display": "—"}
    raw = Decimal(numerator) / Decimal(denominator)
    quant = Decimal("1") if digits == 0 else Decimal("1." + "0" * digits)
    display_value = (raw * Decimal(100)).quantize(quant, rounding=ROUND_HALF_UP)
    display_number = format(display_value, "f").rstrip("0").rstrip(".") if digits else str(int(display_value))
    return {"numerator": numerator, "denominator": denominator, "raw": float(raw), "display": display_number + "%"}


def _average(values: list[int], digits: int = 1) -> dict:
    if not values:
        return {"numerator": 0, "denominator": 0, "raw": None, "display": "—"}
    raw = Decimal(sum(values)) / Decimal(len(values))
    quant = Decimal("1." + "0" * digits)
    displayed = raw.quantize(quant, rounding=ROUND_HALF_UP)
    return {"numerator": sum(values), "denominator": len(values), "raw": float(raw), "display": f"#{displayed}"}


def _valid_answers(answers_doc: dict) -> list[dict]:
    """指标样本 = 全部有效回答。

    不再按 ``selected_for_report`` 过滤：那个字段的含义是「每题展示哪一条」，属于呈现选择，
    不该同时决定算哪一条。重复采集时每题有 N 条有效回答，N 条全部进分母——只取一条会丢掉
    重复采集的意义（15 次里提到 3 次，与只测 1 次提到 1 次不是一回事）。
    代表样本仍由 ``selected_for_report`` 标记，供明细展示与任务生成使用。
    """
    return [item for item in answers_doc["answers"] if item["validity"] == "valid"]


def _object(answer: dict, object_id: str) -> dict:
    return next(item for item in answer["objects"] if item["object_id"] == object_id)


def _diagnostic_intents(answer: dict) -> set[str]:
    values = answer.get("diagnostic_intents")
    if isinstance(values, list):
        return {str(value).strip() for value in values if str(value).strip()}
    value = str(answer.get("diagnostic_intent") or "").strip()
    return {value} if value else set()


def _metric_scopes(answer: dict) -> set[str]:
    values = answer.get("metric_scopes")
    if isinstance(values, list):
        return {str(value).strip() for value in values if str(value).strip()}
    value = str(values or "").strip()
    return {value} if value else set()


def _is_formal_visibility_answer(answer: dict) -> bool:
    """正式可见度样本 = **Discovery 意图**（Suda 2026-09-16 裁定）。

    只按「分析类型含 visibility」判定会多收品类认知题——本题库里 2 道
    category_awareness 题带着 `visibility,sentiment`，而那 2 道按
    `canonical-intent-mapping.md`「报告侧正式 Visibility 指标只使用 Discovery」
    不应进入可见度。诊断意图是权威判据。

    `analysis_type` 只作为意图缺失时（旧数据）的回落，不再单独决定样本资格。

    | 诊断意图 | 是否进正式可见度 |
    |---|---|
    | discovery | 是 |
    | competitor / evaluation / case category_awareness / accuracy / verification | 否 |
    """
    intents = _diagnostic_intents(answer)
    if intents:
        return "discovery" in intents
    analysis_type = str(answer.get("analysis_type") or "").strip().casefold()
    if analysis_type:
        return "visibility" in {part.strip() for part in analysis_type.split(",") if part.strip()}
    return answer.get("question_type") == "generic"


def _is_sentiment_answer(answer: dict) -> bool:
    """情绪样本口径：`analysis_type` 中**包含** sentiment 即计入。

    canonical-intent-mapping 要求「后端已标记为 Sentiment 的样本必须进入 M05 评价/情绪聚合」，
    因此 Discovery 的 `visibility,sentiment` 必须计入；按精确相等比较会整批漏掉。
    """
    analysis_type = str(answer.get("analysis_type") or "").strip().casefold()
    if analysis_type:
        return "sentiment" in {part.strip() for part in analysis_type.split(",") if part.strip()}
    # Legacy payloads did not carry analysis_type. Explicit sentiment scope
    # markers remain a compatibility fallback only when that field is absent.
    scopes = _metric_scopes(answer)
    if "sentiment" in scopes:
        return True
    intents = _diagnostic_intents(answer)
    if "sentiment" in intents:
        return True
    return not intents and not scopes and answer.get("question_type") == "branded"


def _benchmark(objects: list[dict], values: dict[str, dict], higher_is_better: bool) -> dict:
    competitors = [obj for obj in objects if obj["role"] == "competitor" and values[obj["object_id"]]["raw"] is not None]
    if not competitors:
        return {"best_value": None, "selected_competitor_id": None, "tied_competitor_ids": [], "display": "—"}
    key = max if higher_is_better else min
    best = key(values[obj["object_id"]]["raw"] for obj in competitors)
    tied = [obj for obj in competitors if values[obj["object_id"]]["raw"] == best]
    tied.sort(key=lambda obj: obj["display_order"])
    selected = tied[0]
    return {
        "best_value": best,
        "selected_competitor_id": selected["object_id"],
        "selected_competitor_name": selected["canonical_name"],
        "tied_competitor_ids": [obj["object_id"] for obj in tied],
        "display": values[selected["object_id"]]["display"],
    }


def _opportunity_sort_key(item: dict):
    intent = INTENT_PRIORITY[item["funnel_intent"]]
    if item["bucket"] == "priority_improve":
        return (intent, item["generation_sequence"])
    if item["bucket"] == "continue_optimize":
        return (intent, 0 if not item["mentioned"] else 1, -(item["report_rank"] or 999), item["generation_sequence"])
    return (intent, item["report_rank"] or 999, item["generation_sequence"])


def visibility_answers(config: dict, valid_answers: list[dict]) -> list[dict]:
    """提及类指标（提及率、排名、声量份额、平均提及位置、问题机会）的样本。

    缺省只用 Discovery（后端与上传 CSV 口径）。``config["visibility_intent_groups"]`` 给出按顺序回退的
    意图组，取第一组有样本的：售前 HTML 报告从 2026-11-23 起传全部意图类型（Suda 裁定，推翻
    11-11 只看发现＋替代），题面点名品牌的题由看报告的人按主题、意图类型筛选排除。
    """
    groups = config.get("visibility_intent_groups")
    if not groups:
        return [item for item in valid_answers if _is_formal_visibility_answer(item)]
    for group in groups:
        wanted = {str(value) for value in group}
        picked = [item for item in valid_answers if _diagnostic_intents(item) & wanted]
        if picked:
            return picked
    return []


def question_object_stats(valid_answers: list[dict], objects: list[dict]) -> list[dict]:
    """一道题（或任意一小组回答）里每个纳入对象的读数，不按意图筛样本，逐题明细用。

    提及率 = 提及该对象的回答 ÷ 有效回答；声量 = 该对象提及回答数 ÷ 提及任一纳入品牌的回答数；
    平均位置只算有名次的提及；引用份额 = 指向该对象官网的引用次数 ÷ 全部引用次数（未去重）；
    引用率 = 正文至少引用一次该对象官网的回答 ÷ 有效回答。
    """
    n = len(valid_answers)
    counts: Counter = Counter()
    rank_sum: dict[str, float] = defaultdict(float)
    rank_n: Counter = Counter()
    own_cites: Counter = Counter()
    cited_answers: Counter = Counter()
    citation_total = 0
    object_ids = {obj["object_id"] for obj in objects}
    branded_answers = 0
    for answer in valid_answers:
        citation_total += len(answer["citations"])
        owners = set()
        for citation in answer["citations"]:
            owner = citation.get("matched_official_object_id")
            if owner:
                own_cites[owner] += 1
                owners.add(owner)
        for owner in owners:
            cited_answers[owner] += 1
        mentioned = [item for item in answer["objects"]
                     if item["mentioned"] and item["object_id"] in object_ids]
        branded_answers += bool(mentioned)
        for item in mentioned:
            counts[item["object_id"]] += 1
            if item.get("report_rank"):
                rank_sum[item["object_id"]] += item["report_rank"]
                rank_n[item["object_id"]] += 1
    return [
        {
            "object_id": obj["object_id"],
            "name": obj["canonical_name"],
            "role": obj["role"],
            "mention_count": counts[obj["object_id"]],
            "mention_rate": counts[obj["object_id"]] / n if n else None,
            "share_of_voice": counts[obj["object_id"]] / branded_answers if branded_answers else None,
            "average_rank": rank_sum[obj["object_id"]] / rank_n[obj["object_id"]] if rank_n[obj["object_id"]] else None,
            "citation_share": own_cites[obj["object_id"]] / citation_total if citation_total else None,
            "citation_rate": cited_answers[obj["object_id"]] / n if n else None,
        }
        for obj in objects
    ]


def compute_metrics(config: dict, question_bank: dict, answers_doc: dict) -> dict:
    valid_answers = _valid_answers(answers_doc)
    discovery = visibility_answers(config, valid_answers)
    # 引用默认统计全部有效回答（Suda 2026-11-10：统计层全部类型都算，展示哪一批由报告决定）。
    # 报告要和提及率同一批回答比时传 config["citation_scope"] = "visibility"（售前核心洞察、上传 CSV 影子审计）。
    cite_answers = discovery if config.get("citation_scope") == "visibility" else valid_answers
    sentiment_answers = [item for item in valid_answers if _is_sentiment_answer(item)]
    target_id = config["target_object_id"]

    object_metrics = {}
    mention_values = {}
    rank_values = {}
    mention_counts = {}
    mentioned_ids = set()
    for obj in all_objects(config):
        included = [answer for answer in discovery if _object(answer, obj["object_id"])["mentioned"]]
        mention_counts[obj["object_id"]] = len(included)
        mention_values[obj["object_id"]] = _percent(len(included), len(discovery))
        mention_values[obj["object_id"]]["included_answer_ids"] = [item["answer_id"] for item in included]
        mentioned_ids.update(mention_values[obj["object_id"]]["included_answer_ids"])
        ranks = [_object(answer, obj["object_id"])["report_rank"] for answer in included]
        rank_values[obj["object_id"]] = _average(ranks)
        rank_values[obj["object_id"]]["included_answer_ids"] = [item["answer_id"] for item in included]

    voice_values = {object_id: _percent(count, len(mentioned_ids)) for object_id, count in mention_counts.items()}
    linked_values = {}
    for obj in all_objects(config):
        object_id = obj["object_id"]
        mentioned_answers = [answer for answer in discovery if _object(answer, object_id)["mentioned"]]
        linked = [
            answer for answer in mentioned_answers
            if any(citation.get("matched_official_object_id") == object_id for citation in answer["citations"])
        ]
        # 带官网的提及率（2026-09-29，对应 Aleyda Solis 三层框架的「带链接的引用率」）：
        # 被提及的 Discovery 回答里，正文至少引用一次该对象官网的比例。分母是「提及」而不是
        # 全部回答——它回答「提到了品牌时，AI 有没有拿官网当依据」，与引用份额（官网引用
        # 次数 ÷ 全部引用次数）是两个问题。未提及但引用了官网的回答属于「被检索未提及」，不在此列。
        linked_values[object_id] = _percent(len(linked), len(mentioned_answers))
        linked_values[object_id]["included_answer_ids"] = [item["answer_id"] for item in linked]
        linked_values[object_id]["unlinked_answer_ids"] = [
            item["answer_id"] for item in mentioned_answers if item not in linked
        ]
    for obj in all_objects(config):
        object_metrics[obj["object_id"]] = {
            "object_id": obj["object_id"],
            "name": obj["canonical_name"],
            "role": obj["role"],
            "mention_rate": mention_values[obj["object_id"]],
            "share_of_voice": voice_values[obj["object_id"]],
            "average_rank": rank_values[obj["object_id"]],
            "linked_mention_rate": linked_values[obj["object_id"]],
            # 该对象官网引用次数 ÷ 引用样本的全部引用次数（未去重），与目标的 official_share 同一公式
            "citation_share": _percent(
                sum(1 for answer in cite_answers for citation in answer["citations"]
                    if citation.get("matched_official_object_id") == obj["object_id"]),
                sum(len(answer["citations"]) for answer in cite_answers)),
        }

    mentioned_target = [answer for answer in sentiment_answers if _object(answer, target_id)["mentioned"]]
    resolved_sentiments = [
        _object(answer, target_id)["sentiment"]
        for answer in mentioned_target
        if _object(answer, target_id)["sentiment_status"] == "accepted"
    ]
    unresolved_sentiment_ids = [
        answer["answer_id"] for answer in mentioned_target
        if _object(answer, target_id)["sentiment_status"] != "accepted"
    ]
    sentiment_counts = Counter(resolved_sentiments)
    positive_ratio = _percent(sentiment_counts["positive"], sentiment_counts["positive"] + sentiment_counts["negative"])
    expression_distribution = {
        label: _percent(sentiment_counts[label], len(resolved_sentiments))
        for label in ("positive", "neutral", "negative")
    }

    raw_citations = [citation for answer in cite_answers for citation in answer["citations"]]
    official_raw = [citation for citation in raw_citations if citation.get("matched_official_object_id") == target_id]
    official_share = _percent(len(official_raw), len(raw_citations))
    official_share["included_citation_ids"] = [item["raw_citation_id"] for item in official_raw]
    official_share["all_citation_ids"] = [item["raw_citation_id"] for item in raw_citations]

    # 官网引用率（Citation Rate，Suda 2026-10-08）：正文至少引用一次目标官网的回答数 ÷ 有效
    # Discovery 回答数。按回答计票，一条回答引用多次也只算一次；与引用份额（按次数计票）、
    # 带官网的提及率（分母是被提及的回答）是三个不同的数，不得互相换算或混名。
    official_cited = [
        answer for answer in cite_answers
        if any(citation.get("matched_official_object_id") == target_id for citation in answer["citations"])
    ]
    official_citation_rate = _percent(len(official_cited), len(cite_answers))
    official_citation_rate["included_answer_ids"] = [item["answer_id"] for item in official_cited]

    # 来源类别份额与官网引用份额同口径：未去重引用次数 ÷ 未去重引用总数（2026-10-20）。
    # 去重只用于下面「有多少个不同来源」的计数，不进任何份额的分子分母。
    source_counts = Counter(item["source_type"] for item in raw_citations)
    source_distribution = {
        source_type: {
            **_percent(source_counts[source_type], len(raw_citations)),
            "label": label,
        }
        for source_type, label in SOURCE_TYPES.items()
    }

    deduped = {}
    for answer in cite_answers:
        for citation in answer["citations"]:
            canonical = citation.get("canonical_url")
            if canonical:
                deduped.setdefault((answer["answer_id"], canonical), citation)

    domain_answers: dict[str, set[str]] = defaultdict(set)
    page_answers: dict[str, set[str]] = defaultdict(set)
    official_pages: dict[str, set[str]] = defaultdict(set)
    for (answer_id, canonical_url), citation in deduped.items():
        domain = display_domain(citation.get("host") or "", citation.get("registrable_domain"))
        if domain:
            domain_answers[domain].add(answer_id)
        page_answers[canonical_url].add(answer_id)
        if citation.get("matched_official_object_id") == target_id:
            official_pages[canonical_url].add(answer_id)
    top_domains = [
        {"domain": domain, "answer_count": len(answer_ids)}
        for domain, answer_ids in sorted(domain_answers.items(), key=lambda pair: (-len(pair[1]), pair[0]))[:8]
    ]
    top_pages = [
        {"url": url, "answer_count": len(answer_ids)}
        for url, answer_ids in sorted(page_answers.items(), key=lambda pair: (-len(pair[1]), pair[0]))[:8]
    ]
    brand_official_pages = [
        {"url": url, "answer_count": len(answer_ids)}
        for url, answer_ids in sorted(official_pages.items(), key=lambda pair: (-len(pair[1]), pair[0]))[:8]
    ]

    opportunities = {"priority_improve": [], "continue_optimize": [], "stable": []}
    for answer in discovery:
        target = _object(answer, target_id)
        if not target["mentioned"]:
            bucket = "priority_improve"
            reason = "target_absent_commercial_intent"
        elif target["report_rank"] >= 4:
            bucket = "continue_optimize"
            reason = "target_rank_four_or_later"
        else:
            bucket = "stable"
            reason = "target_rank_one_to_three"
        opportunities[bucket].append({
            "question_id": answer["question_id"],
            "answer_id": answer["answer_id"],
            "question_text": answer["question_text"],
            "question_zh": answer.get("question_zh"),
            "funnel_intent": answer["funnel_intent"],
            "generation_sequence": answer["generation_sequence"],
            "mentioned": target["mentioned"],
            "report_rank": target["report_rank"],
            "bucket": bucket,
            "reason": reason,
        })
    opportunity_counts = {key: len(value) for key, value in opportunities.items()}
    opportunity_display = {}
    for key, items in opportunities.items():
        items.sort(key=_opportunity_sort_key)
        opportunity_display[key] = items[:3]

    benchmarks = {
        "mention_rate": _benchmark(config["objects"], mention_values, True),
        "share_of_voice": _benchmark(config["objects"], voice_values, True),
        "average_rank": _benchmark(config["objects"], rank_values, False),
        "linked_mention_rate": _benchmark(config["objects"], linked_values, True),
    }
    target_metrics = object_metrics[target_id]
    directions = []
    best_mention = benchmarks["mention_rate"]
    priority_share = opportunity_counts["priority_improve"] / len(discovery) if discovery else None
    mention_gap = (best_mention["best_value"] - target_metrics["mention_rate"]["raw"]) if best_mention["best_value"] is not None and target_metrics["mention_rate"]["raw"] is not None else None
    if discovery:
        if (mention_gap is not None and mention_gap >= 0.10) or (priority_share is not None and priority_share >= 0.20):
            state, posture = "absent", "补齐"
        else:
            best_rank = benchmarks["average_rank"]
            rank_gap = (target_metrics["average_rank"]["raw"] - best_rank["best_value"]) if target_metrics["average_rank"]["raw"] is not None and best_rank["best_value"] is not None else None
            if rank_gap is not None and rank_gap >= 1.0:
                state, posture = "position_lag", "提升"
            else:
                state, posture = "no_significant_gap", "保持"
        directions.append({
            "direction_id": "D-brand-entry",
            "direction": "brand_entry",
            "source_module": "M05",
            "state": state,
            "posture": posture,
            "fact_refs": [
                "fact:opportunity.counts.priority_improve",
                "fact:overview.target.mention_rate",
            ],
        })

    if raw_citations:
        if official_share["raw"] < 0.10:
            state, posture = "weak", "补强"
        elif len(brand_official_pages) <= 2:
            state, posture = "insufficient_coverage", "扩展"
        else:
            state, posture = "stable", "保持"
        directions.append({
            "direction_id": "D-citation-evidence",
            "direction": "citation_evidence",
            "source_module": "M03",
            "state": state,
            "posture": posture,
            "fact_refs": [
                "fact:citations.official_share",
                "fact:citations.official_page_count",
            ],
        })

    if mentioned_target and resolved_sentiments:
        negative = expression_distribution["negative"]["raw"]
        positive = expression_distribution["positive"]["raw"]
        if negative is not None and negative >= 0.15:
            state, posture = "risk", "澄清"
        elif positive is not None and positive < 0.50:
            state, posture = "flat", "强化"
        else:
            state, posture = "positive", "巩固"
        directions.append({
            "direction_id": "D-brand-expression",
            "direction": "brand_expression",
            "source_module": "M04",
            "state": state,
            "posture": posture,
            "fact_refs": [
                "fact:sentiment.expression_distribution.positive",
                "fact:sentiment.expression_distribution.negative",
            ],
        })

    metrics = {
        "schema_version": "geo-presales-metrics/v1",
        "run_id": config["run_id"],
        "input_hashes": {
            "config_hash": config["config_hash"],
            "question_bank_hash": question_bank["question_bank_hash"],
            "answers_hash": answers_doc["answers_hash"],
        },
        "coverage": {
            "designed_questions": len(question_bank["questions"]),
            "valid_answers": len(valid_answers),
            # 直接数无效回答。原先用「题数 − 有效回答数」在重复采集下会算出负数：
            # 每题 N 条重复时有效回答数可以大于题数。
            "invalid_or_missing_answers": sum(
                1 for item in answers_doc["answers"] if item["validity"] != "valid"
            ),
            "valid_discovery_answers": len(discovery),
        },
        "overview": {
            "target": object_metrics[target_id],
            "objects": object_metrics,
            "positive_sentiment_ratio": positive_ratio,
        },
        "benchmarks": benchmarks,
        "sentiment": {
            "resolved_mentioned_answers": len(resolved_sentiments),
            "unresolved_answer_ids": unresolved_sentiment_ids,
            "counts": {label: sentiment_counts[label] for label in ("positive", "neutral", "negative")},
            "positive_ratio_excluding_neutral": positive_ratio,
            "expression_distribution": expression_distribution,
        },
        "citations": {
            "raw_count": len(raw_citations),
            "normalized_dedup_count": len(deduped),
            "official_share": official_share,
            "official_citation_rate": official_citation_rate,
            "linked_mention_rate": linked_values[target_id],
            "source_type_distribution": source_distribution,
            "top_domains": top_domains,
            "top_pages": top_pages,
            "official_pages": brand_official_pages,
            "official_page_count": len(brand_official_pages),
        },
        "opportunity": {
            "counts": opportunity_counts,
            "all": opportunities,
            "display": opportunity_display,
        },
        "action_directions": directions[:3],
        # 购物层（Shopping GEO）：按平台分开，口径见 shopping.py 与 metric-scope-and-copy-contract.md。
        # 只做统计输出，不参与 action_directions 与客户 CSV 模块。
        "shopping": compute_shopping_metrics(
            config, valid_answers, _percent, _average, _is_formal_visibility_answer),
        "methodology": {
            "sample_policy": config["sample_policy"],
            "rank_policy": config["rank_policy"],
            "visibility_scope": "diagnostic_intents contains discovery; non-Discovery excluded even when another visibility-processing flag exists",
            "share_of_voice_denominator": "提及至少一个纳入品牌的有效提及类回答数（每条只计一次）",
            "sentiment_scope": "all analysis_type=sentiment records; no diagnostic_intent filter (legacy explicit sentiment scopes only when analysis_type is absent)",
            "positive_sentiment_denominator": "有效 Sentiment 回答中已完成判断的目标品牌正向与负向评价之和；排除中性",
            "citation_scope": "same answers as visibility metrics" if config.get("citation_scope") == "visibility" else "all valid answers",
            "visibility_intent_groups": config.get("visibility_intent_groups") or [["discovery"]],
            "official_citation_denominator": "有效 Discovery 回答产生的原始引用记录",
            "official_citation_rate_denominator": "有效 Discovery 回答；分子为其中正文至少引用一次目标官网的回答",
            "linked_mention_denominator": "提及该对象的有效 Discovery 回答；分子为其中正文至少引用一次该对象官网的回答",
            "source_type_denominator": "有效 Discovery 回答产生的原始引用记录（未去重，与官网引用份额同分母）",
            "registrable_domain_resolver": "纯标准库常见多级域名后缀规则 v1",
        },
    }
    metrics["metrics_hash"] = sha256_obj(metrics)
    return metrics
