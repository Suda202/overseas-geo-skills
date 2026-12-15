#!/usr/bin/env python3
"""采集读数 → 诊断素材包（materials.json / materials.md）。

给分析师写报告的「诊断」与「行动」模块用：按主题汇总读数、竞品与第三方被引页面、页面缺口页、只改官网的障碍，
抓出回答正文里提到目标品牌的原句、检索词（fan-out）的年份 / 新增限定词 / 发现、替代题里的品牌 / 旧名命中。

只整理已有读数，不重新判品牌、不算指标口径（那是 geo-metrics / layer_readings 的事），也不下结论。

本文件的 ``alias_regex`` 只用来数 fan-out 检索子查询里出现的品牌，口径与 geo-metrics 的回答提及识别不同
（不做跨品牌消解、不区分大小写名单），不要把它当成可通过的口径实现，也不要因此改 core。

输入：
    --readings         layer_readings.py 的输出目录（readings.json + answers.jsonl）
    --target-pattern   目标品牌在正文里的识别正则（不区分大小写）
    --old-names        可选，品牌旧名，逗号分隔
    --pagegap          可选，page_gap.py 的输出目录（page_gap.csv）
    --changeability    可选，changeability_domains.py 的 changeability.csv
    --difficulty       可选，difficulty.py 的输出目录或 difficulty.json：主题的优化难度、竞争难度，以及逐题原因
                       拆成「障碍」和「品牌认知基础」两类。诊断的「只改官网的效果」看障碍那一类，认知基础归
                       「AI 认知差距」那一行，两边不重复计（diagnosis-writing.md，2026-12-10）
    --report-data      可选，build_report_data.py 的 report-data.json：整理「商品卡」一节（各平台出卡率、本品与
                       同类品牌的商品卡提及率、卡位、官网链接覆盖，分主题读数，卡里有别家没本品的题）。只搬
                       geo-metrics 已算好的数，不重算（2026-12-11）
    --out              输出目录

输出：materials.json（机读）、materials.md（中文人读版，供写诊断用）。

用法：
    python3 scripts/diagnosis_materials.py --readings <readings目录> \\
        --target-pattern 'data\\s?ocean|speechocean' --old-names SpeechOcean \\
        --pagegap <pagegap目录> --changeability <changeability.csv> --difficulty <difficulty目录> --out <输出目录>

品牌被提及数按题型分两类给：发现、替代题（题面没点本品，判可见度看这一类）和点名题（题面点了本品，提及率天然接近 100%）。
「被提及」只看回答正文里有没有出现品牌名（品牌识别归 geo-metrics），不判 AI 是不是在推荐它。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
import os
import sys
from pathlib import Path

_SKILLS = Path(os.environ.get("GEO_PRESALES_SKILLS_ROOT", str(Path(__file__).resolve().parents[2])))
if str(_SKILLS / "geo-metrics" / "scripts") not in sys.path:
    sys.path.insert(0, str(_SKILLS / "geo-metrics" / "scripts"))
from geo_presales_core.crawler import ANSWER_FIELD  # noqa: E402  平台正文字段的唯一登记

STOPWORDS = {
    "the", "a", "for", "of", "to", "and", "or", "in", "with", "which", "what", "is", "are",
    "that", "best", "i", "we", "our", "can", "do", "does", "how", "who", "an", "on", "by",
    "from", "at", "as", "be", "it", "its", "my", "your", "their", "this", "these", "those",
    "you", "need", "want", "vs",
}
RECOMMEND_TYPES = {"discovery", "alternatives"}
WORD = re.compile(r"[a-z][a-z0-9]+")
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
FOOTNOTE_LINE = re.compile(r"^\s*\[\d+\]:.*$", re.M)
IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
SENT_SPLIT = re.compile(r"[。！？!?\n]+")
YUPAN = re.compile(r"（预判[^）]*）|\(预判[^)]*\)")


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def norm_url(url: str) -> str:
    return url.split("#")[0].rstrip("/")


def get_queries(raw: dict) -> list[str]:
    """task_result.search_model_queries 三种结构：{"queries": [...]}、列表、缺失。"""
    task = raw.get("task_result") or {}
    value = task.get("search_model_queries")
    if isinstance(value, dict):
        value = value.get("queries")
    if not isinstance(value, list):
        return []
    return [q.strip() for q in value if isinstance(q, str) and q.strip()]


def brand_entries(meta: dict) -> list[tuple[str, list[str]]]:
    """meta.brands 优先，其次 meta.lexicon；都没有返回空。"""
    entries = []
    brands = meta.get("brands")
    if isinstance(brands, list):
        for item in brands:
            if isinstance(item, dict) and item.get("name"):
                aliases = [a for a in item.get("aliases") or [] if isinstance(a, str)]
                entries.append((str(item["name"]), aliases))
            elif isinstance(item, str):
                entries.append((item, []))
    if entries:
        return entries
    lexicon = meta.get("lexicon")
    if isinstance(lexicon, list):
        for item in lexicon:
            if isinstance(item, dict) and item.get("name"):
                aliases = [a for a in item.get("aliases") or [] if isinstance(a, str)]
                entries.append((str(item["name"]), aliases))
            elif isinstance(item, str):
                entries.append((item, []))
    elif isinstance(lexicon, dict):
        for name, value in lexicon.items():
            aliases = value.get("aliases") if isinstance(value, dict) else value
            entries.append((str(name), [a for a in aliases or [] if isinstance(a, str)]))
    return entries


def alias_regex(alias: str) -> re.Pattern:
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(alias) + r"(?![A-Za-z0-9])", re.I)


def clean_body(text: str) -> str:
    text = FOOTNOTE_LINE.sub("", text)
    text = IMG_TAG.sub(" ", text)
    text = MD_LINK.sub(r"\1", text)
    return text


def sentences_with_target(text: str, pattern: re.Pattern) -> list[str]:
    out = []
    for raw in SENT_SPLIT.split(clean_body(text)):
        sentence = " ".join(raw.split())
        if not sentence or not pattern.search(sentence):
            continue
        if 40 <= len(sentence) <= 400:
            out.append(sentence)
    return out


def reason_prefix(reason: str) -> str:
    reason = (reason or "").strip()
    for sep in ("：", ":"):
        if sep in reason:
            reason = reason.split(sep, 1)[0]
            break
    reason = YUPAN.sub("", reason).strip()
    return reason or "（未写原因）"


def load_page_gaps(directory: Path):
    rows = []
    with (directory / "page_gap.csv").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            rows.append(row)
    return rows


def load_changeability(path: Path) -> dict[str, dict]:
    out = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            qid = (row.get("question_id") or "").strip()
            if qid:
                out[qid] = row
    return out


def load_difficulty_topics(path: Path) -> dict[str, dict]:
    """difficulty.py 的主题档位，外加逐题优化依据按原因归类（主题名对得上 readings 的 topic）。"""
    file = path / "difficulty.json" if path.is_dir() else path
    data = json.loads(file.read_text(encoding="utf-8"))
    reasons: dict[str, Counter] = defaultdict(Counter)
    for row in data.get("prompts") or []:
        basis = str(row.get("优化依据") or "")
        if not basis or row.get("优化难度") in ("", "不适用", None):
            continue
        head = re.split(r"[：:；;（(]", basis, maxsplit=1)[0].strip()
        level = row.get("优化难度") or ""
        if head.startswith("没有挡路的障碍"):
            cog = re.search(r"品牌认知基础(有|弱|无)", basis)
            head = f"没有障碍，品牌认知基础{cog.group(1)}" if cog else "没有障碍"
        reasons[str(row.get("topic") or "")][f"{level}：{head}"] += 1
    out = {}
    for row in data.get("topics") or []:
        topic = str(row.get("topic") or "")
        out[topic] = {k: row.get(k, "") for k in ("优化难度", "优化难度分布", "竞争难度", "竞争格局", "可先做的题")}
        out[topic]["原因"] = reasons.get(topic, Counter()).most_common()
    return out


def disp(metric) -> str:
    if not isinstance(metric, dict) or not metric.get("denominator"):
        return "—"
    return f"{metric.get('display')}（{metric.get('numerator')}/{metric.get('denominator')}）"


def load_shopping(path: Path) -> dict | None:
    """report-data.json → 商品卡素材。切片键是「市场|平台|主题」，只用平台为空的切片（by_platform 里分平台）。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    slices = data.get("slices") or {}
    meta = data.get("meta") or {}
    q_text = {str(q.get("qid")).zfill(4): q for q in meta.get("questions") or []}
    out = {"switch": str(meta.get("shopping_cards") or "未传"), "markets": {}}
    any_cards = False
    # 有分市场切片时，市场为空的「全部市场」切片不再单列（单市场时和该市场同一批数据）
    has_region = any(k.split("|")[0] for k in slices if k.count("|") == 2)
    for key, sl in slices.items():
        parts = key.split("|")
        if len(parts) != 3 or parts[1]:
            continue
        region, _, topic = parts
        if has_region and not region:
            continue
        market = out["markets"].setdefault(region or "全部", {"overall": {}, "by_topic": {}, "no_target_prompts": []})
        for platform, row in ((sl.get("shopping") or {}).get("by_platform") or {}).items():
            if row.get("product_field_returned") is False:
                entry = {"no_field": True}
            else:
                brands = row.get("brands") or []
                target = row.get("target") or {}
                rivals = [b for b in brands if b.get("role") != "target"]
                rivals.sort(key=lambda b: -((b.get("shopping_visibility") or {}).get("raw") or 0))
                entry = {
                    "shopping_answers": row.get("shopping_answers") or 0,
                    "trigger": disp(row.get("shopping_mode_rate")),
                    "target_visibility": disp(target.get("shopping_visibility")),
                    "target_position": (target.get("average_card_position") or {}).get("display") or "—",
                    "target_official_link": disp(target.get("official_link_coverage")),
                    "rivals": [{"name": b.get("name"), "role": b.get("role"),
                                "visibility": disp(b.get("shopping_visibility")),
                                "position": (b.get("average_card_position") or {}).get("display") or "—",
                                "official_link": disp(b.get("official_link_coverage"))} for b in rivals[:4]],
                }
                any_cards = any_cards or bool(entry["shopping_answers"])
            if topic:
                market["by_topic"].setdefault(topic, {})[platform] = entry
            else:
                market["overall"][platform] = entry
                for qid, qrow in sorted((row.get("by_question") or {}).items()):
                    if qrow.get("shopping_answers") and not qrow.get("target_present_answers"):
                        q = q_text.get(str(qid).zfill(4)) or {}
                        market["no_target_prompts"].append({
                            "question_id": qid, "platform": platform, "topic": q.get("topic") or "",
                            "prompt": q.get("zh") or q.get("en") or "",
                            "shopping_answers": qrow.get("shopping_answers"),
                            "brands": qrow.get("brands") or []})
    out["has_cards"] = any_cards
    return out


def to_int(value) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--readings", required=True, help="layer_readings.py 的输出目录")
    ap.add_argument("--target-pattern", required=True, help="目标品牌正文识别正则（不区分大小写）")
    ap.add_argument("--old-names", default="", help="品牌旧名，逗号分隔")
    ap.add_argument("--pagegap", help="page_gap.py 的输出目录")
    ap.add_argument("--changeability", help="changeability.csv 路径")
    ap.add_argument("--difficulty", help="difficulty.py 的输出目录或 difficulty.json")
    ap.add_argument("--report-data", help="report-data.json：整理商品卡一节")
    ap.add_argument("--out", required=True, help="输出目录")
    args = ap.parse_args(argv)

    src = Path(args.readings)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    target = re.compile(args.target_pattern, re.I)
    old_names = [n.strip() for n in args.old_names.split(",") if n.strip()]
    old_res = [(n, alias_regex(n)) for n in old_names]

    data = json.loads((src / "readings.json").read_text(encoding="utf-8"))
    meta = data.get("meta") or {}
    questions = data.get("questions") or []
    answers = read_jsonl(src / "answers.jsonl")

    q_by_id = {q.get("question_id"): q for q in questions}
    topic_of = {qid: (q.get("topic") or "（未标主题）") for qid, q in q_by_id.items()}
    topic_order: list[str] = []
    for q in questions:
        topic = q.get("topic") or "（未标主题）"
        if topic not in topic_order:
            topic_order.append(topic)

    def topic_for(qid: str) -> str:
        topic = topic_of.get(qid)
        if topic is None:
            topic = "（未标主题）"
            topic_of[qid] = topic
            if topic not in topic_order:
                topic_order.append(topic)
        return topic

    # 主题里最常见的提示词类型
    type_counter = defaultdict(Counter)
    for q in questions:
        type_counter[q.get("topic") or "（未标主题）"][(q.get("prompt_type") or "").strip()] += 1

    stats = {}
    for topic in topic_order:
        types = type_counter.get(topic) or Counter()
        prompt_type = types.most_common(1)[0][0] if types else ""
        stats[topic] = {
            "prompt_type": prompt_type,
            "answers": 0,
            "target_mentioned": 0,
            "recommend_answers": 0,
            "recommend_mentioned": 0,
            "official_retrieved": 0,
            "official_cited": 0,
            "competitor_pages": Counter(),
            "third_pages": Counter(),
            "target_hits": [],
        }

    raw_cache: dict[str, dict] = {}

    def raw_of(path: str) -> dict:
        if path not in raw_cache:
            try:
                raw_cache[path] = json.loads(Path(path).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw_cache[path] = {}
        return raw_cache[path]

    target_sentences: list[dict] = []
    seen_sentences: set[str] = set()
    fanout_total = 0
    years = Counter()
    added_recommend = Counter()
    added_other = Counter()
    brand_counter = Counter()
    brands = brand_entries(meta)
    brand_res = [(name, [alias_regex(a) for a in aliases]) for name, aliases in brands]
    old_hits: list[dict] = []

    for row in answers:
        qid = (row.get("question_id") or "").strip()
        topic = topic_for(qid)
        bucket = stats[topic]
        bucket["answers"] += 1
        is_recommend = ((q_by_id.get(qid) or {}).get("prompt_type") or "").strip().lower() in RECOMMEND_TYPES
        if is_recommend:
            bucket["recommend_answers"] += 1
        if row.get("target_mentioned"):
            bucket["target_mentioned"] += 1
            if is_recommend:
                bucket["recommend_mentioned"] += 1
            # 逐条列出本品在这个主题被提到的题、平台、位置和被引的官网页，
            # 写「品牌在这个主题没出现 / 不在名单」之前先看这一栏
            bucket["target_hits"].append({
                "question_id": qid,
                "platform": row.get("platform") or "",
                "recommend": is_recommend,
                "position": row.get("target_position"),
                "official_cited_urls": row.get("official_cited_urls") or [],
            })
        if row.get("official_retrieved"):
            bucket["official_retrieved"] += 1
        if row.get("official_cited"):
            bucket["official_cited"] += 1
        for url in row.get("competitor_cited_urls") or []:
            if isinstance(url, str):
                bucket["competitor_pages"][norm_url(url)] += 1
        for url in row.get("third_cited_urls") or []:
            if isinstance(url, str):
                bucket["third_pages"][norm_url(url)] += 1

        question = q_by_id.get(qid) or {}
        prompt_type = (question.get("prompt_type") or "").strip()
        q_text = (question.get("question") or "").lower()
        q_words = set(WORD.findall(q_text))
        recommend = prompt_type.lower() in RECOMMEND_TYPES

        file_path = row.get("file") or ""
        raw = raw_of(file_path) if file_path else {}
        queries = get_queries(raw)
        fanout_total += len(queries)

        for query in queries:
            for year in YEAR.findall(query):
                years[year] += 1
            added = {w for w in WORD.findall(query.lower())
                     if w not in STOPWORDS and w not in q_words}
            if recommend:
                added_recommend.update(added)
            else:
                added_other.update(added)
            # 只数发现、替代题的检索词：点名题的检索词本来就带题面里的品牌，数进来会虚高
            if recommend:
                for name, res in brand_res:
                    if any(r.search(query) for r in res):
                        brand_counter[name] += 1
            matched_old = next((n for n, r in old_res if r.search(query)), None)
            if matched_old:
                old_hits.append({
                    "file": file_path,
                    "question_id": qid,
                    "query": query,
                    "target_in_answer": bool(row.get("target_mentioned")),
                })

        if file_path:
            # 正文字段按平台登记表取：AIO 在 content，只读 result_text 会丢 AIO 原话
            body = ((raw.get("task_result") or {}).get(ANSWER_FIELD.get(row.get("platform") or "", "result_text")) or "")
            for sentence in sentences_with_target(body, target):
                key = sentence.lower()
                if key in seen_sentences:
                    continue
                seen_sentences.add(key)
                target_sentences.append({
                    "file": file_path,
                    "question_id": qid,
                    "prompt_type": prompt_type,
                    "sentence": sentence,
                })

    page_rows = load_page_gaps(Path(args.pagegap)) if args.pagegap else None
    change_rows = load_changeability(Path(args.changeability)) if args.changeability else None
    diff_topics = load_difficulty_topics(Path(args.difficulty)) if args.difficulty else None

    page_gaps_by_topic = defaultdict(Counter)
    gap_pages_by_topic = defaultdict(dict)
    if page_rows is not None:
        for row in page_rows:
            topic = topic_for((row.get("question_id") or "").strip())
            gap = (row.get("gap") or "未知").strip() or "未知"
            page_gaps_by_topic[topic][gap] += 1
            if gap == "页面缺口":
                url = norm_url(row.get("url") or "")
                if not url:
                    continue
                entry = gap_pages_by_topic[topic].setdefault(
                    url, {"cited": 0, "competitors": 0})
                entry["cited"] += to_int(row.get("answers"))
                entry["competitors"] = max(entry["competitors"], to_int(row.get("competitors_on_page")))

    change_by_topic = defaultdict(Counter)
    reasons_by_topic = defaultdict(Counter)
    if change_rows is not None:
        for qid, row in change_rows.items():
            topic = topic_for(qid)
            # 2026-11-30 起 changeability.csv 只给 barrier；旧文件 suggested 低=障碍、高/中=无障碍
            barrier = (row.get("barrier") or "").strip() or {"低": "障碍", "高": "无障碍", "中": "无障碍"}.get(
                (row.get("suggested") or "").strip(), "不适用")
            change_by_topic[topic][barrier] += 1
            step = (row.get("step") or "").strip()
            if step and step != "不适用":
                reasons_by_topic[topic][step] += 1
            elif not step and (row.get("reason") or "").strip():   # 旧文件没有 step
                reasons_by_topic[topic][reason_prefix(row.get("reason") or "")] += 1

    by_topic = {}
    for topic in topic_order:
        bucket = stats[topic]
        item = {
            "prompt_type": bucket["prompt_type"],
            "answers": bucket["answers"],
            "target_mentioned": bucket["target_mentioned"],
            "recommend_answers": bucket["recommend_answers"],
            "recommend_mentioned": bucket["recommend_mentioned"],
            "official_retrieved": bucket["official_retrieved"],
            "official_cited": bucket["official_cited"],
            "top_competitor_pages": [[u, n] for u, n in bucket["competitor_pages"].most_common(8)],
            "top_third_pages": [[u, n] for u, n in bucket["third_pages"].most_common(8)],
            "target_hits": bucket["target_hits"],
        }
        if page_rows is not None:
            gaps = page_gaps_by_topic.get(topic) or Counter()
            item["page_gaps"] = {k: gaps.get(k, 0) for k in ("页面缺口", "答案缺口", "无", "未知")}
            pages = gap_pages_by_topic.get(topic) or {}
            ranked = sorted(pages.items(), key=lambda kv: (-kv[1]["cited"], -kv[1]["competitors"], kv[0]))
            item["gap_pages"] = [[u, v["cited"], v["competitors"]] for u, v in ranked[:8]]
        if change_rows is not None:
            changes = change_by_topic.get(topic) or Counter()
            item["changeability"] = {k: changes.get(k, 0) for k in ("障碍", "无障碍", "未判", "不适用")}
            item["changeability_reasons"] = [[r, n] for r, n in reasons_by_topic.get(topic, Counter()).most_common(5)]
        if diff_topics is not None:
            item["difficulty"] = diff_topics.get(topic) or {"优化难度": "", "说明": "difficulty.json 里没有这个主题"}
        by_topic[topic] = item

    all_added = added_recommend + added_other
    fanout = {
        "total": fanout_total,
        "per_answer": round(fanout_total / len(answers), 2) if answers else 0.0,
        "years": dict(sorted(years.items())),
        "added_terms": [[w, n] for w, n in all_added.most_common(60)],
        "added_terms_recommend": [[w, n] for w, n in added_recommend.most_common(60)],
        "added_terms_other": [[w, n] for w, n in added_other.most_common(60)],
        "brands_in_recommend_fanouts": [[b, n] for b, n in brand_counter.most_common()],
        "old_name_hits": old_hits,
    }

    materials = {"by_topic": by_topic, "target_sentences": target_sentences, "fanout": fanout}
    if args.report_data:
        materials["shopping"] = load_shopping(Path(args.report_data))
    (out_dir / "materials.json").write_text(
        json.dumps(materials, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "materials.md").write_text(render_md(materials), encoding="utf-8")
    return 0


def fmt_pages(rows, with_competitors=False) -> list[str]:
    lines = []
    for row in rows:
        if with_competitors:
            lines.append(f"- {row[0]}（被引 {row[1]} 次，竞品 {row[2]} 家）")
        else:
            lines.append(f"- {row[0]}（{row[1]} 次）")
    return lines or ["- 无"]


def render_md(materials: dict) -> str:
    lines = ["# 诊断素材包", "", "这是写诊断的素材，不是对客结论。", ""]
    for topic, item in materials["by_topic"].items():
        lines.append(f"## 主题：{topic}")
        lines.append("")
        lines.append(
            f"- 读数：回答 {item['answers']} 条，品牌被提及 {item['target_mentioned']} 条"
            f"（发现、替代题 {item.get('recommend_mentioned', 0)}/{item.get('recommend_answers', 0)} 条"
            + (f"，点名题 {item['target_mentioned'] - item.get('recommend_mentioned', 0)}/"
               f"{item['answers'] - item.get('recommend_answers', 0)} 条"
               if item['answers'] > item.get('recommend_answers', 0) else "")
            + "），"
            f"官网进检索 {item['official_retrieved']} 条，官网被引 {item['official_cited']} 条；"
            f"主要提示词类型 {item['prompt_type'] or '未标'}")
        hits = item.get("target_hits") or []
        lines.append("- 本品被提及的回答：" + ("无" if not hits else ""))
        for hit in hits:
            cited = "、".join(hit["official_cited_urls"]) if hit["official_cited_urls"] else "未引官网"
            kind = "发现、替代题" if hit.get("recommend") else "点名题"
            lines.append(f"  - [{hit['question_id']}] {hit['platform']}（{kind}），正文第 {hit['position'] or '?'} 位；{cited}")
        lines.append("- 竞品被引页面：")
        lines.extend("  " + line for line in fmt_pages(item["top_competitor_pages"]))
        lines.append("- 第三方被引页面：")
        lines.extend("  " + line for line in fmt_pages(item["top_third_pages"]))
        if "page_gaps" in item:
            gaps = item["page_gaps"]
            lines.append(
                f"- 页面缺口分布：页面缺口 {gaps['页面缺口']} 页，答案缺口 {gaps['答案缺口']} 页，"
                f"无 {gaps['无']} 页，未知 {gaps['未知']} 页")
            lines.append("- 页面缺口页：")
            lines.extend("  " + line for line in fmt_pages(item["gap_pages"], with_competitors=True))
        if "difficulty" in item:
            diff = item["difficulty"]
            lines.append(f"- 优化难度（difficulty.py；报告出难度模块时页面上显示这个档）：{diff.get('优化难度') or '未判'}"
                         f"（{diff.get('优化难度分布') or '—'}）；竞争难度 {diff.get('竞争难度') or '—'}；"
                         f"竞争格局 {diff.get('竞争格局') or '—'}")
            barrier = [(r, n) for r, n in diff.get("原因") or [] if "品牌认知基础" not in r]
            cognition = [(r, n) for r, n in diff.get("原因") or [] if "品牌认知基础" in r]
            if barrier:
                lines.append("- 障碍（写「只改官网的效果」看这里）：")
                lines.extend(f"  - {reason}（{n} 道）" for reason, n in barrier)
            if cognition:
                lines.append("- 没有障碍、按品牌认知基础定档的题（归「AI 认知差距」，不算进只改官网的效果）：")
                lines.extend(f"  - {reason}（{n} 道）" for reason, n in cognition)
        if "changeability" in item:
            changes = item["changeability"]
            lines.append(
                f"- 只改官网的障碍：有障碍 {changes['障碍']} / 无障碍 {changes['无障碍']} / 未判 {changes['未判']} / "
                f"不适用 {changes['不适用']}")
            if item["changeability_reasons"]:
                lines.append("- 原因：")
                lines.extend(f"  - {reason}（{n} 次）" for reason, n in item["changeability_reasons"])
        lines.append("")

    lines.append("## AI 对品牌的原话")
    lines.append("")
    grouped = defaultdict(list)
    for row in materials["target_sentences"]:
        grouped[row["prompt_type"] or "未标"].append(row)
    if not grouped:
        lines.append("- 无")
    for prompt_type, rows in grouped.items():
        lines.append(f"### {prompt_type}（{len(rows)} 句，列前 15）")
        for row in rows[:15]:
            lines.append(f"- [{row['question_id']}] {row['sentence']}")
        lines.append("")

    shop = materials.get("shopping")
    if shop is not None:
        lines.extend(render_shopping_md(shop))

    fan = materials["fanout"]
    lines.append("## 检索词（fan-out）")
    lines.append("")
    lines.append(f"- 检索词总数 {fan['total']} 条，每条回答平均 {fan['per_answer']} 条")
    years = "、".join(f"{y}×{n}" for y, n in fan["years"].items()) or "无"
    lines.append(f"- 年份：{years}")
    added = "、".join(f"{w}（{n}）" for w, n in fan["added_terms"][:30]) or "无"
    lines.append(f"- 新增限定词（前 30）：{added}")
    brands = "、".join(f"{b}（{n}）" for b, n in fan["brands_in_recommend_fanouts"]) or "无"
    lines.append(f"- 发现、替代题检索词里的品牌：{brands}")
    lines.append("- 旧名命中：")
    for hit in fan["old_name_hits"]:
        flag = "回答提到品牌" if hit["target_in_answer"] else "回答未提品牌"
        lines.append(f"  - [{hit['question_id']}] {hit['query']}（{flag}）")
    if not fan["old_name_hits"]:
        lines.append("  - 无")
    lines.append("")
    return "\n".join(lines)


def shop_line(platform: str, e: dict) -> str:
    if e.get("no_field"):
        return f"- {platform}：接口没返回商品字段，不可观察"
    rivals = "；".join(f"{r['name']} {r['visibility']}，卡位 {r['position']}，官网链接 {r['official_link']}"
                      for r in e["rivals"]) or "无"
    return (f"- {platform}：出卡率 {e['trigger']}；本品商品卡提及率 {e['target_visibility']}，平均卡位 "
            f"{e['target_position']}，官网购买链接覆盖 {e['target_official_link']}；同场品牌：{rivals}")


def render_shopping_md(shop: dict) -> list[str]:
    lines = ["## 商品卡", "",
             f"- 开关：{shop['switch']}。商品卡提及率的分母是出卡的回答；只说明卡里有没有本品，不当推荐写。"
             "报告出「购物商品卡」模块时，诊断要写 module_insights.shopping（diagnosis-writing.md「诊断卡」）。"]
    if not shop.get("has_cards"):
        lines += ["- 本次采集没有商品卡，商品卡模块不出，不写这张诊断卡。", ""]
        return lines
    for market, m in shop["markets"].items():
        lines += ["", f"### 市场 {market}：全部主题"]
        lines += [shop_line(p, e) for p, e in m["overall"].items()]
        for topic, plats in m["by_topic"].items():
            lines.append(f"### 市场 {market}：{topic}")
            lines += [shop_line(p, e) for p, e in plats.items()]
        lines.append(f"### 市场 {market}：出了卡、卡里没有本品的题")
        rows = m["no_target_prompts"]
        lines += [f"- [{r['question_id']}] {r['platform']}｜{r['topic']}｜{r['prompt']}（出卡 {r['shopping_answers']} 条；"
                  f"卡里品牌：{'、'.join(r['brands']) or '未归属'}）" for r in rows] or ["- 无"]
    lines.append("")
    return lines


if __name__ == "__main__":
    raise SystemExit(main())
