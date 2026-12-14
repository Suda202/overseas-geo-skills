#!/usr/bin/env python3
"""海外 GEO 售前诊断报告 · 数据层

把爬虫采集的原始 JSON（多市场 × 多平台 × 多题）算成渲染层直接消费的
``report-data.json``（契约见 ../references/report-data-contract.md）。

设计要点
--------
1. **复用后端指标实现**：可见度 / 声量 / 平均提及位置 / 引用，全部走
   ``geo_presales_core`` 的 ``prepare_answers`` 与 ``compute_metrics``，
   不重写任何指标逻辑。品牌识别唯一入口是 ``util.find_alias_spans``。
2. **绕过输入校验层**：``normalize_config`` / ``normalize_question_bank`` 硬性
   拒绝非美国市场和非 ChatGPT 平台（config.py:139-147）。本任务为 MY + SG
   两个市场、AIO/Gemini/ChatGPT/Perplexity 四个平台，因此这里直接构造它们
   产出的内部结构（``config`` 与 ``question_bank`` 两个 dict 的最终形态），
   再交给后端函数使用。
3. **区域维度**：``compute_metrics`` 本身没有国家概念。按 (region, platform,
   topic) 组合分别取样本子集跑，切片键见契约。
4. **空答案不进分母**：正文 strip 后为空 → ``analysis_eligible=False`` →
   该答案 ``validity=invalid``，被 ``_valid_answers`` 过滤掉，不进 discovery
   集，也不进任何比率分母。
6. **重复采集全部进分母**：每题采多次时，每条有效回答都进指标分母；
   ``selected_for_report`` 只标记「明细展示哪一条」，不决定算哪几条。
5. **开放品牌集**：``config["objects"]`` = 目标品牌 + 配置竞品（数量不限，可按产品线各挂 3 个）+ 开放品牌
   词表中的品牌。词表由另一任务生成，可能尚不存在；不存在时只用配置品牌跑通。

用法::

    python3 build_report_data.py \
        --collect  <采集目录> \
        --questions <题库 CSV> \
        --case <Case JSON> \
        --lexicon <品牌词表 JSON> \
        --out <report-data.json 输出路径>
"""

from __future__ import annotations

import argparse
import csv
import json
import time
import os
import re
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# ---------------------------------------------------------------- 后端指标实现

# 兄弟 skill 按相对位置定位：本脚本在 <skills>/<skill>/scripts/ 下。
# 脱离整套 skill 单独部署时，用 GEO_PRESALES_SKILLS_ROOT 指向 skills 根目录。
SKILLS_ROOT = Path(os.environ.get(
    "GEO_PRESALES_SKILLS_ROOT", str(Path(__file__).resolve().parents[2])))
CORE_DIR = SKILLS_ROOT / "geo-metrics" / "scripts"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

import geo_presales_core.util as core_util  # noqa: E402
from geo_presales_core.config import all_objects
from geo_presales_core.deterministic import prepare_answers  # noqa: E402
import geo_presales_core.crawler as core_crawler  # noqa: E402
import geo_presales_core.lexicon as core_lexicon  # noqa: E402
import geo_presales_core.citations as core_citations  # noqa: E402
import geo_presales_core.platforms as core_platforms  # noqa: E402
import geo_presales_core.sentiment as core_sentiment  # noqa: E402
from geo_presales_core.crawler import answer_validity
from geo_presales_core.metrics import compute_metrics, question_object_stats, visibility_answers  # noqa: E402
from geo_presales_core.shopping import SHOPPING_SCOPE_INTENTS, extract_product_cards, product_field_returned  # noqa: E402
from geo_presales_core.util import (  # noqa: E402
    normalize_host,
    normalize_text,
    normalize_url,
    sha256_obj,
    write_json,
)

# 去引用清洗：品牌匹配必须跑在剥离了引用标记与商品卡商家列的正文上，否则被引文章的
# 标题（如 "...car cameras by Garmin, Nextbase, 70mai and more"）里的品牌会被
# find_alias_spans 当成提及——这是已记录的错误类型
# 「引用锚文本公司名误计为品牌」。引用统计仍用原文，标记要被解出来。
import de_cite_crawl as de_cite  # noqa: E402  （geo-metrics/scripts，与 core 同目录）

# 域名后缀表、跟踪参数、平台站内域名都在 core util（geo-metrics），这里不再补丁。

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DOMAIN_CACHE = SKILL_DIR.parent / "geo-metrics" / "assets" / "domain-categories.json"  # 2026-11-18 迁到 geo-metrics
SCHEMA = "geo-presales-report-data/v1"
# 运行标识，写进产物 meta 供人工追溯；不参与任何计算与校验。
RUN_ID = os.environ.get("GEO_PRESALES_RUN_ID", "")

# platform 目录名 -> 平台显示名（渲染层 tab 顺序）
# 平台展示名。只登记「目录名 → 展示名」的已知映射，平台清单本身从采集目录发现，
# 不在这里写死要采哪几个平台；未知目录直接用它自己的目录名当展示名。
KNOWN_PLATFORM_LABELS = dict(core_platforms.LABELS)  # 平台登记表在 geo-metrics core platforms.py


# 引用来源榜单默认条数（售前）；售后统计传 0 出全量。
DEFAULT_SOURCE_LIMIT = 20
# 域名展开后每个域名最多列出的子域数（2026-12-10）
HOST_ROWS_PER_DOMAIN = 5


def discover_platforms(collect_dir: Path) -> list[tuple[str, str]]:
    """从采集目录发现平台：存在哪些 scraper.<name> 就以哪些为准。"""
    found = []
    for child in sorted(Path(collect_dir).iterdir()):
        if not child.is_dir() or not child.name.startswith("scraper."):
            continue
        name = child.name.split(".", 1)[1]
        if name:
            found.append((name, KNOWN_PLATFORM_LABELS.get(name, name)))
    if not found:
        raise SystemExit(f"采集目录里没有任何 scraper.<平台> 子目录：{collect_dir}")
    # ChatGPT 排第一（最重要的平台，Suda 2026-11-07），其余按目录名
    found.sort(key=lambda item: (item[0] != "chatgpt", item[0]))
    return found


def discover_regions(collect_dir: Path, platforms: list[tuple[str, str]]) -> list[str]:
    """从采集目录发现市场代码，按首次出现顺序。"""
    regions: list[str] = []
    for name, _label in platforms:
        platform_dir = Path(collect_dir) / f"scraper.{name}"
        for child in sorted(platform_dir.iterdir()):
            if child.is_dir() and child.name not in regions:
                regions.append(child.name)
    if not regions:
        raise SystemExit(f"采集目录下没有市场子目录：{collect_dir}")
    return regions


def configure_platforms(platforms: list[tuple[str, str]]) -> None:
    """按实际采集目录设定平台集合。

    本模块的切片、矩阵与元信息都由模块级常量取平台列表，这里集中重绑一次，
    避免把同一份清单穿进六处函数签名。
    """
    global PLATFORMS, PLATFORM_DIRS, PLATFORM_LABELS, LABEL_TO_DIR, DIR_TO_LABEL
    PLATFORMS = list(platforms)
    PLATFORM_DIRS = [name for name, _ in PLATFORMS]
    PLATFORM_LABELS = [label for _, label in PLATFORMS]
    LABEL_TO_DIR = {label: name for name, label in PLATFORMS}
    DIR_TO_LABEL = {name: label for name, label in PLATFORMS}


PLATFORMS: list[tuple[str, str]] = []
PLATFORM_DIRS: list[str] = []
PLATFORM_LABELS: list[str] = []
LABEL_TO_DIR: dict[str, str] = {}
DIR_TO_LABEL: dict[str, str] = {}

# 正文字段表在 geo-metrics（core crawler.ANSWER_FIELD）
ANSWER_FIELD = core_crawler.ANSWER_FIELD
# 引用抽取与计次在 geo-metrics（core citations）；这些名字保留给监测、对账脚本按 brd.xxx 调用
CITATION_FIELD = core_citations.CITATION_FIELD
ALEXA_REF_MARKER = core_citations.ALEXA_REF_MARKER
CITATION_URL_COLLAPSE_PLATFORMS = core_citations.CITATION_URL_COLLAPSE_PLATFORMS
_BODY_REF_DEF = core_citations._BODY_REF_DEF
_BODY_REF_MARKER = core_citations._BODY_REF_MARKER
_BODY_REF_MARKER_BARE = core_citations._BODY_REF_MARKER_BARE
_platform_citation_entries = core_citations._platform_citation_entries
_body_citation_occurrences = core_citations._body_citation_occurrences
_citation_keep_mask = core_citations._citation_keep_mask
_cited_count_entries = core_citations._cited_count_entries
_alexa_citation_entries = core_citations._alexa_citation_entries
_citation_entries = core_citations._citation_entries


# 题库 diagnosis_intent -> 后端 diagnostic_intent（意图口径 shared/canonical-intent-mapping.md）
# 题库 diagnosis_intent -> 后端 diagnostic_intent。
# 键取 shared/canonical-intent-mapping.md 的全集，两种拼写都收：规范表写的是
# `Prompt Type: Verification`，但题库实际用的是 `verification`，缺了会直接中断构建
# （Bewinch 题库只有 4 种意图，换到 edgelight 的 6 种才暴露）。
CSV_INTENT_MAP = {
    "discovery": "discovery",
    "competitor": "competitor",
    "validation": "validation",
    "verification": "validation",
    "accuracy": "accuracy",
    "evaluation": "sentiment",
    "sentiment": "sentiment",
    "category_awareness": "market_perception",
    "market_perception": "market_perception",
    # 选词八类里后端还没有枚举的四类（2026-11-06）：只进我们自己的报告，按意图类型在明细里筛
    "alternatives": "alternatives",
    "trust": "trust",
    "information": "information",
    "transactional": "transactional",
    "support": "support",
}
# 后端 diagnostic_intent -> 中文客户标签
# 标签按 shared/canonical-intent-mapping.md 的「中文客户标签」（2026-11-06 起竞品→对比、评价→评估、旧验证→能力核查）
INTENT_LABEL = {
    "discovery": "发现",
    "information": "问题解决",
    "sentiment": "评估",
    "competitor": "对比",
    "alternatives": "替代",
    "trust": "信任",
    "transactional": "交易",
    "support": "售后",
    "validation": "能力核查",
    "accuracy": "准确性",
    "market_perception": "品类认知",
}
INTENT_ORDER = ["discovery", "information", "sentiment", "competitor", "alternatives", "trust",
                "transactional", "support", "validation", "accuracy", "market_perception"]
# questions.py 的 v5 推导：competitor->comparison，validation/accuracy/sentiment->decision
FUNNEL_OVERRIDE = {"competitor": "comparison", "alternatives": "comparison", "validation": "decision",
                   "accuracy": "decision", "sentiment": "decision", "trust": "decision",
                   "transactional": "decision", "support": "decision"}

# 后端 source_type -> 契约固定 7 类中文名 + 填充色
# 后端 source_type -> 报告展示的 7 类（以现行《引用来源分类》定义为准，不得增删）
SOURCE_BUCKET = {
    "brand_official": ("自有网站", "green"),
    "competitor_official": ("竞品网站", "amber"),
    "media_review": ("媒体网站", "cyan"),
    "ugc": ("社交平台", "blue"),
    "press_release": ("新闻稿平台", "red"),
    "institutional": ("机构网站", ""),
    "other": ("其他", ""),
    # 兼容旧值：历史数据或缓存里可能仍有这两个键
    "corporate_site": ("其他", ""),
    "encyclopedia_reference": ("机构网站", ""),
}
SOURCE_BUCKET_ORDER = ["自有网站", "社交平台", "媒体网站", "竞品网站", "新闻稿平台",
                       "机构网站", "其他"]
SOURCE_SHORT = {"自有网站": "自有", "竞品网站": "竞品", "媒体网站": "媒体", "社交平台": "社交",
                "新闻稿平台": "新闻稿", "机构网站": "机构", "其他": "其他"}


def domain_bucket(counter) -> tuple[str, str]:
    """可注册域名下的来源类型 → (展示文案, 多数类型)。

    同一根域名下若是不同类型（如 example.com 企业站 + blog.example.com 媒体），
    取引用次数最多的一类；类别只保留固定 7 类，不出「混合」（Suda 2026-12-02 撤）。
    """
    if not counter:
        return "其他", "other"
    ordered = sorted(counter.items(), key=lambda kv: (
        -kv[1], SOURCE_BUCKET_ORDER.index(SOURCE_BUCKET.get(kv[0], ("其他", ""))[0])))
    majority = ordered[0][0]
    return SOURCE_BUCKET.get(majority, ("其他", ""))[0], majority
COMPETITION_FILLS = ["blue", "cyan", "green", "amber", "red"]
# 可见度与情感共用的展示品牌行数目标：本品和配置竞品先占位，剩余名额按提及率补给开放品牌；
# 配置竞品超过这个数时全留，不截断本品或配置竞品（Suda 2026-11-27）。
# 可见度展示品牌合计 7 个：本品 + 配置竞品必留，剩下的名额按提及率补开放品牌（Suda 2026-12-11，
# 取代 2026-12-04 的「固定加前 4 个开放品牌」）。配置竞品填 1–3 个，开放品牌就补 5–3 个。
DISPLAY_BRAND_TOTAL = 7


# ------------------------------------------------------------------ 小工具

def readable_tags(raw_tags):
    """把 Prompt Bank 的原始 tag 串转成报告里可读的标签。

    `Prompt Type: X` 已单独成列，这里丢弃；`Brand Scope: Branded/Non-Branded`
    转成「品牌词 / 非品牌词」；其余自定义 tag 原样保留。
    """
    labels = []
    for item in raw_tags:
        tag = str(item or "").strip()
        if not tag:
            continue
        if tag.startswith("Prompt Type:"):
            continue
        # 上传 CSV 的 tags 第一个是意图类型中文名，已单独成列，不重复当标签（2026-11-07）
        if tag in INTENT_LABEL.values():
            continue
        if tag.startswith("Brand Scope:"):
            scope = tag.split(":", 1)[1].strip().casefold()
            label = "非品牌词" if scope.startswith("non") else "品牌词"
        else:
            label = tag
        if label not in labels:
            labels.append(label)
    return labels


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fmt_pct(frac, digits: int = 1) -> str:
    if frac is None:
        return "—"
    return f"{frac * 100:.{digits}f}%"


def fmt_num(value, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}"


def bar_width(value, max_value) -> str:
    if value is None or not max_value or max_value <= 0:
        return "0%"
    pct = value / max_value * 100
    return "100%" if pct >= 99.95 else f"{pct:.1f}%"


def pct_num(value):
    return None if value is None else round(value * 100, 1)


def round1(value):
    return None if value is None else round(value, 1)


clean_url = core_util.strip_tracking_params


# ------------------------------------------------------------------ 输入读取

def load_case(path: Path) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))

    def pick(*names):
        for name in names:
            value = raw.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    # 品牌资料输入合同 v2 叫「品牌」「产品线」（2026-11-10 前叫「本期产品线」）；旧 Case 文件、v8 题库 case_fields 仍是「品牌名称」「品类」
    brand, domain = pick("品牌", "品牌名称"), pick("官方域名")
    category = pick("品类", "category_label", "产品线", "本期产品线")
    competitors = []
    # 竞品数量不设上限（2026-11-11 Suda）：可按产品线各挂 3 个，用「竞品 N 主题」限定
    # 该竞品只在哪些主题的切片里展示；不写则所有主题都展示。
    for index in range(1, 51):
        name, comp_domain = pick(f"竞品 {index}"), pick(f"竞品 {index} 官网域名")
        if not name or not comp_domain:
            continue
        topics_raw = pick(f"竞品 {index} 主题") or ""
        competitors.append({
            "name": name,
            "domain": comp_domain,
            "topics": [t.strip() for t in topics_raw.replace("，", ",").split(",") if t.strip()],
        })
    if not brand or not domain:
        raise SystemExit("Case JSON 缺少品牌（或品牌名称）或官方域名")
    # 主题映射（可选）：题库主题 → 报告展示名。多语言市场里题库主题是当地语言
    # （如泰文），Case 的主题是中文，需要这层映射才能对上；单语市场留空即可。
    labels_raw = raw.get("主题映射") or raw.get("topic_labels") or {}
    if not isinstance(labels_raw, dict):
        raise SystemExit("Case 的「主题映射」应为 {题库主题: 展示名} 对象")
    topic_labels = {str(k).strip(): str(v).strip()
                    for k, v in labels_raw.items() if str(k).strip() and str(v).strip()}
    # 地区显示名（可选）：{市场代码: 中文名}。切片键与 state 仍用代码，只换下拉里的文字。
    # 语言分组（可选）：{"英语": ["SG", "HK-EN"], "繁体中文": ["HK-ZH"]}，决定页面「语言」筛选。
    lang_raw = raw.get("语言分组") or raw.get("language_groups") or {}
    if not isinstance(lang_raw, dict):
        raise SystemExit("Case 的「语言分组」应为 {语言名: [市场代码]} 对象")
    language_groups = {str(k).strip(): [str(x).strip().upper() for x in (v or [])]
                       for k, v in lang_raw.items() if str(k).strip()}
    region_raw = raw.get("地区名称") or raw.get("region_labels") or {}
    if not isinstance(region_raw, dict):
        raise SystemExit("Case 的「地区名称」应为 {市场代码: 展示名} 对象")
    region_labels = {str(k).strip().upper(): str(v).strip()
                     for k, v in region_raw.items() if str(k).strip() and str(v).strip()}
    return {
        "brand": brand,
        "official_domain": domain,
        "shopping_cards": raw.get("商品卡") or raw.get("shopping_cards") or "",
        "category": category or "",
        "competitors": competitors,
        "topics_raw": pick("主题") or "",
        "topic_labels": topic_labels,
        "region_labels": region_labels,
        "language_groups": language_groups,
        # 报告类型与标题（2026-11-20 售前报告与售后基线报告合并为一套渲染）：缺省为售前诊断
        # 「试跑」「售前」是售前诊断的旧叫法，统一成售前诊断（2026-12-10 Suda）
        "report_kind": {"试跑": "售前诊断", "售前": "售前诊断"}.get(
            (pick("报告类型", "report_kind") or "").strip(), (pick("报告类型", "report_kind") or "").strip()) or "售前诊断",
        "report_title": pick("报告标题", "report_title") or "",
    }


def load_domain_cache(path) -> dict:
    """读取引用来源域名类别缓存（格式校验在 geo-metrics core `sources.load_cache`）。

    缓存里没有的域名是「未判读」，构建时由门禁拦下（见 main 里的 unjudged_coverage）。
    """
    if not path:
        return {}
    if not Path(path).exists():
        print(f"提示：域名类别缓存不存在（{path}），所有非官网域名都是未判读，门禁会拦下")
        return {}
    from geo_presales_core.sources import load_cache
    return load_cache(path)


def shopping_detail_by_region(collect_dir: Path, regions: list[str]) -> dict:
    """每个市场的商品卡是否带购物信息：{市场: {"cards": 卡数, "detailed": 带价格/评分/商家的卡数}}。

    没有商品目录的 ChatGPT 条目已在 core.extract_product_cards 里排除，这里数到的都是购物卡。
    """
    from geo_presales_core.shopping import extract_product_cards
    out: dict[str, dict] = {}
    for platform_dir in DIR_TO_LABEL:
        for market in regions:
            folder = Path(collect_dir) / f"scraper.{platform_dir}" / market
            if not folder.is_dir():
                continue
            row = out.setdefault(market, {"cards": 0, "detailed": 0})
            for path in folder.glob("*.json"):
                result = json.loads(path.read_text(encoding="utf-8")).get("task_result") or {}
                for card in extract_product_cards(platform_dir, result) or []:
                    row["cards"] += 1
                    if card.get("offers") or card.get("price") or card.get("rating"):
                        row["detailed"] += 1
    return out


def parse_regions(value) -> list[str]:
    """题库 region 列 → 市场代码列表（「KE,NG」「KE，NG」都认）；空 = 所有市场都问。"""
    return [r.strip().upper() for r in re.split(r"[,，、\s]+", str(value or "")) if r.strip()]


def resolve_shopping_cards(cli: str, declared) -> tuple[str, str]:
    """商品卡开关取值：命令行优先；没传时读 Case 的「商品卡」（run_pipeline 从题库 config.shopping_cards 带过来）。

    题库写法是每条产品线一条 {product_line, status: 开 / 关 / 试跑后定, basis}；报告只有一个开关：
    任一产品线为「开」就开；其余情况关。「试跑后定」没回写的按关并提示（selection-rules.md 第 8 步该回写）。
    Case 里也可以直接写字符串「开」「关」。"""
    if cli:
        return cli, "命令行 --shopping-cards"
    if isinstance(declared, str) and declared.strip():
        value = {"on": "开", "off": "关"}.get(declared.strip(), declared.strip())
        if value in ("开", "关"):
            return value, "Case「商品卡」"
        print(f"⚠ [商品卡] Case「商品卡」只认 开 / 关，收到「{declared}」，按关处理")
        return "", "Case「商品卡」取值无效，默认关"
    if isinstance(declared, list) and declared:
        status = {str(row.get("product_line") or "").strip() or "（未写产品线）": str(row.get("status") or "").strip()
                  for row in declared if isinstance(row, dict)}
        pending = [line for line, value in status.items() if value not in ("开", "关")]
        if pending:
            print(f"⚠ [商品卡] 题库产品线还没定开关（{'、'.join(pending)}），按关处理；"
                  "试跑后按 selection-rules.md 第 8 步回写，或直接传 --shopping-cards")
        detail = "；".join(f"{line}={value or '未写'}" for line, value in status.items())
        value = "开" if "开" in status.values() else "关"
        return value, f"题库 config.shopping_cards：{detail}"
    print("⚠ [商品卡] 命令行和 Case 都没给开关，按关处理；消费类实体商品在 Case 里写「商品卡」: \"开\"")
    return "", "未传，默认关"


def load_question_rows(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise SystemExit(f"题库为空：{path}")
    for index, row in enumerate(rows, 1):
        if not str(row.get("query") or "").strip():
            raise SystemExit(f"题库第 {index} 行缺少 query")
    return rows


# 品牌词表读取在 geo-metrics（core lexicon.load_lexicon）
load_lexicon = core_lexicon.load_lexicon

# ------------------------------------------------------------ 构造内部结构

def _name_tokens_subset(a: str, b: str) -> bool:
    """归一化名字 a 的词元集合是否被 b 完整包含（用于词表条目并入 Case 对象）。

    「iQIYI」⊂「iQIYI International」→ True；「Viu」vs「ViuTV」→ False（词元不等）。
    两侧都去空后比较，任一侧为空则 False。
    """
    ta = {t for t in re.split(r"[^\w]+", a) if t}
    tb = {t for t in re.split(r"[^\w]+", b) if t}
    return bool(ta) and bool(tb) and ta != tb and ta.issubset(tb)


def build_config(case: dict, topics: list[str], lexicon_entries: list[dict],
                 domain_cache: dict | None = None, case_sensitive=(), competitor_sites=()) -> dict:
    """构造 config（normalize_config 的内部产物形态）。

    对象集 = 目标品牌 + Case 里的配置竞品（数量不限）+ 词表中的开放品牌。
    词表中命中目标/配置竞品的条目只做别名与域名合并，不重复计入。
    别名按首次登记者归属，跨对象重名的别名被丢弃，避免同一写法记到两个品牌。
    """
    objects: list[dict] = []
    alias_owner: dict[str, str] = {}

    def add(name, domains, aliases, role, order, exclude_canonical=False, same_category=True):
        object_id = ("target" if role == "target"
                     else f"competitor-{order:02d}" if role == "competitor"
                     else f"open-{order:02d}")
        obj = {
            "object_id": object_id,
            "role": role,
            "display_order": order,
            "canonical_name": name,
            "official_domains": [d for d in (normalize_host(x) for x in domains) if d],
            "aliases": [],
            "object_scope": "brand",
            # 是否同类品牌：目标品牌和配置竞品是；开放品牌默认同类，只有显式 false 才排除。
            # sources._classify_official 据此决定其官网算不算「竞品网站」。
            "same_category": same_category if isinstance(same_category, bool) else True,
            # 配置竞品可挂在指定主题上（Case competitor.topics）；空 = 所有主题都展示。
            # 2026-11-11 Suda：不再限制 3 个配置竞品，每条产品线各挂 3 个。
            "topics": [],
        }
        merge_lexicon(obj, aliases, domains, alias_owner)
        # 规范名默认也当别名用（大多数品牌的名字本身就是识别词）。但有些品牌名是普通英文词
        # （Nothing、One、Play），裸词会命中句首的普通用法（Nothing inserted into your ear canal），
        # 这时用 exclude_canonical 只认词表里带型号的写法。
        if not exclude_canonical and name not in obj["aliases"]:
            obj["aliases"].insert(0, name)
            alias_owner.setdefault(normalize_text(name), object_id)
        objects.append(obj)
        return obj

    add(case["brand"], [case["official_domain"]], [case["brand"]], "target", 0)
    for index, comp in enumerate(case["competitors"], 1):
        obj = add(comp["name"], [comp["domain"]], [comp["name"]], "competitor", index,
                  bool(comp.get("exclude_canonical_alias")))
        obj["topics"] = [str(t).strip() for t in (comp.get("topics") or []) if str(t).strip()]

    # 一遍：把词表条目并入已存在的目标 / 配置竞品（按 type、名称、域名匹配）
    unresolved = []
    for entry in lexicon_entries:
        match = None
        entry_domains = {normalize_host(d) for d in entry["domains"] if d}
        entry_name = normalize_text(entry["name"])
        for obj in objects:
            if entry["type"] == "target" and obj["object_id"] == "target":
                match = obj
                break
            if entry_name == normalize_text(obj["canonical_name"]):
                match = obj
                break
            if entry_domains & set(obj["official_domains"]):
                match = obj
                break
            # 名称词元包含：Case 写「iQIYI International」而词表写「iQIYI」时，
            # 仅靠全名相等与域名交集都匹配不上，条目会另起一个「开放品牌」对象，
            # 把同一个品牌的提及量拆到两处、静默污染声量分母（2026-09-22 实测）。
            # 用词元集合判断，避免 "Viu"/"ViuTV" 这类子串误并。
            if _name_tokens_subset(entry_name, normalize_text(obj["canonical_name"])):
                match = obj
                print(f"词表条目 {entry['name']!r} 按名称词元并入 {obj['canonical_name']!r}",
                      file=sys.stderr)
                break
        if match:
            merge_lexicon(match, entry["aliases"], entry["domains"], alias_owner)
        else:
            unresolved.append(entry)

    # 二遍：其余条目作为开放品牌，排在配置竞品之后
    n_configured = len([o for o in objects if o["role"] == "competitor"])
    for entry in unresolved:
        add(entry["name"], entry["domains"], entry["aliases"], "open",
            n_configured + len([o for o in objects if o["role"] == "open"]) + 1,
            bool(entry.get("exclude_canonical_alias")),
            same_category=entry.get("same_category") is not False)

    # 词表顶层 case_sensitive_aliases：每个品牌只挂属于自己的写法，识别时由 core 过滤
    for obj in objects:
        own = core_util.case_sensitive_for(obj["aliases"], case_sensitive)
        if own:
            obj["case_sensitive_aliases"] = own

    config = {
        "schema_version": "geo-presales-config/v1",
        "run_id": RUN_ID,
        "config_version": "1",
        "topic": " / ".join(topics),
        "topics": [{"topic_id": topic,
                    "topic_type": "coverage" if index == 0 else "depth",
                    "topic": topic} for index, topic in enumerate(topics)],
        "target_attributes": [],
        "market": "SEA",
        "language": "en",
        "platform": "multi",
        "audiences": [],
        "supplemental_context": "",
        "avoid_expressions": [],
        "objects": objects,
        # 售前 HTML 报告口径（Suda 2026-11-07）：核心洞察与可见度的提及类、引用类指标都看发现＋替代，
        # 问题解决不统计提及率（2026-11-11）；引用模块（sources）统计全部意图类型，由 build_sources 自己算。
        # core 缺省仍是只看 Discovery（上传 CSV 口径）。
        "visibility_intent_groups": VISIBILITY_INTENT_GROUPS,
        "competitor_site_domains": list(competitor_sites),
        "citation_scope": "visibility",
        "target_object_id": "target",
        "quotas": {"total": 0},
        "sample_policy": "first_valid_per_question",
        "rank_policy": "configured_objects_first_appearance_v1",
        "source_taxonomy_version": "prd-8-types-v1",
        # 引用来源分类不是封闭集合：内置白名单之外，按运行时缓存判读
        "domain_category_cache": dict(domain_cache or {}),
        "sentiment_confidence_threshold": 0.78,
        "ruleset_version": "report-builder-v1",
        "frozen_at": now_iso(),
    }
    config["config_hash"] = sha256_obj(config)
    return config


def brand_name_hints(objects: list[dict], product_line: str = "") -> list[str]:
    """品牌名体检：提示疑似把产品线、系列名写进品牌名的写法（Suda 2026-12-04）。

    品牌名用买家或行业常用的代表性名称（`Braun`），不是机械取最短；产品线、系列名不进品牌名。
    机器分不清哪些词是产品线，这里只抓确定会出问题的两种，全部只提示、不拦截：
    名字里有产品线常用的间隔号（`Silk·expert`）、名字包含 Case 的产品线。
    """
    hints: list[str] = []
    line = normalize_text(product_line or "")
    for obj in objects:
        name = str(obj.get("canonical_name") or "").strip()
        if not name:
            continue
        if any(mark in name for mark in ("·", "•")):
            hints.append(f"{name}：名字含间隔号，疑似把产品线/系列名写进了品牌名")
            continue
        if obj.get("role") in ("target", "competitor"):
            if len(line) >= 4 and line in normalize_text(name):
                hints.append(f"{name}：名字含产品线「{product_line}」")
    return hints


def merge_lexicon(obj: dict, aliases, domains, alias_owner: dict) -> None:
    """把词表的别名与域名并入对象；跨对象重名的别名丢弃。"""
    for domain in domains:
        normalized = normalize_host(domain)
        if normalized and normalized not in obj["official_domains"]:
            obj["official_domains"].append(normalized)
    for alias in aliases:
        alias = str(alias).strip()
        if not alias:
            continue
        key = normalize_text(alias)
        owner = alias_owner.get(key)
        if owner and owner != obj["object_id"]:
            continue
        alias_owner[key] = obj["object_id"]
        if alias not in obj["aliases"]:
            obj["aliases"].append(alias)


def build_question_bank(rows: list[dict], config: dict, topics: list[str]) -> dict:
    topic_index = {topic: index for index, topic in enumerate(topics)}
    questions = []
    for index, row in enumerate(rows, 1):
        # 题号默认按行序；题库给了 id 列就用它（删题、改类型、调序都不再改变编号，
        # 采集文件名与译文键都绑在题号上，编号一动全部错位）。
        question_id = str(row.get("id") or "").strip() or f"{index:04d}"
        topic = str(row.get("topic") or "").strip()
        if topic not in topic_index:
            raise SystemExit(f"题库第 {index} 行主题 {topic!r} 不在 Case 主题内：{topics}")
        csv_intent = str(row.get("diagnosis_intent") or "").strip()
        backend_intent = CSV_INTENT_MAP.get(
            str(csv_intent).strip().casefold().removeprefix("intent:").strip())
        if not backend_intent:
            raise SystemExit(f"题库第 {index} 行诊断意图无法映射：{csv_intent!r}")
        # analysis_type 取题库 question_types（Discovery 为 visibility,sentiment）。
        # 选词导出的五列上传 CSV 没有这一列：按 geo-metrics core sentiment.default_question_types 补
        # （发现、替代、对比、评估、信任进情感样本），
        # 否则情感样本恒为 0（Zhiqinghe 2026-11-26）。
        analysis_type = (str(row.get("question_types") or "").strip()
                         or core_sentiment.default_question_types(backend_intent))
        tags = [t.strip() for t in str(row.get("tags") or "").split(",") if t.strip()]
        questions.append({
            "question_id": question_id,
            "generation_sequence": index,
            "question_text": str(row["query"]).strip(),
            "question_zh": str(row.get("question_zh") or "").strip() or None,
            # 题在哪些市场问（region 列，可多值「KE,NG」）。同一句提示词在几个市场都问时只占一个题号，
            # 采集文件在各市场目录下用同一个题号；留空 = 所有市场都问（旧题库口径）。
            "regions": parse_regions(row.get("region")),
            "question_type": "generic" if backend_intent in {"discovery", "market_perception", "information"} else "branded",
            "funnel_intent": FUNNEL_OVERRIDE.get(backend_intent, "recommendation"),
            "diagnostic_intent": backend_intent,
            "analysis_type": analysis_type,
            "metric_scopes": None,
            "topic_id": topic,
            "topic_type": "coverage" if topic_index[topic] == 0 else "depth",
            "attribute_ids": [],
            "source": {"claimed_intent": csv_intent, "claimed_question_types": analysis_type,
                       "tags": tags},
        })
    return {
        "schema_version": "geo-presales-question-bank/v1",
        "run_id": config["run_id"],
        "quotas": config["quotas"],
        "questions": questions,
        "question_bank_hash": sha256_obj(questions),
        "warnings": [],
    }


# --------------------------------------------------------------- 采集数据加载

def discover_sample_files(folder: Path, questions: list[dict]):
    """把一个平台×市场的采集文件归属到题。

    归属优先看 ``task_result.prompt`` 与题库正文的比对；**题面缺失时回退到文件名题号**。
    两种布局都能吃：

    - **按题号命名**：``0001.json``…``00NN.json``，文件名即题号。
    - **按题面标识命名**：``BOT-T1-D01.json``，靠题面比对归属，同一题多份按文件名排重复序号。

    为什么必须回退：AIO 的响应里**没有 ``prompt`` 字段**（100/100 为空）、ChatGPT 有 73/100 为空，
    只按题面归属会把这两个平台整批丢成 ``UNMATCHED_SAMPLE_FILE``——实测 AIO 归零、全量分母从
    264 掉到 152。这类缺失是平台结构决定的，不是采集错误。

    为什么回退要留痕：文件名题号**不总是**题号（botslab 那批是 5 题 × 15 次重复，``0001.json``
    不是第 1 题）。所以回退只在「题面为空」时启用，且必须记 ``FILENAME_FALLBACK``，不静默错配；
    题面存在但对不上任何题时仍报 ``UNMATCHED_SAMPLE_FILE``，那才是真错位。

    返回 ``(files, issues)``，``files`` 为 ``[(path, question_id, repeat_index)]``。
    """
    by_prompt = {
        normalize_text(q["question_text"]): q["question_id"]
        for q in questions if q.get("question_text")
    }
    known_qids = {q["question_id"] for q in questions}
    grouped: dict[str, list[Path]] = defaultdict(list)
    issues: list[dict] = []
    fallbacks: list[dict] = []

    for path in sorted(folder.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        result = payload.get("task_result") or {}
        # 题面回显：Grok 叫 user_query，Alexa 叫 user_text
        prompt = str(result.get("prompt") or result.get("user_query") or result.get("user_text") or "").strip()
        qid = by_prompt.get(normalize_text(prompt)) if prompt else None
        if qid:
            grouped[qid].append(path)
            continue
        if not prompt:
            # 题面缺失：回退到文件名题号，留痕。多轮采集的文件名是 0001-r2.json，
            # 去掉 -rN 再对题号，否则第 2、3 次运行会被当成没归属而丢掉（AIO 全部不回传题面）。
            stem = path.stem.strip()
            base = re.sub(r"-r\d+$", "", stem)
            candidate = stem if stem in known_qids else (
                base if base in known_qids else (
                    base.zfill(4) if base.isdigit() and base.zfill(4) in known_qids else None))
            if candidate:
                grouped[candidate].append(path)
                fallbacks.append({"code": "FILENAME_FALLBACK", "file": str(path),
                                  "question_id": candidate})
                continue
        issues.append({
            "code": "UNMATCHED_SAMPLE_FILE", "file": str(path),
            "prompt": prompt[:120] or None,
        })

    if fallbacks:
        issues.extend(fallbacks)

    # 运行次数按文件名里的 -rN 排，不能按字符串排：`0001-r2.json` 的 `-` 排在 `0001.json` 的 `.`
    # 前面，按字符串排会把第 2 次当成第 1 次，facts 里的「第几次」和文件名对不上（2026-11-11 审计发现）。
    def _run_number(path: Path) -> int:
        match = re.search(r"-r(\d+)$", path.stem)
        return int(match.group(1)) if match else 1

    files: list[tuple[Path, str, int]] = []
    for qid, paths in grouped.items():
        for index, path in enumerate(sorted(paths, key=lambda item: (_run_number(item), item.name)), 1):
            files.append((path, qid, index))
    files.sort(key=lambda item: (item[1], item[2]))
    return files, issues


def load_samples(collect_dir: Path, region: str, platform: str,
                 questions: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    folder = collect_dir / f"scraper.{platform}" / region
    if not folder.is_dir():
        # 平台×市场的组合可以缺：市场是按各平台并集发现的，缺席记一条 issue 即可，
        # 不因为某个平台没采某个市场就中断整次构建。
        return [], [{
            "code": "PLATFORM_REGION_ABSENT",
            "platform": platform, "region": region, "folder": str(folder),
        }], []
    text_field = ANSWER_FIELD[platform]
    # 题库按市场写时只匹配本市场问的题：其他市场独有的题不该出现在这个目录，也不该报缺文件。
    # 同一句提示词在几个市场都问，要写成一行、region 填「KE,NG」，不要拆成两行——拆开后
    # by_prompt 里后一道覆盖前一道，被覆盖的题显示「无答案」（2026-11-11 Oraimo 实测 26 对）。
    region_questions = [q for q in questions if not q.get("regions") or region in q["regions"]]
    files, discover_issues = discover_sample_files(folder, region_questions)
    issues = [*discover_issues]
    order_issues: list[dict] = []
    repeat_totals = Counter(qid for _, qid, _ in files)

    # 把归属结果按题分组，供「缺文件」判定与题面顺序核对
    found_questions = {qid for _, qid, _ in files}
    # 只看本市场的题：题库按市场写，其他市场的题本来就不该出现在这个目录里
    for question in region_questions:
        if question["question_id"] not in found_questions:
            issues.append({
                "code": "MISSING_SAMPLE_FILE",
                "sample_id": f"{platform}-{region}-{question['question_id']}",
            })

    samples: list[dict] = []
    for path, qid, repeat_index in files:
        sample_id = f"{platform}-{region}-{qid}-r{repeat_index:02d}"
        question = next(q for q in questions if q["question_id"] == qid)
        payload = json.loads(path.read_text(encoding="utf-8"))
        task_result = payload.get("task_result") or {}
        text = str(task_result.get(text_field) or "")

        reported_prompt = str(task_result.get("prompt") or task_result.get("user_query")
                              or task_result.get("user_text") or "").strip()
        if reported_prompt and normalize_text(reported_prompt) != normalize_text(question["question_text"]):
            order_issues.append({
                "code": "PROMPT_ORDER_MISMATCH", "platform": platform, "region": region,
                "question_id": qid, "file": path.name,
            })

        citations = _citation_entries(platform, task_result, text)
        for index, citation in enumerate(citations, 1):
            citation["raw_citation_id"] = f"C-{platform}-{region}-{qid}-r{repeat_index:02d}-{index:03d}"

        # 品牌匹配用去引用正文（剥引用标记 + 清商品卡商家列）；引用统计仍用原文。
        ranking_text = de_cite.blank_merchant_columns(
            de_cite.strip_citations(text, task_result.get("follow_up_form")))
        # 失败页判定走 core 的唯一实现，不在这里复刻签名表。
        # 只判空串会漏掉模型失败页（"I encountered an error doing what you asked.
        # Could you try again?" 之类），把失败页当成正常回答计入分母——静默稀释、不报错。
        eligible, invalid_code = answer_validity(text)
        samples.append({
            "sample_id": sample_id,
            "question_id": qid,
            "repeat_index": repeat_index,
            "repeat_total": repeat_totals[qid],
            "engine": platform,
            "status": str(payload.get("status") or "success"),
            "analysis_eligible": eligible,
            "answer_text": text,
            "ranking_text": ranking_text,
            "citations": citations,
            # 商品卡抽取走 core 的唯一实现；AIO 只取 source[type=product]，不取 SERP products 区块。
            "product_cards": extract_product_cards(platform, task_result),
            "error_code": invalid_code,
            "error_message": None,
            "provenance": {"source_shape": "platform_json", "source_file": str(path),
                           "platform": platform, "region": region,
                           "product_field_returned": product_field_returned(platform, task_result)},
        })
    return samples, issues, order_issues


def build_answers_index(collect_dir: Path, config: dict, bank: dict, run_root: Path,
                        regions: list[str]):
    """每个 (region, platform) 跑一次 prepare_answers，缓存答案文档。"""
    index: dict[tuple[str, str], dict] = {}
    issues, order_issues = [], []
    for region in regions:
        for platform in PLATFORM_DIRS:
            samples, sample_issues, order = load_samples(collect_dir, region, platform,
                                                         bank["questions"])
            issues.extend(sample_issues)
            order_issues.extend(order)
            index[(region, platform)] = prepare_answers(run_root, config, bank,
                                                        {"samples": samples})
    return index, issues, order_issues


# --------------------------------------------------------------- 切片产出

def collect_answers(index: dict, region: str, platform: str, topic: str,
                    regions: list[str]) -> list[dict]:
    """platform 为平台显示名（""=全部平台），index 按平台目录名索引。

    region 为 "" 表示「全部国家」：把各市场样本合池后按同样的 (platform, topic)
    口径计算。sample_id 内含 market 与平台，合池后 answer_id 仍唯一。
    """
    platforms = [LABEL_TO_DIR[platform]] if platform else PLATFORM_DIRS
    markets = [region] if region else regions
    out = []
    for name in platforms:
        for market in markets:
            for answer in index[(market, name)]["answers"]:
                if not in_topic(answer, topic):
                    continue
                out.append(answer)
    return out


def answers_doc(answers: list[dict]) -> dict:
    return {
        "schema_version": "geo-presales-answers/v1",
        "run_id": RUN_ID,
        "answers": answers,
        "answers_hash": sha256_obj(answers),
        "rank_policy": "configured_objects_first_appearance_v1",
        "sample_policy": "first_valid_per_question",
    }


def target_of(answer: dict, target_id: str = "target") -> dict:
    return next(item for item in answer["objects"] if item["object_id"] == target_id)


def is_valid(answer: dict) -> bool:
    return answer.get("validity") == "valid"


def is_discovery(answer: dict) -> bool:
    return answer.get("diagnostic_intent") == "discovery"


# 提及类指标的样本：全部意图类型（Suda 2026-11-23，推翻 2026-11-11 只算发现、替代）。
# 题面点名品牌的题提及率接近 100%，由看报告的人按主题、意图类型筛选自行排除，模块层不再整列置空。
VISIBILITY_INTENT_GROUPS = [list(INTENT_LABEL.keys())]
# 意图类型切片：放在 topic 位上，键写成「类型:发现」，前端选了意图类型、没选主题时用它
TYPE_TOPIC_PREFIX = "类型:"


def visibility_scope(answers: list[dict], config: dict) -> list[dict]:
    return visibility_answers(config, [a for a in answers if is_valid(a)])


def in_topic(item: dict, topic: str) -> bool:
    """题或回答是否属于这个切片的 topic 位：空 = 全部；「类型:X」= 意图类型 X；其余 = 主题。"""
    if not topic:
        return True
    if topic.startswith(TYPE_TOPIC_PREFIX):
        return INTENT_LABEL.get(item.get("diagnostic_intent"), "") == topic[len(TYPE_TOPIC_PREFIX):]
    return item.get("topic_id") == topic


def is_sentiment_question(answer: dict) -> bool:
    """情绪样本 = analysis_type 含 sentiment 的题（口径：canonical-intent-mapping）。"""
    return "sentiment" in str(answer.get("analysis_type") or "").casefold()


def build_slice(region: str, platform: str, topic: str, config: dict, bank: dict,
                index: dict, per_platform: dict, regions: list[str],
                source_limit: int = DEFAULT_SOURCE_LIMIT) -> dict:
    answers = collect_answers(index, region, platform, topic, regions)
    metrics = compute_metrics(config, bank, answers_doc(answers))

    rows = []
    for obj in config["objects"]:
        entry = metrics["overview"]["objects"][obj["object_id"]]
        rows.append({
            "object_id": obj["object_id"],
            "role": obj["role"],
            "topics": obj.get("topics") or [],
            "name": obj["canonical_name"],
            "domain": (obj["official_domains"] or [""])[0],
            "mention_rate": entry["mention_rate"]["raw"],
            "share_of_voice": entry["share_of_voice"]["raw"],
            "average_rank": entry["average_rank"]["raw"],
            "citation_share": entry["citation_share"]["raw"],
            "linked_mention_rate": entry["linked_mention_rate"]["raw"],
            "linked_mention_numerator": entry["linked_mention_rate"]["numerator"],
            "linked_mention_denominator": entry["linked_mention_rate"]["denominator"],
        })
    row_by_id = {row["object_id"]: row for row in rows}

    # 展示集合：目标 + 本主题所属产品线的配置竞品 + 提及率最高的 1 个开放品牌。
    # 配置竞品挂了主题（Case competitor.topics）就只在对应主题的切片里展示；
    # 全部主题切片与「类型:X」意图切片展示全部配置竞品（2026-11-11 放开 3 个上限）。
    topic_filtered = bool(topic) and not topic.startswith(TYPE_TOPIC_PREFIX)

    def _show_configured(row):
        if row["object_id"] == "target":
            return True
        if row["role"] != "competitor":
            return False
        if not topic_filtered or not row["topics"]:
            return True
        return topic in row["topics"]

    configured = [r for r in rows if _show_configured(r)]
    open_rows = sorted([r for r in rows if r["role"] == "open"],
                       key=lambda r: (-(r["mention_rate"] or 0), r["name"]))
    # 展示集合：本品与配置竞品必留，按提及率补开放品牌到合计 DISPLAY_BRAND_TOTAL 个（Suda 2026-12-11）。
    display = configured + open_rows[:max(0, DISPLAY_BRAND_TOTAL - len(configured))]
    by_mention = sorted(display, key=lambda r: (-(r["mention_rate"] or 0), r["role"] != "target"))
    rank_lookup = rank_lookup_of(rows)
    max_rate = max([r["mention_rate"] or 0 for r in by_mention] or [0])

    mention_rows, share_values, fill_index = [], [], 0
    for row in by_mention:
        if row["object_id"] == "target":
            fill, label = "gold", f"{row['name']} ★"
        else:
            fill = COMPETITION_FILLS[fill_index % len(COMPETITION_FILLS)]
            fill_index += 1
            label = row["name"]
        mention_rows.append([
            label, row["domain"], fmt_pct(row["mention_rate"]),
            bar_width(row["mention_rate"], max_rate), fill,
            rank_lookup.get(row["object_id"]),
        ])
        # 声量份额无分母时为「—」而不是 0：空切片没有可分配的份额，
        # 写 0 会被读成「有 0% 份额」，与 verify 复算的「—」冲突。
        share_values.append(None if row["share_of_voice"] is None
                            else round(row["share_of_voice"] * 100, 1))

    rank_rows = []
    for row in sorted(display, key=lambda r: (r["average_rank"] if r["average_rank"] is not None else 999)):
        label = f"{row['name']} ★" if row["object_id"] == "target" else row["name"]
        item = [label, row["domain"], fmt_num(row["average_rank"])]
        if row["object_id"] == "target":
            item.append("target")
        rank_rows.append(item)

    # matrix：列 = meta.platforms，值取同 region + 同 topic 的逐平台切片
    matrix = {"platforms": list(PLATFORM_LABELS)}
    for metric in ("mention", "share", "rank", "sent", "official"):
        matrix[metric] = []
    for row in by_mention:
        object_id = row["object_id"]
        label = f"{row['name']} ★" if object_id == "target" else row["name"]
        values = {"mention": [], "share": [], "rank": [], "sent": [], "official": []}
        for platform_label in PLATFORM_LABELS:
            sub = (per_platform.get((region, platform_label, topic)) or {}).get("_rows", {})
            peer = sub.get(object_id, {})
            values["mention"].append(pct_num(peer.get("mention_rate")))
            values["share"].append(pct_num(peer.get("share_of_voice")))
            values["rank"].append(round1(peer.get("average_rank")))
            values["sent"].append(None)  # 情感判读待 attach_sentiment 接入
            values["official"].append(pct_num(peer.get("citation_share")))
        for metric, vals in values.items():
            matrix[metric].append({"name": label, "target": object_id == "target",
                                   "vals": vals})

    target = row_by_id["target"]
    return {
        "kpis": {
            "mention_rate": fmt_pct(target["mention_rate"]),
            # 排名不存在为「—」：未进入榜单即视为末位（纳入对象总数）
            "mention_rank": str(rank_lookup.get("target", len(rows))),
            "share_of_voice": fmt_pct(target["share_of_voice"]),
            "average_rank": fmt_num(target["average_rank"]),
            "official_share": fmt_pct(metrics["citations"]["official_share"]["raw"]),
            # 官网引用率：正文至少引用一次官网的 Discovery 回答数 ÷ Discovery 有效回答数（口径见
            # core metrics）。按回答计票，与引用份额（按次数）、带官网的提及率（分母是被提及回答）不同。
            "official_citation_rate": fmt_pct(metrics["citations"]["official_citation_rate"]["raw"]),
            "official_citation_counts": (
                f"{metrics['citations']['official_citation_rate']['numerator']}/"
                f"{metrics['citations']['official_citation_rate']['denominator']}"),
            # 带官网的提及率：被提及的 Discovery 回答里正文引用过官网的占比（口径见 core metrics）。
            # 分子/分母随值一起给，前端显示「n/N」——提及次数少时百分比会大幅跳动。
            "linked_mention_rate": fmt_pct(target["linked_mention_rate"]),
            "linked_mention_counts": (f"{target['linked_mention_numerator']}/"
                                      f"{target['linked_mention_denominator']}"),
        },
        "competition": {"mention": mention_rows, "share": share_values, "rank": rank_rows},
        # 可见度与情感共用的展示品牌（按提及率降序，与 competition.mention 同集）。
        # 情感模块只显示这一组品牌；未判读的品牌显示「—」。
        "brand_display": [row["name"] for row in by_mention],
        # 完整纳入品牌分布（不受展示品牌集影响）：声量份额与平均提及
        # 位置的分母本来就是这一整集，出报告口径说明或核对时需要看全量。
        "competition_all": [
            {
                "name": row["name"],
                "domain": row["domain"],
                "role": row["role"],
                "mention_rate": row["mention_rate"],
                "share_of_voice": row["share_of_voice"],
                "average_rank": row["average_rank"],
                "linked_mention_rate": row["linked_mention_rate"],
                "rank": rank_lookup.get(row["object_id"]),
            }
            for row in sorted(rows, key=lambda r: (-(r["mention_rate"] or 0), r["name"]))
        ],
        "matrix": matrix,
        "sources": build_sources(metrics, answers, source_limit),
        "sentiment": build_sentiment(answers),
        # Shopping GEO 统计块：按平台分开（全部平台切片只给 by_platform，不合池）。
        # 只供统计与下游读取，不进售前 HTML（render_report.slim_for_html 剥掉）。
        "shopping": metrics["shopping"],
        "records": build_records(answers, bank["questions"], topic, all_objects(config)),
        "_rows": {row["object_id"]: row for row in rows},
        "_counts": {
            "answers": len(answers),
            "valid_answers": sum(1 for a in answers if is_valid(a)),
            "discovery_answers": sum(1 for a in answers if is_valid(a) and is_discovery(a)),
            "visibility_answers": len(visibility_scope(answers, config)),
        },
    }


def build_facts(index: dict, config: dict, regions: list[str]) -> dict:
    """逐条有效回答的事实表，供报告页面按多选筛选现算指标（2026-11-07，Suda 要数据筛选多选）。

    预算切片只覆盖单选组合；多选（几个平台、几种意图类型、几个主题合在一起）在页面里把
    选中的回答筛出来，按与 build_slice 同一套公式算。只存可加的原始事实，不存百分比：
      answers[i] = {r 市场, p 平台显示名, q 题号, n 第几次, m [[对象下标, 位置]], c [[官网归属对象下标|-1,
                    域名下标, 来源类型下标, 页面下标|-1, 是否表格行, host 下标|-1]], s 商品卡|null}
      s = {f 本条是否带商品字段（1/0/null）, t 卡数, k [[对象下标|-1, 卡位, 是否官网链接, SKU 下标|-1]]}
    顺序与 collect_answers 一致（平台 → 市场 → 回答），页面按这个顺序遍历，页面类别取首次出现、
    域名类别并列取先出现的，结果才和预算切片一致。assets/report-engine.js 是消费方，
    scripts/check_engine_parity.js 逐切片对账。
    """
    from geo_presales_core.shopping import UNMATCHED_SKU, sku_of
    objects = all_objects(config)
    obj_index = {obj["object_id"]: i for i, obj in enumerate(objects)}
    sku_map = config.get("sku_map") or []
    sku_names = [rule["name"] for rule in sku_map] + ([UNMATCHED_SKU] if sku_map else [])
    domains: dict[str, int] = {}
    hosts: dict[str, int] = {}
    urls: dict[str, int] = {}
    stypes: dict[str, int] = {}

    def slot(table: dict, key: str) -> int:
        if key not in table:
            table[key] = len(table)
        return table[key]

    out = []
    for name in PLATFORM_DIRS:
        for market in regions:
            for answer in index[(market, name)]["answers"]:
                if not is_valid(answer):
                    continue
                mentions = [[obj_index[o["object_id"]], o.get("report_rank")]
                            for o in answer["objects"] if o["mentioned"] and o["object_id"] in obj_index]
                cites = []
                for c in answer["citations"]:
                    owner = c.get("matched_official_object_id")
                    domain = core_util.display_domain(c.get("host") or "", c.get("registrable_domain")) or ""
                    host = core_util.normalize_host(c.get("host") or "")
                    canonical = c.get("canonical_url")
                    cites.append([obj_index.get(owner, -1) if owner else -1,
                                  slot(domains, domain), slot(stypes, c.get("source_type") or "other"),
                                  slot(urls, canonical) if canonical else -1,
                                  1 if c.get("in_table_row") else 0,
                                  slot(hosts, host) if host else -1])
                shop = None
                cards = answer.get("product_cards")
                if cards is not None:
                    flag = (answer.get("provenance") or {}).get("product_field_returned")
                    shop = {"f": None if flag is None else (1 if flag else 0), "t": len(cards), "k": [
                        [obj_index.get(card.get("object_id"), -1) if card.get("object_id") else -1,
                         card["position"],
                         1 if any(o.get("channel") == "official" for o in card.get("offers") or []) else 0,
                         sku_names.index(sku_of(card, sku_map)) if sku_map and card.get("object_id") == "target" else -1]
                        for card in cards]}
                out.append({"r": market, "p": DIR_TO_LABEL[name], "q": int(answer["question_id"]),
                            "n": answer.get("repeat_index") or 1, "m": mentions, "c": cites, "s": shop})
    return {
        "schema": "geo-presales-report-facts/v1",
        "objects": [{"name": o["canonical_name"], "role": o["role"],
                     "domain": (o.get("official_domains") or [""])[0],
                     "topics": o.get("topics") or []} for o in objects],
        "domains": list(domains),
        "hosts": list(hosts),
        "urls": list(urls),
        "source_types": [{"key": k, "bucket": SOURCE_BUCKET.get(k, ("其他", ""))[0]} for k in stypes],
        "bucket_order": SOURCE_BUCKET_ORDER,
        "bucket_fill": {name: fill for name, fill in SOURCE_BUCKET.values()},
        "competition_fills": COMPETITION_FILLS,
        "visibility_groups": [[INTENT_LABEL[k] for k in group] for group in VISIBILITY_INTENT_GROUPS],
        # 与 core SHOPPING_SCOPE_INTENTS 同一口径（2026-11-23 改为全部意图），页面引擎多选时据此现算
        "shopping_scope": [INTENT_LABEL[k] for k in SHOPPING_SCOPE_INTENTS if k in INTENT_LABEL],
        "sku_names": sku_names,
        "source_limit": None,   # main 里填
        "answers": out,
    }


def rank_lookup_of(rows: list[dict]) -> dict:
    """按提及率降序的并列名次（1,2,2,4），目标品牌与全部纳入对象一起排序。

    空切片（全部对象都没有提及率）没有可比较的名次，返回 `—` 而不是 0：
    旧版把哨兵 `last_value` 初始化成 `None`，首行 mention_rate 也是 `None` 时
    比较恒为相等、`last_rank` 停在 0，于是全表都写 0，且与 verify 复算的 1 冲突。
    """
    if all(r["mention_rate"] is None for r in rows):
        return {r["object_id"]: "—" for r in rows}
    ordered = sorted(rows, key=lambda r: (-(r["mention_rate"] or 0), r["name"]))
    lookup, last_value, last_rank = {}, None, 0
    for index, row in enumerate(ordered, 1):
        if row["mention_rate"] != last_value:
            last_rank, last_value = index, row["mention_rate"]
        lookup[row["object_id"]] = last_rank
    return lookup


def _top(ranked: list, limit: int) -> list:
    """按 limit 截取已排好序的列表；limit <= 0 表示全量。"""
    return ranked[:limit] if limit > 0 else ranked


def build_sources(metrics: dict, answers: list[dict],
                  source_limit: int = DEFAULT_SOURCE_LIMIT) -> dict:
    """引用来源结构：统计全部意图类型的有效回答（Suda 2026-11-07），按筛选收窄。

    核心洞察的引用份额、引用率只看发现＋替代（compute_metrics），这里的总数、引用份额、引用率
    全部从全部有效回答自己算，不读 metrics["citations"]。

    域名、页面、官网页面三张榜按 source_limit 截取：售前默认 Top 20，售后传 0 出全量
    （Suda 2026-10-19）。渲染层分页展示，不在数据层再截。
    """
    discovery = [a for a in answers if is_valid(a)]  # 变量名沿用；2026-11-07 起是全部有效回答
    page_answers: dict[str, set] = defaultdict(set)
    page_meta: dict[str, dict] = {}
    domain_types: dict[str, Counter] = defaultdict(Counter)
    host_types: dict[str, Counter] = defaultdict(Counter)
    host_domain: dict[str, str] = {}
    raw_page_counts: Counter = Counter()
    official_page_counts: Counter = Counter()
    target_mention_by_answer: dict[str, bool] = {}
    for answer in discovery:
        target_mention_by_answer[answer["answer_id"]] = target_of(answer)["mentioned"]
        for citation in answer["citations"]:
            # 域名计数不看 canonical_url：没有规范化 URL 的引用也有 host，引擎侧同样计入，
            # 这里跳过会让域名份额和渲染层对不上（2026-11-18 修）。
            source_type = citation.get("source_type") or "other"
            domain = core_util.display_domain(citation.get("host") or "", citation.get("registrable_domain")) or ""
            if domain:
                domain_types[domain][source_type] += 1
                host = core_util.normalize_host(citation.get("host") or "")
                if host:
                    host_types[host][source_type] += 1
                    host_domain[host] = domain
            canonical = citation.get("canonical_url")
            if not canonical:
                continue
            page_meta.setdefault(canonical, {"type": source_type})
            page_answers[canonical].add(answer["answer_id"])
            raw_page_counts[canonical] += 1
            if citation.get("matched_official_object_id") == "target":
                official_page_counts[canonical] += 1

    raw_total = sum(len(answer["citations"]) for answer in discovery)
    official_raw = sum(1 for answer in discovery for c in answer["citations"]
                       if c.get("matched_official_object_id") == "target")
    official_cited = sum(1 for answer in discovery
                         if any(c.get("matched_official_object_id") == "target" for c in answer["citations"]))

    # 引用一律按「实际引用次数」统计：同一 URL 在一篇里被引两次就算两次。份额、挑选、
    # 排序全部按未去重次数；去重（到回答 / 到 URL）只用于 citation_units.unique_sources
    # 这类「有多少个不同来源」的信息计数，绝不进任何份额的分子或分母，也不参与排序。
    bucket_counts: Counter = Counter()
    for answer in discovery:
        for citation in answer["citations"]:
            source_type = citation.get("source_type") or "other"
            bucket_counts[SOURCE_BUCKET.get(source_type, ("其他", ""))[0]] += 1
    # 按引用条数降序展示，数值相同的按固定类别顺序兜底，保证结果稳定可复算。
    types_rows = []
    for bucket in sorted(SOURCE_BUCKET_ORDER, key=lambda name: (-bucket_counts.get(name, 0),
                                                               SOURCE_BUCKET_ORDER.index(name))):
        count = bucket_counts.get(bucket, 0)
        fill = next(f for name, f in SOURCE_BUCKET.values() if name == bucket)
        types_rows.append([bucket,
                           fmt_pct(count / raw_total) if raw_total else "—",
                           str(count), fill])

    # 域名引用份额与 KPI 官网引用份额、类别、页面同口径：分子是该域名被引用的
    # 「未去重次数」，分母是全切片未去重引用总数。core 的 top_domains.answer_count
    # 是「去重到回答」的数（引用过该域名的回答数），只能用于挑选/排序，不能当分子——
    # 否则域名被系统性低估（Bewinch 实例：唯一官网域名 bewinch.com 被算成 2.0%，
    # 而官网引用份额 4.5%，同一件事对不上）。这里改用 domain_types 累加的未去重次数，
    # 榜单也按未去重次数排（并列按域名字典序，保证可复算）。
    raw_domain_counts = {d: sum(c.values()) for d, c in domain_types.items()}
    domain_rows = []
    for domain, raw_count in _top(sorted(raw_domain_counts.items(),
                                         key=lambda kv: (-kv[1], kv[0])), source_limit):
        bucket, _ = domain_bucket(domain_types.get(domain))
        share = raw_count / raw_total if raw_total else None
        domain_rows.append([domain, fmt_pct(share) if share is not None else "—", bucket])

    # 第三方阵地用：非「自有网站 / 竞品网站」的来源域名，单独给一份、不参与榜单截断。
    # 原 top8 常被竞品与官网占满，内容规划里的第三方面板会因此空着（2026-09-22 实测）。
    third_party_rows = []
    for domain, raw_count in sorted(raw_domain_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        bucket, majority = domain_bucket(domain_types.get(domain))
        if majority in ("brand_official", "competitor_official"):
            continue
        share = raw_count / raw_total if raw_total else None
        third_party_rows.append([domain, fmt_pct(share) if share is not None else "—", bucket])
        if len(third_party_rows) >= 5:
            break

    # 子域层（2026-12-10 Suda）：域名榜按可注册域名聚合，域名行可展开看下面的子域。
    # 输出的是「非根域 host」——host 与所属域名相同的不出（域名行已经覆盖），所以这批行就是子域。
    # 应用商店页（play.google.com、apps.apple.com）是 google.com、apple.com 的子域，不再单列成域名。
    # 每个域名只出引用次数最多的 HOST_ROWS_PER_DOMAIN 个子域，份额分母与域名榜一致。
    raw_host_counts = {host: sum(counter.values()) for host, counter in host_types.items()}
    hosts_by_domain: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for host, raw_count in raw_host_counts.items():
        domain = host_domain.get(host, "")
        if not domain or host == domain:  # 根域本身不用再列一行，域名行已覆盖
            continue
        hosts_by_domain[domain].append((host, raw_count))
    host_rows = []
    for domain in sorted(hosts_by_domain):
        for host, raw_count in sorted(hosts_by_domain[domain], key=lambda kv: (-kv[1], kv[0]))[:HOST_ROWS_PER_DOMAIN]:
            bucket, _ = domain_bucket(host_types.get(host))
            share = raw_count / raw_total if raw_total else None
            host_rows.append([host, domain, fmt_pct(share) if share is not None else "—", bucket])

    # 页面与官网页面同样按未去重引用次数挑选、排序、算份额（与域名/类别/KPI 一致）。
    # 不用 core 的 top_pages/official_pages——那是「去重到回答」的名次，会让份额大的页排在
    # 份额小的页下面。并列按 URL 字典序，保证可复算。
    page_rows = []
    for url, raw_count in _top(sorted(raw_page_counts.items(), key=lambda kv: (-kv[1], kv[0])),
                               source_limit):
        source_type = (page_meta.get(url) or {}).get("type", "other")
        mentioned = any(target_mention_by_answer.get(aid) for aid in page_answers.get(url, ()))
        share = raw_count / raw_total if raw_total else None
        page_rows.append([url, SOURCE_BUCKET.get(source_type, ("其他", ""))[0],
                          "提及" if mentioned else "未提及",
                          fmt_pct(share) if share is not None else "—"])

    official_rows = [
        [url, fmt_pct(raw_count / raw_total) if raw_total else "—"]
        for url, raw_count in _top(sorted(official_page_counts.items(), key=lambda kv: (-kv[1], kv[0])),
                                   source_limit)
    ]

    # 引用按「实际引用次数」计，不做回答内去重；unique_sources 只用于来源清单展示。
    table_row_markers = 0
    unique_sources: set[str] = set()
    for answer in discovery:
        for citation in answer["citations"]:
            if citation.get("in_table_row"):
                table_row_markers += 1
            canonical = citation.get("canonical_url")
            if canonical:
                unique_sources.add(canonical)

    # 引用率：至少引用一次该来源的回答 ÷ 有效回答（按回答计，与按次数计的引用份额并列；参照现行基线报告样稿）
    answers_n = len(discovery)
    domain_answers: dict[str, set] = defaultdict(set)
    host_answers: dict[str, set] = defaultdict(set)
    type_answers: dict[str, set] = defaultdict(set)
    for answer in discovery:
        for citation in answer["citations"]:
            domain = core_util.display_domain(citation.get("host") or "", citation.get("registrable_domain")) or ""
            if domain:
                domain_answers[domain].add(answer["answer_id"])
            host = core_util.normalize_host(citation.get("host") or "")
            if host:
                host_answers[host].add(answer["answer_id"])
            bucket = SOURCE_BUCKET.get(citation.get("source_type") or "other", ("其他", ""))[0]
            type_answers[bucket].add(answer["answer_id"])

    def rate(ids) -> str:
        return fmt_pct(len(ids) / answers_n) if answers_n else "—"

    rates = {
        "types": {row[0]: rate(type_answers.get(row[0], ())) for row in types_rows},
        "domains": {row[0]: rate(domain_answers.get(row[0], ())) for row in domain_rows},
        "subdomains": {row[0]: rate(host_answers.get(row[0], ())) for row in host_rows},
        "pages": {row[0]: rate(page_answers.get(row[0], ()))
                  for row in page_rows + official_rows},
    }

    return {
        "total_citations": raw_total,
        "official_share": fmt_pct(official_raw / raw_total) if raw_total else "—",
        "official_citation_rate": fmt_pct(official_cited / len(discovery)) if discovery else "—",
        "rates": rates,
        "types": types_rows,
        "domains": domain_rows,
        "subdomains": host_rows,
        "third_party_domains": third_party_rows,
        "pages": page_rows,
        "official_pages": official_rows,
        "citation_units": {
            "occurrences": raw_total,
            "unique_sources": len(unique_sources),
            "occurrences_in_table_rows": table_row_markers,
        },
    }


def build_sentiment(answers: list[dict]) -> dict:
    """情感判读尚未接入：claims / matrix 出空，summary 计数为 0（attach_sentiment.py 接入后覆盖）。"""
    labels: Counter = Counter()
    for answer in answers:
        if not is_valid(answer) or not is_sentiment_question(answer):
            continue
        target = target_of(answer)
        if target.get("sentiment_status") == "accepted" and target.get("sentiment"):
            labels[target["sentiment"]] += 1
    pos, neu, neg = labels["positive"], labels["neutral"], labels["negative"]
    denominator = pos + neg
    return {
        "summary": {
            "total": pos + neu + neg,
            "pos": pos,
            "neu": neu,
            "neg": neg,
            "pos_rate": fmt_pct(pos / denominator) if denominator else "—",
            "neg_rate": fmt_pct(neg / denominator) if denominator else "—",
        },
        "claims": {"pos": [], "neg": []},
        "matrix": {"attributes": [], "brands": [], "cells": []},
    }


def build_records(answers: list[dict], questions: list[dict], topic: str,
                  objects: list[dict]) -> list[dict]:
    object_count = len(objects)
    # 题面是否点名目标品牌，用与正文识别同一套别名匹配，不在渲染层另写一套。
    target_obj = next((o for o in objects if o["role"] == "target"), {"aliases": []})
    target_aliases = list(target_obj["aliases"])
    by_question: dict[str, list[dict]] = defaultdict(list)
    for answer in answers:
        by_question[answer["question_id"]].append(answer)
    records = []
    for question in questions:
        if not in_topic(question, topic):
            continue
        qid = question["question_id"]
        valid = [a for a in by_question.get(qid, []) if is_valid(a)]
        # 题库按市场写（同一句提示词可能只在某一个市场），选地区/平台后没有有效回答的题
        # 不出现在明细里，否则筛选后条数不变（2026-11-11 实测）。
        if not valid:
            continue
        row = {
            "qid": int(qid),
            "en": question["question_text"],
            "zh": question.get("question_zh") or "",
            "topic": question.get("topic_id"),
            "intent": INTENT_LABEL.get(question.get("diagnostic_intent"), ""),
            "tag": "、".join(readable_tags(question["source"].get("tags") or [])),
            "mention_rate": "—",
            "rank": "—",
            "mention_rank": "—",
            "position": "—",
            "share": "—",
            "citation_share": "—",
            "citation_rate": "—",
            "sentiment": None,
            # 内容规划取「目标品牌本该出现却没进回答」的题去补官网内容。判据是
            # 该题的目标品牌是否为被期待对象：题面不点名任何品牌（发现题），或
            # 题面点名目标品牌，都算；题面只点名竞品、或问品类选择标准的不算。
            # 显式给出三个布尔，不让渲染层去比中文标签或百分比字符串。
            "discovery": question.get("diagnostic_intent") == "discovery",
            "target_in_question": bool(
                core_util.find_alias_spans(question["question_text"], target_aliases,
                                            target_obj.get("case_sensitive_aliases"))),
            "mentioned": None,
            # 该题下每个纳入品牌的口径，供审计报告的分题全品牌表使用。
            # 之前只带目标品牌一行，审计侧只能自己再算一遍，形成第二份指标实现。
            "brands": [],
        }
        if valid:
            # 逐题读数的公式在 geo-metrics（core metrics.question_object_stats），这里只取值、排版
            brands = question_object_stats(valid, objects)
            target = next(b for b in brands if b["object_id"] == "target")
            mentions = [a for a in valid if target_of(a)["mentioned"]]
            row["mention_rate"] = fmt_pct(target["mention_rate"])
            row["share"] = fmt_pct(target["share_of_voice"]) if target["share_of_voice"] is not None else "—"
            row["citation_share"] = fmt_pct(target["citation_share"]) if target["citation_share"] is not None else "—"
            row["citation_rate"] = fmt_pct(target["citation_rate"])
            row["mentioned"] = bool(mentions)
            if mentions:
                average = sum(target_of(a)["report_rank"] for a in mentions) / len(mentions)
                row["rank"] = fmt_num(average)
                row["position"] = fmt_num(average)
            else:
                # 排名只有分母为 0 才显示「—」，未提及按末位计。
                row["rank"] = str(object_count)
            # 分题粒度的每个纳入品牌读数，不等于切片级的 competition/matrix：
            # 靠它才能看出「某品牌只在某道题有存在感、在其余题被谁挤掉」。
            row["brands"] = brands
            # 本题的提及率排名：按提及回答数在全部纳入对象里排并列名次（1,2,2,4）；本品没被提到记「—」
            counts = {b["object_id"]: b["mention_count"] for b in brands}
            if counts["target"]:
                row["mention_rank"] = str(1 + sum(1 for o in objects if counts[o["object_id"]] > counts["target"]))
        records.append(row)
    return records


# --------------------------------------------------------------------- 主流程

def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="构建海外 GEO 售前诊断报告数据层")
    parser.add_argument("--collect", type=Path, required=True,
                        help="采集目录，形如 <collect>/scraper.<platform>/<REGION>/<NNNN>.json")
    parser.add_argument("--questions", type=Path, required=True,
                        help="题库 CSV，至少含 query/question_zh/topic/diagnosis_intent/tags/question_types")
    parser.add_argument("--case", type=Path, required=True,
                        help="Case 记录 JSON，含品牌、官网域名、配置竞品及域名（可按「竞品 N 主题」限定产品线）、品类")
    parser.add_argument("--lexicon", type=Path, default=None,
                        help="开放品牌词表；缺省时只用 Case 里的配置品牌跑通")
    parser.add_argument("--domain-cache", type=Path, default=DEFAULT_DOMAIN_CACHE,
                        help="引用来源域名类别缓存；缓存里没有的域名是未判读，超过 5%% 会被门禁拦下")
    parser.add_argument("--allow-unjudged-domains", default="", metavar="理由",
                        help="引用来源未判读超过 5%% 时默认停下（退出码 3）并列出待判清单；"
                             "确实不判时写明理由放行，理由记进报告 meta.source_classification")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--regions", default="",
                        help="逗号分隔的市场代码；留空则从采集目录发现（推荐）")
    parser.add_argument("--brand-suffixes", default="",
                        help="逗号分隔的品类/产品线后缀，渲染时从品牌展示名剥掉（如 LED,Display）；"
                             "留空则渲染层用内置净水器词表兜底")
    parser.add_argument("--sku-map", type=Path,
                        help="本品 SKU 归并表 JSON：[{\"name\": \"G980H 四路\", \"pattern\": \"G980H.*4[- ]?(camera|channel)\"}]，"
                             "按顺序第一条命中卡标题的胜出；不传就不出 SKU 级")
    parser.add_argument("--shopping-cards", choices=["开", "关", ""], default="",
                        help="商品卡开关;留空时读 Case「商品卡」(run_pipeline 从题库 config.shopping_cards 带入),都没有默认关;开了还要本次采集至少有一张带目录的商品卡")
    parser.add_argument("--topic-labels", default="",
                        help="题库主题 → 报告展示名的映射，逗号分隔的 原主题=展示名，"
                             "如 'แพลตฟอร์ม...=华语视频平台'。多语言市场题库主题是当地语言时必填；"
                             "也可写在 Case 的「主题映射」字段里，CLI 优先")
    parser.add_argument("--source-limit", type=int, default=DEFAULT_SOURCE_LIMIT,
                        help=f"引用域名/页面/官网页面榜单各取前 N 条，默认 {DEFAULT_SOURCE_LIMIT}（售前）；"
                             "0 表示全量（售后统计用）")
    return parser.parse_args(argv)


def build_meta(case, rows, config, topics, regions, lexicon_status, collect_dir,
               sample_issues, order_issues, lexicon_brands, lexicon_uncertain,
               brand_suffixes=None) -> dict:
    intents, seen = [], set()
    for row in rows:
        backend = CSV_INTENT_MAP.get(str(row.get("diagnosis_intent") or "").strip())
        if backend and backend not in seen:
            seen.add(backend)
            intents.append(backend)
    intents.sort(key=INTENT_ORDER.index)
    intents = [INTENT_LABEL[key] for key in intents]

    tags = []
    for row in rows:
        for label in readable_tags(str(row.get("tags") or "").split(",")):
            if label not in tags:
                tags.append(label)

    questions = []
    for index, row in enumerate(rows, 1):
        raw_intent = str(row.get("diagnosis_intent") or "").strip()
        backend = CSV_INTENT_MAP.get(raw_intent.casefold()) or CSV_INTENT_MAP.get(raw_intent)
        questions.append({
            # 与 build_question_bank 用同一套题号：题库给了 id 就用它，删题不重排
            "qid": int(str(row.get("id") or "").strip() or index),
            "en": str(row["query"]).strip(),
            "zh": str(row.get("question_zh") or "").strip(),
            "topic": str(row.get("topic") or "").strip(),
            "intent": INTENT_LABEL.get(backend, ""),
            "diagnostic_intent": backend,
            "tag": "、".join(readable_tags(str(row.get("tags") or "").split(","))) or "—",
            "regions": parse_regions(row.get("region")),
        })

    return {
        "language_groups": case.get("language_groups") or {},
        "report_kind": case.get("report_kind") or "售前诊断",
        "report_title": case.get("report_title") or "",
        "brand": case["brand"],
        "brand_display": f"{case['brand']} ★",
        # 展示名要剥掉的品类/产品线后缀词表（渲染层 displayBrand 用）。
        # 缺省为空则渲染层用内置净水器词表兜底；换品类时由 --brand-suffixes 提供。
        "brand_suffixes": brand_suffixes,
        "official_domain": normalize_host(case["official_domain"]),
        "category": case["category"],
        "generated_at": now_iso(),
        "regions": regions,
        "region_labels": case.get("region_labels") or {},
        "platforms": list(PLATFORM_LABELS),
        # 展示名 → 采集目录名。平台是从目录发现的，校验侧据此还原，不各写一份清单。
        "platform_dirs": dict(LABEL_TO_DIR),
        "topics": topics,
        "intents": intents,
        "tags": tags,
        "questions": questions,
        "run_id": RUN_ID,
        "source_collection": str(collect_dir),
        "sentiment_claims_status": "pending",
        "sentiment_note": "情感判读（sentiment.claims / sentiment.matrix）尚未接入，待 attach_sentiment.py 接入后重算。",
        "lexicon_status": lexicon_status,
        "lexicon_brands": lexicon_brands,
        "lexicon_uncertain": lexicon_uncertain,
        "objects": [{"object_id": o["object_id"], "role": o["role"],
                     "name": o["canonical_name"], "domains": o["official_domains"],
                     "aliases": o["aliases"], "topics": o.get("topics") or [],
                     # 供 verify_report_data 独立复算同一口径：非同类开放品牌官网不算竞品网站
                     "same_category": o.get("same_category", True),
                     **({"case_sensitive_aliases": o["case_sensitive_aliases"]}
                        if o.get("case_sensitive_aliases") else {})}
                    for o in config["objects"]],
        "sample_issues": sample_issues,
        "question_order_check": {
            "mismatches": order_issues,
            "note": "chatgpt / overview 的 prompt 字段缺失或为空，按题号对齐；"
                    "gemini / perplexity 已逐条比对 query，无错位。",
        },
        "methodology": {
            "visibility_scope": "正式可见度只用 Discovery 意图（diagnostic_intent=discovery）",
            "share_of_voice_denominator": "有效 Discovery 回答中各纳入对象提及次数之和",
            "citation_scope": "diagnostic_intent=discovery 的全量引用记录",
            "region_dimension": "按 (region, platform, topic) 切片分别计算；全平台/全主题切片为池化口径",
            "configured_competitors": "以客户确认版 Case 为准："
                                      + " / ".join(o["canonical_name"] for o in config["objects"]
                                                   if o["role"] == "competitor"),
            "object_set": "目标品牌 + 配置竞品（数量不限，可按主题限定）+ 词表 competitor_open；词表命中配置对象的条目只并入别名与域名",
            "source_type_note": "开放品牌官网域名由后端规则归入「竞品网站」，与配置竞品官网同桶；"
                                "后端已知域名表覆盖有限，评测站/媒体站多落入「其他」",
            "url_tracking_params": "入口侧补剥 srsltid 等跟踪参数（后端 normalize_url 同类行为），"
                                   "避免同页被计成多条引用；只影响去重与展示，不改变提及率/声量/平均位置",
            "registrable_domain_note": "后端多级后缀表缺 .com.my 等 SEA 后缀，会误并成 'com.my' 桶；"
                                       "已补全该表，仅影响展示层域名聚合，官方域名匹配与全部指标不变",
        },
    }




# 回答正文里混着平台的原始 HTML。转义前必须按类型处理，否则会被当文本显示——
# 实测 `<img src="data:image/jpeg;base64,...">` 一出现就是几百字，把表格单元撑爆。
PRODUCT_VIEWER_NOISE = de_cite.PRODUCT_VIEWER_NOISE
_HTML_IMG = re.compile(r"<img\b[^>]*>", re.I)
_HTML_IMAGE_ALT = re.compile(r"<image\b[^>]*>", re.I)
# 平台给的交互建议块（追问、相关推荐），不是回答内容，整块去掉
_HTML_PLATFORM_BLOCK = re.compile(
    r"<\s*/?\s*(?:Elicitations?Group|Elicitations?|FollowUp)\b[^>]*>", re.I)
# 商品卡：标题在产品语义上是有用信息，保留为文本
_HTML_ENTITY_CARD = re.compile(r"<EntityCard\b[^>]*\btitle=\"([^\"]*)\"[^>]*/?>", re.I)
_HTML_ENTITY_CARD_BARE = re.compile(r"<\s*/?\s*EntityCard\b[^>]*>", re.I)
# 布局与排版标签：只去标签、留文字
_HTML_UNWRAP = re.compile(
    r"<\s*/?\s*(?:div|span|a|p|ul|ol|li|strong|em|b|i|table|thead|tbody|tr|td|th"
    r"|ProductComparisonTable)\b[^>]*>", re.I)
_HTML_BR = re.compile(r"<\s*br\s*/?\s*>", re.I)
# 兜底删残留标签。必须排除 `<https://…>` 这种尖括号包裹的链接（markdown 里写
# `[Shop VIOFO](<url>)` 是常见写法），否则整条 URL 被当标签删掉，链接变成空括号——
# 正文卡片里的 Shop 链接一直因此丢失（2026-11-09 查商品卡位置时发现）。
_HTML_LEFT = re.compile(r"<\s*/?\s*[a-zA-Z][a-zA-Z0-9]*\b[^>]*>")
_HTML_LEFT_SAFE = re.compile(r"<\s*(?!https?://)[a-zA-Z][a-zA-Z0-9]*(?:\s[^>]*)?>")
# ChatGPT 正文里的商品占位符（product["turn0product7","名称",{"render_as":"hero"}] /
# entity["turn0product5","名称"]），不是回答内容；与 EntityCard 同法保留品名文本
_CHATGPT_PRODUCT_TOKEN = re.compile(
    r"\b(?:product|entity)\[\"turn\d+\w*\",\"([^\"]*)\"(?:,\{[^}]*\})?\]")

# 正文里的商品卡图：ChatGPT 每张卡以 `<img src="…" title="商品名">` 开头，后面跟徽标、编号标题、
# 价格、评分、卖点和 Shop 链接，卡与卡之间用 `---` 分隔。这些图原来和普通图片一起被删，卡片位置
# 也就丢了（2026-11-09 Suda：商品卡要出现在它原本该在的位置）。现在只把 http 图且带非空 title 的
# 转成占位符留在原位，渲染时还原成卡片；`data:` 内嵌图（AIO 那 8 张）和其他图片照旧删除。
_CARD_IMG = re.compile(r"<img\b[^>]*>", re.I)
_CARD_IMG_TOKEN = re.compile(r"^__GEO_CARD_IMG_([A-Za-z0-9%._~-]+)__$")
_CARD_RULE = re.compile(r"^(?:-{2,}|\*{3}|_{3})$")

_PRODUCT_TABLE_HEADER = re.compile(
    r"^\|\s*id\s*\|.*\b(?:goods|商品)\b.*\b(?:price|价格)\b.*\b(?:rating|评分)\b.*\|\s*$",
    re.I,
)
_PRODUCT_TABLE_IMG = re.compile(
    r"<img\b[^>]*\bsrc=[\"']([^\"']+)[\"'][^>]*>", re.I,
)
_PRODUCT_IMAGE_TOKEN = re.compile(r"^__GEO_PRODUCT_IMAGE_([A-Za-z0-9%._~-]+)__$")


def _protect_card_images(value: str) -> str:
    """正文商品卡图转占位符，保留位置；其余图片交给后面的删除步骤。

    条件从严：src 是 http(s)、必须有非空 title。AIO 的 8 张图全是 data: 内嵌，会被跳过。
    """
    from urllib.parse import quote

    def swap(match: "re.Match[str]") -> str:
        tag = match.group(0)
        src = re.search(r'\bsrc=["\']([^"\']+)["\']', tag, re.I)
        title = re.search(r'\btitle=["\']([^"\']*)["\']', tag, re.I)
        alt = re.search(r'\balt=["\']([^"\']*)["\']', tag, re.I)
        if not src or not str(src.group(1)).lower().startswith(("http://", "https://")):
            return tag
        if not title or not title.group(1).strip():
            return tag
        payload = "~".join(quote(part, safe="") for part in
                           (src.group(1), alt.group(1) if alt else "", title.group(1)))
        return f"__GEO_CARD_IMG_{payload}__"

    return _CARD_IMG.sub(swap, value)


# ChatGPT 的另一种卡片写法：整行 markdown 图 `![商品图标题](<https://images.openai.com/…>)`，
# 下面跟 `` `Best overall` ``、`## 1. 名称`、描述。原来没处理，渲染成「!链接」，卡片也没出
# （2026-11-11 Oraimo 9 条回答 35 张图）。alt 里会有转义方括号（`\[Direct from Japan\]`）。
_MD_CARD_IMG_LINE = re.compile(
    r"^\s*!\[((?:\\.|[^\]\\\n])*)\]\(<?(https?://[^\s<>)]+)>?\)\s*$", re.M)
_MD_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|<>~])")


def _protect_markdown_card_images(value: str) -> str:
    """整行 markdown 图 → 与 `<img title>` 相同的卡片占位符；是不是卡仍由 _render_inline_card 判。"""
    from urllib.parse import quote

    def swap(match: "re.Match[str]") -> str:
        title = _MD_ESCAPE.sub(r"\1", match.group(1)).strip()
        if not title:
            return ""
        payload = "~".join(quote(part, safe="") for part in (match.group(2), "", title))
        return f"__GEO_CARD_IMG_{payload}__"

    return _MD_CARD_IMG_LINE.sub(swap, value)


def _protect_product_table_images(value: str) -> str:
    """保护商品表 picture 列的远程图片，普通回答图片仍由清洗器移除。"""
    from urllib.parse import quote

    lines = value.split("\n")
    in_product_table = False
    for index, line in enumerate(lines):
        if _PRODUCT_TABLE_HEADER.match(line.strip()):
            in_product_table = True
            continue
        if not in_product_table:
            continue
        if not line.strip().startswith("|"):
            in_product_table = False
            continue
        lines[index] = _PRODUCT_TABLE_IMG.sub(
            lambda match: f"__GEO_PRODUCT_IMAGE_{quote(match.group(1), safe='')}__",
            line,
        )
    return "\n".join(lines)


def _align_product_row(row: list[str]) -> list[str]:
    """恢复商品名里含裸 `|` 的商品表行，避免后续字段整体错位。"""
    if len(row) < 6:
        return row + [""] * (6 - len(row))
    if len(row) == 6:
        return row
    # 商品表最后四列稳定为 price / rating / merchants / picture。
    return [row[0], " | ".join(row[1:-4]), *row[-4:]]


def normalize_answer_html(text: str) -> str:
    """把回答里的原始 HTML 归一成 markdown 能处理的纯文本。

    处理顺序有讲究：先去掉整块（图片、平台建议块），再把商品卡换成标题，
    最后才展开布局标签——顺序反了会留下孤立属性。
    """
    value = str(text or "")
    # Scrapeless 锚点残留文案：它紧贴在商品名后（`AquaTru CarafeGo to product
    # viewer dialog for this item.`），必须换成空格而不是直接删，否则两个名字
    # 会粘成一个词；同一常量在 mine_brand_lexicon.py 用于挖词表时的清洗。
    value = value.replace(PRODUCT_VIEWER_NOISE, " ")
    # 先保护商品表中的图片，普通回答中的图片仍按原规则删除。
    value = _protect_product_table_images(value)
    value = _protect_card_images(value)
    value = _protect_markdown_card_images(value)
    value = _HTML_IMG.sub("", value)
    value = _HTML_IMAGE_ALT.sub("", value)
    value = _HTML_PLATFORM_BLOCK.sub("", value)
    value = _HTML_ENTITY_CARD.sub(r"\1", value)
    value = _HTML_ENTITY_CARD_BARE.sub("", value)
    value = _CHATGPT_PRODUCT_TOKEN.sub(r"\1", value)
    # 表格单元格里的 <br> 不能换成换行——会把一行表格拆成多行导致解析失败。
    # 换成「 / 」分隔符，保留多链接可读性。
    lines = value.split("\n")
    lines = [
        _HTML_BR.sub(" / ", line) if line.strip().startswith("|") else line
        for line in lines
    ]
    value = "\n".join(lines)
    value = _HTML_BR.sub("\n", value)
    value = _HTML_UNWRAP.sub("", value)
    value = _HTML_LEFT_SAFE.sub("", value)  # 兜底：残留标签，但保留 <http…> 链接
    return value


_HTML_TAG_SPLIT = re.compile(r"(<[^>]+>)")


def _highlight_text_only(html_chunk: str, names: list[str]) -> str:
    """只给**文本**加品牌高亮，绝不碰标签属性。

    高亮原先作用在整串上，结果把 `<span>` 插进了 href 里：
    `<a href="https://<span class="brand-hl">Coway</span>-new.com/...">`——
    href 被截断，浏览器把后半段当正文显示。凡 URL 里含品牌名都会中招。
    """
    if not names:
        return html_chunk
    # 渲染时 markdown 转义还没还原（Gemini 写「99\.co」），点号前允许一个反斜杠，否则带点品牌不高亮
    heads = [re.escape(name.split()[0]).replace(r"\.", r"\\?\.") for name in names if name]
    if not heads:
        return html_chunk
    pattern = re.compile(r"(?<![\w>])(" + "|".join(heads) + r")(?![\w<])", re.IGNORECASE)
    parts = _HTML_TAG_SPLIT.split(html_chunk)
    return "".join(
        part if part.startswith("<") else pattern.sub(r'<span class="brand-hl">\1</span>', part)
        for part in parts
    )


def markdown_to_html(text: str, highlight: list[str] | None = None) -> str:
    """把 AI 回答的 markdown 转成可直接注入的 HTML。

    只支持回答里实际出现的语法：标题、表格、有序/无序列表、加粗、行内代码、
    链接与裸 URL。先转义再逐段转换，避免回答内容里的标签被执行。
    """
    import html as _html
    import re as _re

    # 回答原文里带 &#39; 这类字符引用（ChatGPT 的 ([Tom&#39;s Hardware][3])），先还原再整体转义，
    # 否则 & 被转成 &amp;，页面上显示 Tom&#39;s Hardware。还原后的文本照样整体转义，不会注入标签。
    lines = _html.escape(_html.unescape(normalize_answer_html(text))).replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    list_stack: list[str] = []

    # 先收集脚注定义（[N]: url "标题"），供正文引用 pill 链接；定义行本身仍从正文移除
    footnotes: dict[str, str] = {}
    for _line in lines:
        m = _re.match(r"^\[(\d+)\]:\s*(\S+)", _line.strip())
        if m:
            footnotes[m.group(1)] = m.group(2)

    def close_lists() -> None:
        while list_stack:
            out.append(f"</{list_stack.pop()}>")

    def _pill_html(name: str, num: str) -> str:
        name = name.strip()
        url = footnotes.get(num, "")
        label = f'<span class="cite-pill-num">{num}</span>'
        if url:
            return (f'<a class="cite-pill" href="{url}" target="_blank" '
                    f'rel="noopener noreferrer" title="{name}">{name}{label}</a>')
        return f'<span class="cite-pill" title="{name}">{name}{label}</span>'

    def _pill(match: "_re.Match[str]") -> str:
        return _pill_html(match.group(1), match.group(2))

    def inline(chunk: str) -> str:
        chunk = _re.sub(r"`([^`]+)`", r"<code>\1</code>", chunk)
        chunk = _re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", chunk)
        chunk = _re.sub(r"(?<![\*\w])\*([^*\n]+)\*(?![\*\w])", r"<em>\1</em>", chunk)
        # 引用 pill：每个 ([名][N]) 标记各渲染一个 pill，不去重不折叠，便于核对引用次数。
        chunk = _re.sub(r"\(\[([^\]\[]+)\]\[(\d+)\]\)", _pill, chunk)
        chunk = _re.sub(r"\[([^\]\[]+)\]\[(\d+)\]", _pill, chunk)
        # [文字](<url>) 写法：转义后尖括号是 &lt;/&gt;，不先处理会把 &lt; 带进 href，再被下面的裸网址
        # 规则二次包成链接，渲染成嵌套的坏 <a>（2026-11-11 KE/0050-r2「Buy in Kenya」）
        chunk = _re.sub(r"\[([^\]]+)\]\(&lt;(https?://.+?)&gt;\)",
                        r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>', chunk)
        # URL 里允许一层括号（如 .../product(tk-cs200-hma)?utm=...），否则链接在首个 ) 提前闭合，
        # 尾巴 `?utm_source=...)` 会漏成可见文本。
        chunk = _re.sub(r"\[([^\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)",
                        r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>', chunk)
        # 采集把链接截断时（`[IBKR website](<https://www.example-broker.example` 没有收尾的 `&gt;)`），
        # 残留的 `](&lt;` 会被下面的裸网址规则包成 `<a>`，渲染出 `](&lt;<a…` 的坏文本。
        # 这里先去掉这个悬空前缀，让后面的裸网址规则把 URL 正常渲染成链接（2026-11-17 某项目 0011-r2）。
        chunk = _re.sub(r"\]\(\s*&lt;\s*(?=https?://)", "", chunk)
        chunk = _re.sub(r"(?<![\"'=])(https?://[^\s<]+)", r'<a href="\1" target="_blank" rel="noopener noreferrer">\1</a>', chunk)
        # 成对加粗已转换，剩下的连续星号都是跨单元格断裂的碎片（**LG…/…Wa**），删掉
        chunk = _re.sub(r"\*{2,}", "", chunk)
        return _highlight_text_only(chunk, highlight or [])

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if _re.match(r"^\|.*\|\s*$", stripped) and i + 1 < len(lines) and _re.match(r"^\|[\s:|-]+\|\s*$", lines[i + 1].strip()):
            close_lists()
            header = [cell.strip() for cell in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and _re.match(r"^\|.*\|\s*$", lines[i].strip()):
                rows.append([cell.strip() for cell in lines[i].strip().strip("|").split("|")])
                i += 1

            # ChatGPT 商品卡表格（header 含 id/goods/price/rating，或其中文表头）不走表格渲染，
            # 转成卡片组件，图片 + 名称 + 价格 + 评分，跟原平台视觉一致。
            header_lower = [h.lower() for h in header]
            product_column_aliases = {
                "goods": {"goods", "商品", "商品名称", "名称"},
                "price": {"price", "价格"},
                "rating": {"rating", "评分"},
            }
            is_product_card_table = all(
                any(alias in header_lower for alias in aliases)
                for aliases in product_column_aliases.values()
            )
            if is_product_card_table:
                cards = []
                for raw_row in rows:
                    row = _align_product_row(raw_row)
                    if len(row) < 6:
                        continue
                    # 列映射：id | goods/商品 | price/价格 | rating/评分 |
                    # merchants/商家 | picture/图片。
                    col = {h.lower(): (row[idx] if idx < len(row) else "")
                           for idx, h in enumerate(header)}

                    def product_value(*names: str) -> str:
                        for name in names:
                            value = col.get(name, "")
                            if value:
                                return value
                        return ""

                    goods = product_value("goods", "商品", "商品名称", "名称").strip()
                    price = product_value("price", "价格").strip()
                    rating = product_value("rating", "评分").strip()
                    merchants = product_value("merchants", "merchant", "商家").strip()
                    picture = product_value("picture", "图片").strip()
                    # 跳过占位行
                    if not goods or goods in ("****", ""):
                        continue
                    # goods 里的 markdown 加粗剥掉
                    goods_text = _re.sub(r"\*\*(.+?)\*\*", r"\1", goods)
                    # merchants 里的链接剥掉标签只留文本
                    merchants_text = _re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", merchants)
                    # picture 列已在 normalize_answer_html 中保护为 token，恢复为商品卡缩略图。
                    img_src = ""
                    image_token = _PRODUCT_IMAGE_TOKEN.fullmatch(picture)
                    if image_token:
                        from urllib.parse import unquote
                        img_src = unquote(image_token.group(1))
                    else:
                        img_match = _re.search(r'src="([^"]+)"', picture)
                        if img_match:
                            img_src = img_match.group(1)
                    # 商品卡 HTML
                    card = ['<div class="product-card">']
                    if img_src:
                        card.append(f'<div class="product-card-img"><img src="{img_src}" alt="" loading="lazy" onerror="this.parentElement.style.display=\'none\'"></div>')
                    card.append('<div class="product-card-body">')
                    card.append(f'<div class="product-card-title">{goods_text}</div>')
                    meta_parts = []
                    if price:
                        meta_parts.append(f'<span class="product-card-price">{price}</span>')
                    if rating and rating != "⭐ 0.0":
                        meta_parts.append(f'<span class="product-card-rating">{rating}</span>')
                    if meta_parts:
                        card.append('<div class="product-card-meta">' + " · ".join(meta_parts) + "</div>")
                    if merchants_text:
                        card.append(f'<div class="product-card-merchant">{merchants_text}</div>')
                    card.append("</div></div>")
                    cards.append("".join(card))
                if cards:
                    out.append('<div class="product-cards">' + "".join(cards) + "</div>")
                continue

            # 行对齐表头列数。列数**多于**表头说明源行含未转义的 `|`（URL、
            # AIO 的 run-on 长单元格都常见）。整行丢弃会静默吞内容——实测一条
            # AIO 回答 80% 的正文都在一个 6 格的超宽行里。改为把溢出格合并进
            # 最后一列：前 width-1 列对齐保持正确，内容一个字不丢；少列的行补空。
            width = len(header)
            aligned = []
            for row in rows:
                if len(row) > width:
                    row = row[: width - 1] + [" | ".join(row[width - 1:])]
                aligned.append((row + [""] * width)[:width])
            rows = aligned
            # 商品卡空位在源数据里是「****」「⭐ 0.0」占位行，整行没有实义内容，
            # 显示出来像乱码。所有格子都只含星号/评分符号/短数字的行直接丢弃。
            def _placeholder_row(row: list[str]) -> bool:
                if any(len(cell) >= 12 for cell in row):
                    return False
                if not any("*" in cell or "⭐" in cell for cell in row):
                    return False
                return all(_re.fullmatch(r"[\*⭐☆\s\d.%-]*", cell) for cell in row)
            rows = [row for row in rows if not _placeholder_row(row)]
            # 整列为空的丢掉：回答里的商品表常有 picture 之类全空列，
            # 剥掉图片后它只剩个空表头，看起来像数据缺失。
            if rows:
                keep = [idx for idx in range(len(header))
                        if any(idx < len(row) and row[idx] for row in rows)]
                if keep and len(keep) < len(header):
                    header = [header[idx] for idx in keep]
                    rows = [[row[idx] if idx < len(row) else "" for idx in keep] for row in rows]
            # 商品表的 id 列是内部追踪 ID（19 位数字），不是给客户看的。检测到
            # header 含 "id" 且该列所有值都是纯数字时，隐藏该列。
            if rows and header and header[0].strip().lower() in ("id", "product_id"):
                id_col = [row[0] for row in rows if len(row) > 0]
                if id_col and all(_re.fullmatch(r"\d{10,}", cell.strip()) for cell in id_col if cell.strip()):
                    header = header[1:]
                    rows = [row[1:] for row in rows]
            # 有些表只剩评分占位符（`****`、`0.0`）之类的空壳。
            # 没有任何一格 ≥12 字且总内容极少才整表丢弃；内容多而无长单元格
            # 的表降级为段落输出——降级难看但无损，静默丢弃才是事故。
            substantive = [row for row in rows if any(len(cell) >= 12 for cell in row)]
            if not substantive:
                total_chars = sum(len(cell) for row in rows for cell in row)
                if total_chars >= 120:
                    for row in rows:
                        line_text = " | ".join(cell for cell in row if cell)
                        if line_text:
                            out.append(f"<p>{inline(line_text)}</p>")
                continue
            table = ["<table class=\"answer-table\"><thead><tr>"]
            table += [f"<th>{inline(cell)}</th>" for cell in header]
            table.append("</tr></thead><tbody>")
            for row in rows:
                table.append("<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in row) + "</tr>")
            table.append("</tbody></table>")
            # 套一层横向滚动容器：回答里的商品表列多，不套会被压成一列一个词。
            out.append('<div class="answer-table-wrap">' + "".join(table) + "</div>")
            continue

        # 正文商品卡：占位行开始，向下收集这一张卡的徽标 / 标题 / 价格 / 评分 / 卖点 / Shop 链接，
        # 到分隔线、下一个占位行或空两行后的大标题为止（2026-11-09 卡片放回正文原位）。
        if _CARD_IMG_TOKEN.fullmatch(stripped):
            close_lists()
            card, nxt = _render_inline_card(lines, i, inline)
            if card:
                out.append(card)
            # 认成商品卡时跳过整段卡片内容；认不出时只丢掉这张图，后面的文字按普通正文渲染
            i = nxt
            continue

        heading = _re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            close_lists()
            level = min(6, len(heading.group(1)) + 2)
            out.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            i += 1
            continue

        bullet = _re.match(r"^[-*+]\s+(.*)$", stripped)
        ordered = _re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if bullet or ordered:
            tag = "ul" if bullet else "ol"
            if not list_stack or list_stack[-1] != tag:
                close_lists()
                out.append(f"<{tag}>")
                list_stack.append(tag)
            item = (bullet or ordered).group(1)
            # ChatGPT 追问表单的勾选项（- [x] Samsung / - [ ] iPhone）显示成勾选框，不留方括号
            item = re.sub(r"^\[[xX]\]\s*", "☑ ", re.sub(r"^\[ \]\s*", "☐ ", item))
            out.append(f"<li>{inline(item)}</li>")
            i += 1
            continue

        if not stripped:
            close_lists()
            i += 1
            continue

        # 分隔线 ---（卡片之间、段落之间），渲染成 <hr>，不再当文字显示（2026-11-11 Suda）
        if _CARD_RULE.match(stripped):
            close_lists()
            out.append('<hr class="answer-rule">')
            i += 1
            continue

        # 参考定义行（[1]: https://… "标题"）单独成行、右侧引用来源面板已列全，正文里去掉。
        if _re.match(r"^\[\d+\]:\s*\S+", stripped):
            i += 1
            continue

        close_lists()
        out.append(f"<p>{inline(stripped)}</p>")
        i += 1

    close_lists()
    return "".join(out)


# ---------- 回答正文清洗（2026-11-20 从基线报告脚本并进来，售前与基线共用） ----------
# 采集到的回答里有：空目标图片 ![alt]()、空链接 [文字]()、ChatGPT 组件残留（:::writing、{#each}、<Entity value=…>）、
# LaTeX 公式、HTML 实体被二次转义（&amp;amp;）、markdown 转义残留。在 markdown_to_html 的输出上清，
# 原文与译文（attach_translations 也调 markdown_to_html）都走这一处。
_CLEAN_MD_ESCAPE = re.compile(r"\\([$:.\-~()#*_!+|\[\]：（） ])")
_CLEAN_DOUBLE_ESC = re.compile(r"&amp;(amp|lt|gt|quot|#\d+|#x[0-9a-fA-F]+);")
_CLEAN_LATEX_HINT = re.compile(r"\\(text|frac|times|approx|cdot|le|ge|left|right)\b")
_CLEAN_INLINE_MATH = re.compile(r"\$([^$<\n]{1,80}?)\$")


def latex_to_text(text: str) -> str:
    """把 LaTeX 公式写成可读文本：\\text{A} → A，\\frac{a}{b} → a ÷ b，\\times → × 等。"""
    text = text.replace("&#92;", "\\")
    for _ in range(6):
        new = re.sub(r"\\text\{([^{}]*)\}", r"\1", text)
        new = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}",
                     lambda m: " ÷ ".join(f"({x})" if re.search(r"\s[+\-]\s", x) else x for x in m.groups()), new)
        if new == text:
            break
        text = new
    for key, value in {r"^\circ": "°", r"\circ": "°", r"\times": "×", r"\approx": "≈", r"\cdot": "·", r"\le": "≤", r"\ge": "≥", r"\%": "%",
                       r"\left": "", r"\right": "", r"\,": " ", r"\;": " ", r"\$": "$"}.items():
        text = text.replace(key, value)
    text = re.sub(r"\$\$|\\\[|\\\]", "", text).replace("{", "").replace("}", "")
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _clean_math(body: str) -> str:
    def inline(m):
        inner = m.group(1)
        # 价格（$549.99 - $579.99）不是公式：只认带反斜杠命令的，或首尾不留空格、带等号的算式（$30 + 60 = 90$）
        if "\\" in inner or (inner == inner.strip() and "=" in inner and re.fullmatch(r"[\d\s+\-×*/=().%]+", inner)):
            return latex_to_text(inner)
        return m.group(0)
    # 先处理行内 $…$，再整段处理残留命令，免得命令换掉后剩下孤立的 $
    body = _CLEAN_INLINE_MATH.sub(inline, body)
    if _CLEAN_LATEX_HINT.search(body) or "$$" in body:
        body = re.sub(r"\$\$(.+?)\$\$", lambda m: latex_to_text(m.group(1)), body)
        body = latex_to_text(body) if _CLEAN_LATEX_HINT.search(body) else body
    return _CLEAN_INLINE_MATH.sub(inline, body)


def clean_answer_html(h: str) -> str:
    for _ in range(3):
        new = _CLEAN_DOUBLE_ESC.sub(r"&\1;", h)
        if new == h:
            break
        h = new
    h = re.sub(r"&lt;Entity\s+value=(?:&quot;|\")([^&\"]*)(?:&quot;|\")[^<]*?(?:/?&gt;|(?=<))", r"\1", h)
    h = re.sub(r"&lt;/?(?:ListOption|Entity)[^<]*", "", h)
    # 残留的 markdown 图片（多为空目标；带网址的被自动链接成 <a>，一并删到右括号或段落结束）
    h = re.sub(r"!\[(?:[^\[\]\n<]|\[[^\]\n<]*\])*\]\(.*?(?:\)|(?=</p>|</li>|</td>))", "", h)
    # [文字](<网址>)：尖括号网址被自动链接拆开了，只留文字
    h = re.sub(r"\[([^\[\]\n<]+)\]\(&lt;.*?(?:&gt;\)|(?=</p>|</li>|</td>))", r"\1", h)
    h = re.sub(r"\\(?=</?em>)", "", h)
    h = re.sub(r"<p>\s*!\[[^<\]]*</p>", "", h)                     # 换行截断的图片说明
    h = re.sub(r"\[([^\[\]<]+)\]\(\)", r"\1", h)                    # 空链接只留文字
    h = re.sub(r"\[([^\]\n<]*?)\]\(\)", r"\1", h)
    h = h.replace("]()", "")
    h = re.sub(r"<p>\s*-{3,}\s*</p>", '<hr class="answer-rule">', h)
    h = re.sub(r"<p>\s*:::[^<]*</p>", "", h)                         # :::writing{…} / :::
    h = re.sub(r"<(p|li)>\s*\{[#/@:][^<]*</\1>", "", h)             # {#each …} / {@body …} 组件模板
    h = re.sub(r"\{@body[^<]*", "", h)
    h = re.sub(r"<p>\s*\\?[\[\]]\s*</p>", "", h)                    # 公式块的 [ ] 行
    h = re.sub(r"<(p|li|td|th|h\d)>(.*?)</\1>", lambda m: f"<{m.group(1)}>{_clean_math(m.group(2))}</{m.group(1)}>",
               h, flags=re.S)
    h = re.sub(r"<p>\s*</p>", "", h)
    for _ in range(3):
        new = _CLEAN_MD_ESCAPE.sub(r"\1", h)
        if new == h:
            break
        h = new
    return h


_markdown_to_html_raw = markdown_to_html


def markdown_to_html(text: str, highlight: list[str] | None = None) -> str:  # noqa: F811
    """markdown 转 HTML，再清掉采集残留（见 clean_answer_html）。"""
    return clean_answer_html(_markdown_to_html_raw(text, highlight))


_CARD_PRICE_RE = re.compile(
    r"(?:US\$|S\$|A\$|C\$|KSh|Ksh|KES|NGN|₦|RM|\$|€|£|₹|¥)\s?\d|\d[\d,.]*\s?(?:KSh|KES|NGN|USD|EUR|GBP)\b",
    re.IGNORECASE)


def _card_price(text: str) -> str:
    """一行是不是价格（KSh 899、$349.99、₦53,500、KSh 2,000–3,500）。

    限 40 字以内，避免把「Typical Kenya price: KSh 2,000–3,500」这类卖点句、或带价格的推荐语认成价格行。
    """
    t = re.sub(r"\*\*", "", str(text or "")).strip()
    if not t or len(t) > 40:
        return ""
    return t if _CARD_PRICE_RE.search(t) else ""


def _render_inline_card(lines: list[str], start: int, inline) -> tuple[str, int]:
    """把从占位行开始的一段商品卡渲染成卡片 HTML，返回 (html, 下一行下标)。

    卡内结构（ChatGPT）：占位图、可选徽标 `Best overall`、**1. 标题**、## $349.99、
    `VIOFO · 4.9/5 (23 reviews)`、卖点列表、一句推荐语、[Shop VIOFO](url)。
    遇到下一个占位图、分隔线（---）或空两行后跟标题即认为这张卡结束。
    """
    import html as _html
    from urllib.parse import unquote

    parts = _CARD_IMG_TOKEN.fullmatch(lines[start].strip()).group(1).split("~")
    src = unquote(parts[0]) if parts else ""
    alt = unquote(parts[1]) if len(parts) > 1 else ""
    title_attr = unquote(parts[2]) if len(parts) > 2 else ""

    i = start + 1
    badge = heading_text = price = rating_line = shop_url = shop_label = subtitle = ""
    bullets: list[str] = []
    blurbs: list[str] = []
    while i < len(lines):
        text = lines[i].strip()
        if _CARD_IMG_TOKEN.fullmatch(text) or _CARD_RULE.match(text):
            break
        if not text:
            i += 1
            continue
        m_heading = re.match(r"^#{1,6}\s*(.+)$", text)
        m_bold = re.fullmatch(r"\*\*(.+?)\*\*", text)
        m_badge = re.fullmatch(r"`([^`]+)`", text)
        m_rating = re.match(r"^([^·|]{1,40})\s*·\s*([\d.]+)\s*/\s*5", text)
        m_bullet = re.match(r"^[-*+]\s+(.+)$", text)
        # 链接写成 [Shop VIOFO](<url>)，尖括号 escape 后是 &lt;/&gt;，URL 里的 & 是 &amp;；两种都要认。
        m_link = re.match(r"^\[([^\]]+)\]\(<?([^)\s]+?)>?\)$", text)
        if m_heading:
            # 紧跟在标题后的 `## …` 是卡片的主读数位（## $349.99、## 4K + 2K、## Premium pricing、## 8 hours），
            # 收进卡里；卖点或描述已经开始后再出现的标题（## Let me find the right one…）是下一段，卡片到此结束。
            # 2026-11-11 先改成只认价格，Botslab 0006-r2、0013-r2 的卡因此散掉，改回按位置判断。
            heading_body = m_heading.group(1).strip()
            if heading_text and not price and not bullets and not blurbs and not subtitle:
                price = heading_body
                i += 1
                continue
            if not heading_text and _card_price(heading_body) and not price:
                price = _card_price(heading_body)
                i += 1
                continue
            # markdown 图那种写法的卡，标题是 `## 1. 名称`；只认带编号的，免得把章节标题收进卡
            m_numbered = re.match(r"^\d+[.)]\s+(.+)$", heading_body)
            if m_numbered and not heading_text and not bullets and not blurbs and not subtitle:
                heading_text = re.sub(r"\*\*", "", m_numbered.group(1)).strip()
                i += 1
                continue
            break
        if m_bullet and re.match(r"^\[[ xX]\]", m_bullet.group(1)):
            break  # ChatGPT 追问表单的勾选项（- [x] Samsung），不是卖点
        # 卡片在这些地方结束，后面的内容交回正文渲染（2026-11-11 NG/0007-r4：最后一张卡吞了
        # 「**One question:** …」、机型清单、结尾句和脚注定义行）：
        if re.match(r"^\[\d+\]:\s*\S", text):
            break  # 脚注定义行，正文循环会把它删掉
        if re.sub(r"\*\*", "", text).rstrip().endswith(("?", "？")):
            break  # 向用户提问的句子
        if heading_text and re.match(r"^\*\*[^*]+\*\*\s*\S", text) and not _card_price(text):
            break  # 新的加粗引导段（**One question:** …、**我的推荐：** …）
        if m_bullet and blurbs:
            break  # 描述之后再出现的列表属于下一段；卡片的卖点列表在描述之前
        if not m_bullet and not m_heading and re.sub(r"\*\*", "", text).rstrip().endswith((":", "：")):
            break  # 引出下一段的句子（One question so I can recommend…: / You can also find it in Kenya:）
        if m_bold:
            inner = m_bold.group(1).strip()
            if inner.endswith(("?", "？")):
                break  # 追问句（**Which phone do you use?**）
            bold_price = _card_price(inner)
            if bold_price and not price:
                price = bold_price
            elif not heading_text and not bullets and not blurbs:
                # 标题有编号（**1. 标题**）和无编号（**itel ICW-201 Fast Charger**）两种写法
                heading_text = re.sub(r"^\d+\.\s*", "", inner)
            else:
                blurbs.append(text)
        elif m_badge and not badge and not bullets:
            badge = m_badge.group(1)
        elif m_rating and not rating_line:
            rating_line = f"{m_rating.group(1).strip()} · {m_rating.group(2)}/5"
        elif m_bullet:
            bullets.append(m_bullet.group(1))
        elif m_link and not shop_url:
            shop_label = m_link.group(1)
            shop_url = (m_link.group(2).strip().strip("<>")
                        .replace("&lt;", "").replace("&gt;", "").replace("&amp;", "&"))
        elif _card_price(text) and not price:
            price = _card_price(text)
        elif heading_text and not bullets and not blurbs and not subtitle:
            subtitle = text  # 标题下的一句副标题（Premium option、18W-class charger…），卖点列表在它后面
        else:
            # 推荐语、「View at Digital Store」这类后续行都保留，旧版只留第一行、其余静默丢掉
            blurbs.append(text)
        i += 1

    # 判定是不是商品卡：必须带价格或「x/5」评分，或同时有编号标题与 、 卖点/描述。
    # 文章配图（「XX Logo PNG Vector」这类带 title 的插图）也带 title，只凭 title 会认错；
    # 认不出就返回空串，调用方按普通内容继续渲染（2026-11-09 实测 0034 有两张插图混进卡片）。
    looks_like_card = bool(price) or bool(rating_line) or (
        bool(heading_text) and bool(bullets or blurbs or subtitle))
    if not looks_like_card:
        return "", start + 1

    name = heading_text or title_attr or alt
    card = ['<div class="product-card product-card-inline">']
    if src:
        card.append('<div class="product-card-img"><img src="' + _html.escape(src, quote=True) +
                    '" alt="' + _html.escape(alt, quote=True) +
                    '" loading="lazy" onerror="this.parentElement.style.display=\'none\'"></div>')
    card.append('<div class="product-card-body">')
    if badge:
        card.append(f'<span class="product-card-badge">{inline(badge)}</span>')
    if name:
        card.append(f'<div class="product-card-title">{inline(name)}</div>')
    if subtitle:
        card.append(f'<p class="product-card-blurb">{inline(subtitle)}</p>')
    meta = []
    if price:
        meta.append(f'<span class="product-card-price">{inline(price)}</span>')
    if rating_line:
        meta.append(f'<span class="product-card-rating">{inline(rating_line)}</span>')
    if meta:
        card.append('<div class="product-card-meta">' + " · ".join(meta) + "</div>")
    if bullets:
        card.append('<ul class="product-card-points">' +
                    "".join(f"<li>{inline(item)}</li>" for item in bullets) + "</ul>")
    for line in blurbs:
        card.append(f'<p class="product-card-blurb">{inline(line)}</p>')
    if shop_url:
        card.append('<a class="product-card-shop" href="' + _html.escape(shop_url, quote=True) +
                    '" target="_blank" rel="noopener noreferrer">' +
                    inline(shop_label or "Shop") + "</a>")
    card.append("</div></div>")
    return "".join(card), i



def classify_source_host(host: str, config: dict) -> str:
    """引用来源分类，唯一实现在 geo-metrics core `geo_presales_core.sources`（自有 > 竞品 > 域名表与缓存 > 其他）。"""
    from geo_presales_core.sources import classify_source_host as _core_classify
    return _core_classify(normalize_host(host or ""), config)


def build_details(collect_dir: Path, config: dict, regions: list[str], bank: dict,
                  display_objects: list[dict]) -> dict:
    """逐「国家 × 平台 × 题号」准备抽屉所需的明细。

    放在顶层而不是切片里：同一题的答案会在多个切片出现，放进切片会让文件成倍膨胀。
    抽屉按当前国家与平台查找；「全部国家」时取该平台第一个可用市场。

    display_objects 传入词表全集（all_objects），品牌提及识别所有可识别的竞品 +
    目标品牌；排序按「目标品牌优先，其余按正文首次出现位置」。
    """
    from geo_presales_core.util import domain_matches, find_alias_spans, normalize_url, resolve_alias_spans
    from geo_presales_core.shopping import attribute_cards

    # 正文品牌高亮只标 5 个核心品牌（目标 + 3 配置竞品 + 提及率最高开放品牌），
    # 与可见度主榜口径一致；词表全量仅用于「品牌提及」识别，不用于高亮。
    highlight_names = [
        obj["canonical_name"]
        for obj in display_objects
        if obj.get("role") in ("target", "competitor") or obj["object_id"] == "target"
    ]
    # 提及率最高的开放品牌（排第一的开放竞品）也加入高亮
    open_objs = [o for o in display_objects if o.get("role") not in ("target", "competitor")
                 and o["object_id"] != "target"]
    if open_objs:
        highlight_names.append(open_objs[0]["canonical_name"])

    target = next((obj for obj in config["objects"] if obj["object_id"] == "target"), None)
    target_domains = list((target or {}).get("official_domains") or [])
    question_zh = {}
    for question in bank["questions"]:
        key = str(question.get("question_id") or "").strip()
        if key:
            question_zh[key.zfill(4)] = question.get("question_zh") or ""
    details: dict[str, dict] = {}

    for platform_dir, label in DIR_TO_LABEL.items():
        for market in regions:
            folder = collect_dir / f"scraper.{platform_dir}" / market
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.json")):
                # 一题多次运行：文件名 0003.json 是第 1 次，0003-r2.json 是第 2 次（合成多轮采集目录的约定）。
                # 键仍按文件（US|ChatGPT|0003-r2），情感、译文回填都按文件对；抽屉按题号把多次运行归到一起。
                qid = path.stem
                run_tag = qid.partition("-r")[2]
                run_no = int(run_tag) if run_tag.isdigit() else 1
                result = (json.loads(path.read_text(encoding="utf-8")).get("task_result") or {})
                answer = str(result.get(ANSWER_FIELD.get(platform_dir, "result_text")) or "").strip()
                if not answer:
                    continue
                # 品牌提及与指标层同口径：在去引用正文上匹配（剥引用标签/定义行/图片 alt + 清商品卡
                # 商家列），否则 ([RivalH1][4]) 这类引用标签会被算成提及（2026-10-22）。
                # answer 原文仍用于正文渲染与引用抽取。
                ranking_text = de_cite.blank_merchant_columns(
                    de_cite.strip_citations(answer, result.get("follow_up_form")))
                # 和 facts 同口径（geo-metrics deterministic.prepare_answers）：失败页不认品牌；各品牌的命中
                # 先跨品牌做最长优先消解，「Databricks Marketplace」里不再另算出「Databricks」
                # （2026-12-14 两份售前报告复现抽屉比统计多列品牌）
                candidates = [] if not answer_validity(answer)[0] else [
                    {**span, "object_id": obj["object_id"]}
                    for obj in display_objects
                    for span in find_alias_spans(ranking_text, obj["aliases"], obj.get("case_sensitive_aliases"))
                ]
                first_start: dict[str, int] = {}
                for span in resolve_alias_spans(candidates):
                    first_start.setdefault(span["object_id"], span["start"])
                ranked = [(first_start[obj["object_id"]], obj) for obj in display_objects
                          if obj["object_id"] in first_start]
                # 按正文首次出现位置排序（2026-12-11 Suda：抽屉列表要按实际顺序，目标品牌不再置顶；
                # 目标用 ★ 和底色区分）。此前 2026-12-02 起目标置顶，列表顺序和 rank 数字对不上。
                ranked.sort(key=lambda item: item[0])
                true_rank = {id(obj): i for i, (_, obj) in enumerate(ranked, 1)}
                brands = [
                    {
                        "name": obj["canonical_name"] + (" ★" if obj["object_id"] == "target" else ""),
                        "domain": (obj["official_domains"] or [""])[0],
                        "rank": true_rank[id(obj)],
                        "target": obj["object_id"] == "target",
                    }
                    for _, obj in ranked
                ]
                # 单条回答的引用份额：与明细表 records[].citation_share、sources、KPI 完全同源。
                # 必须复用 _citation_entries（正文 pill + 缺定义行按位置回退平台字段 + 平台内链
                # 过滤 + Gemini/AIO 伪拆分折叠），不要在这里另起一套只认定义行、不做回退的解析——
                # 那会让 AIO（大量 pill 靠位置回退取 URL）抽屉与明细表对不上（2026-09-21 修）。
                cite_entries = _citation_entries(platform_dir, result, answer)
                effective = len(cite_entries)
                own_occurrences = sum(
                    1 for c in cite_entries
                    if c.get("domain_hint")
                    and any(domain_matches(c["domain_hint"], domain) for domain in target_domains))
                citations = []
                seen_urls = set()  # 展示层同一 URL 只列一次（Gemini/AIO 把同一页面拆成多条）
                for c in cite_entries:
                    raw_url = c.get("raw_url")
                    normalized = normalize_url(raw_url) if raw_url else None
                    if not normalized:
                        continue
                    canonical = normalized["canonical_url"]
                    if canonical in seen_urls:
                        continue
                    seen_urls.add(canonical)
                    citations.append({
                        "title": str(c.get("title") or "").strip() or normalized["host"],
                        "url": canonical,
                        "host": normalized["host"],
                        "source_name": c.get("source_name"),
                        "source_type": classify_source_host(normalized["host"], config),
                    })
                # 平台原始引用字段：直接从 task_result 提取，去重后的 URL 列表
                # AIO=source, Gemini=citations, ChatGPT=content_references, Perplexity=web_results
                platform_citations = []
                citation_field = CITATION_FIELD.get(platform_dir)
                if citation_field:
                    raw_items = result.get(citation_field) or []
                    if isinstance(raw_items, dict):  # Grok footnotes：以 card id 为键的对象
                        raw_items = list(raw_items.values())
                    if isinstance(raw_items, list):
                        seen_urls = set()
                        for item in raw_items:
                            if isinstance(item, dict):
                                url = str(item.get("url") or item.get("link") or item.get("href") or "").strip()
                            elif isinstance(item, str):
                                url = item.strip()
                            else:
                                continue
                            if not url:
                                continue
                            normalized = normalize_url(url)
                            if not normalized:
                                continue
                            canonical = normalized["canonical_url"]
                            if canonical in seen_urls:
                                continue
                            seen_urls.add(canonical)
                            platform_citations.append({
                                "url": canonical,
                                "host": normalized["host"],
                            })

                # ChatGPT 的 search_result 是搜索引擎返回的来源列表，与正文引用不同源
                search_results = []
                if platform_dir == "chatgpt":
                    for item in (result.get("search_result") or []):
                        url = str(item.get("url") or "").strip()
                        if url:
                            search_results.append({"url": url})

                fanout, related = query_suggestions(result)
                details[f"{market}|{label}|{qid}"] = {
                    # 回答里出现的商品卡（平台结构化字段），抽屉单次回答里按卡片渲染
                    "product_cards": detail_product_cards(platform_dir, result, display_objects, attribute_cards),
                    "question_zh": question_zh.get(qid.partition("-r")[0], ""),
                    "run": run_no,
                    "time": time.strftime("%m-%d %H:%M", time.localtime(path.stat().st_mtime)),
                    # ChatGPT search_model_queries、Grok web_search 检索词是 AI 自己生成的检索词；
                    # Gemini related_queries、Grok follow_up_suggestions 是推荐用户下一步问的问题，分开放
                    "fanout": fanout,
                    "related": related,
                    # 品牌高亮只覆盖目标 + 配置竞品 + 提及率最高开放品牌这 5 个核心品牌；
                    # 品牌识别（上方 brands）用全集，但正文高亮全量会让泛词（Sans/PUR/Vort）
                    # 误伤成斑点，干扰阅读。
                    "answer_html": markdown_to_html(
                        answer[:6000], highlight_names),
                    "brands": brands,
                    "citations": citations,
                    "platform_citations": platform_citations,
                    "search_results": search_results,
                    "citation_occurrences": effective,
                    # 0 写「0%」不写「0.0%」（Suda 2026-10-22，原基线报告规则）；没有引用写「—」
                    "citation_share": ((fmt_pct(own_occurrences / effective) if own_occurrences else "0%")
                                       if effective else "—"),
                }
    return details


def detail_product_cards(platform_dir: str, result: dict, objects: list[dict], attribute_cards) -> list[dict]:
    """单次回答的商品卡，按平台字段顺序：标题、价格、评分、前 3 个商家、图片、是否本品、本品是否带官网链接。"""
    cards = attribute_cards(extract_product_cards(platform_dir, result), objects) or []
    raw = ([x for x in result.get("source") or [] if isinstance(x, dict) and str(x.get("type") or "").casefold() == "product"]
           if platform_dir == "overview" else [x for x in result.get("products") or [] if isinstance(x, dict)])
    images = {}
    for item in raw:
        title = str(item.get("title") or "").strip()
        pics = item.get("image_urls") or item.get("thumbnails") or [item.get("thumbnail")]
        pic = next((str(u) for u in pics or [] if isinstance(u, str) and u.startswith("http")), "")
        if title and pic:
            images.setdefault(title, pic)
    out = []
    for card in cards:
        merchants = [o.get("merchant") for o in card.get("offers") or [] if o.get("merchant")]
        out.append({
            "title": card.get("title"),
            "price": card.get("price"),
            "rating": card.get("rating") if card.get("rating") not in (None, "", "0", 0) else None,
            "merchants": list(dict.fromkeys(merchants))[:3],
            "image": images.get(card.get("title") or "", ""),
            "target": card.get("object_id") == "target",
            "official": any(o.get("channel") == "official" for o in card.get("offers") or []),
        })
    return out


def query_suggestions(result: dict) -> tuple[list[str], list[str]]:
    """(检索词, 延伸问题)。口径同 geo-monitoring 基线报告（2026-11-04）。"""
    fanout, related = [], []

    def add(out, value):
        value = value.get("query") if isinstance(value, dict) else value
        if isinstance(value, str) and value.strip() and value.strip() not in out:
            out.append(value.strip())

    for field, out in (("search_model_queries", fanout), ("related_queries", related)):
        value = result.get(field)
        value = value.get("queries") if isinstance(value, dict) else value
        for item in value or []:
            add(out, item)
    for usage in result.get("tool_usages") or []:  # Grok：web_search 的检索词在 tool_args 里
        if isinstance(usage, dict) and usage.get("tool_name") == "web_search":
            try:
                add(fanout, (json.loads(usage.get("tool_args") or "{}") or {}).get("query"))
            except (ValueError, AttributeError):
                pass
    for item in result.get("follow_up_suggestions") or []:
        add(related, item)
    return fanout, related



def build_scope_notes(slices: dict, platforms: list[str]) -> list[dict]:
    """口径降级说明。

    采集侧未触发回答（AIO 不是每次都会触发）按降级口径处理：不计入任何分母，
    也不计为「未提及」。这会让各平台的可见度分母不等，必须在报告里写明，
    否则客户会拿不同分母的比率直接横比。
    """
    counts = {}
    for platform in platforms:
        payload = (slices.get(f"|{platform}|") or {}).get("_counts")
        if payload:
            counts[platform] = payload
    degraded = {p: c["answers"] - c["valid_answers"] for p, c in counts.items()
                if c["answers"] > c["valid_answers"]}
    if not degraded:
        return []
    parts = "、".join(f"{p} {n} 条" for p, n in degraded.items())
    denominators = " / ".join(
        f"{p} {counts[p]['discovery_answers']}" for p in platforms if p in counts)
    return [{
        "code": "DEGRADED_DENOMINATOR",
        "label": "口径降级",
        "detail": f"{parts}未触发回答（模型未产出正文），已按降级口径处理："
                  f"不计入任何分母，也不计为「未提及」。可见度分母因此为 {denominators}。",
        "platforms": sorted(degraded),
    }]


def main(argv=None) -> int:
    args = parse_args(argv)
    platforms = discover_platforms(args.collect)
    configure_platforms(platforms)
    requested_regions = [r.strip() for r in args.regions.split(",") if r.strip()]
    regions = requested_regions or discover_regions(args.collect, platforms)
    print(f"发现平台：{'、'.join(f'{d}({label})' for d, label in platforms)}；"
          f"市场：{'、'.join(regions)}")

    case = load_case(args.case)
    rows = load_question_rows(args.questions)
    lexicon_entries, lexicon_uncertain, lexicon_status = load_lexicon(args.lexicon)

    # 主题映射：题库主题（可能是当地语言）→ 报告展示名。CLI 覆盖 Case。
    topic_labels = dict(case.get("topic_labels") or {})
    if args.topic_labels:
        for pair in args.topic_labels.split(","):
            if "=" in pair:
                src, dst = pair.split("=", 1)
                if src.strip() and dst.strip():
                    topic_labels[src.strip()] = dst.strip()
    if topic_labels:
        for r in rows:
            t = str(r.get("topic") or "").strip()
            if t in topic_labels:
                r["topic"] = topic_labels[t]
        print(f"主题映射已应用：{len(topic_labels)} 条 → {sorted(set(topic_labels.values()))}")

    # 2026-10-29 起主题在生词时从矩阵行聚出，题库的 topic 为准。题库主题都在 Case 主题里（旧题库）时
    # 保留 Case 的顺序；题库里有 Case 没写的主题时改用题库主题，Case 主题只当没写 topic 时的兜底。
    case_topics = [t.strip() for t in str(case["topics_raw"]).replace("，", ",").split(",") if t.strip()]
    bank_topics = list(dict.fromkeys(t for t in (str(r.get("topic") or "").strip() for r in rows) if t))
    if case_topics and set(bank_topics) <= set(case_topics):
        topics = case_topics
    else:
        topics = bank_topics or case_topics
        if case_topics:
            print(f"题库主题与 Case 主题不同，按题库主题出报告：{topics}（Case 写的是 {case_topics}）")

    config = build_config(case, topics, lexicon_entries, load_domain_cache(args.domain_cache),
                          core_util.read_case_sensitive_aliases(args.lexicon),
                          core_util.read_lexicon_list(args.lexicon, "competitor_site_domains"))
    name_hints = brand_name_hints(config["objects"], case.get("category") or "")
    if name_hints:
        print("品牌名提示：品牌名用买家或行业常用的代表性名称，产品线、系列名不进品牌名"
              "（见 geo-metrics SKILL「品牌词表」）：", file=sys.stderr)
        for hint in name_hints:
            print(f"  - {hint}", file=sys.stderr)
    if args.sku_map:
        config["sku_map"] = json.loads(Path(args.sku_map).read_text(encoding="utf-8"))
    bank = build_question_bank(rows, config, topics)

    run_root = Path(tempfile.mkdtemp(prefix="georeport-"))
    try:
        index, sample_issues, order_issues = build_answers_index(
            args.collect, config, bank, run_root, regions)

        # 门禁：引用来源域名没判读就统计，会全落进「其他」（2026-11-11 思特森、11-13 路拓两次）。
        from geo_presales_core.sources import enforce_judged, unjudged_coverage, UNJUDGED_EXIT_CODE
        coverage = unjudged_coverage(
            {"host": c.get("host"), "title": c.get("title"), "url": c.get("canonical_url"),
             "basis": "unjudged" if c.get("classification_source") == "default_other" else "judged"}
            for doc in index.values() for a in doc["answers"] if is_valid(a) for c in a.get("citations") or [])
        candidates_path = args.out.with_name(args.out.stem + ".domain-candidates.json")
        if not enforce_judged(coverage, candidates_path, args.allow_unjudged_domains, "引用来源门禁"):
            return UNJUDGED_EXIT_CODE

        slices: dict[str, dict] = {}
        # 意图类型切片（topic 位写「类型:发现」）：前端选了意图类型、没选主题时用。只有一种类型时不出。
        type_labels = list(dict.fromkeys(
            INTENT_LABEL[key] for key in INTENT_ORDER
            if any(q.get("diagnostic_intent") == key for q in bank["questions"])))
        type_topics = [TYPE_TOPIC_PREFIX + label for label in type_labels] if len(type_labels) > 1 else []
        # region 为 "" 的合并国家切片：把各市场样本合池，口径不变
        for region in regions + [""]:
            per_platform = {}
            for platform_label in PLATFORM_LABELS:
                for topic in [""] + topics + type_topics:
                    per_platform[(region, platform_label, topic)] = build_slice(
                        region, platform_label, topic, config, bank, index, {}, regions,
                        args.source_limit)
            for platform_label in [""] + PLATFORM_LABELS:
                for topic in [""] + topics + type_topics:
                    result = build_slice(region, platform_label, topic, config, bank,
                                         index, per_platform, regions, args.source_limit)
                    result.pop("_rows", None)
                    slices[f"{region}|{platform_label}|{topic}"] = result

        meta = build_meta(case, rows, config, topics, regions, lexicon_status,
                          args.collect, sample_issues, order_issues,
                          len(lexicon_entries), len(lexicon_uncertain),
                          brand_suffixes=[s.strip() for s in args.brand_suffixes.split(",")
                                          if s.strip()])
        # 抽屉「品牌提及」识别词表全集：目标品牌 + 配置竞品 + 所有开放品牌，
        # 任何可识别品牌在正文出现都计入（Suda 2026-09-18：回答详情品牌提及识别全量）。
        # 可见度板块的 5 品牌展示口径不变，那是切片层逻辑，不经过这里。
        meta["scope_notes"] = build_scope_notes(slices, list(PLATFORM_LABELS))
        # 意图类型 → 主题（一个主题只有一种类型），前端主题下拉按选中的类型收窄
        meta["intent_topics"] = {
            label: [t for t in topics if any(
                q.get("topic_id") == t and INTENT_LABEL.get(q.get("diagnostic_intent")) == label
                for q in bank["questions"])]
            for label in type_labels}
        meta["type_topic_prefix"] = TYPE_TOPIC_PREFIX
        meta["source_classification"] = {
            "total_citations": coverage["total_citations"],
            "unjudged_citations": coverage["unjudged_citations"],
            "unjudged_share": coverage["unjudged_share"],
            "limit": coverage["limit"],
            "unjudged_domains": len(coverage["candidates"]),
            "low_volume_citations": coverage["low_volume_citations"],
            "low_volume_share": coverage["low_volume_share"],
            "low_volume_domains": coverage["low_volume_domains"],
            "low_volume_threshold": coverage["low_volume_threshold"],
            "allowed_reason": args.allow_unjudged_domains.strip()
            if coverage["unjudged_share"] > coverage["limit"] else "",
        }
        switch, switch_source = resolve_shopping_cards(args.shopping_cards, case.get("shopping_cards"))
        if switch:
            meta["shopping_cards"] = switch
        meta["shopping_cards_source"] = switch_source
        print(f"商品卡开关：{switch or '未定，默认关'}（{switch_source}）")
        # 商品卡都没带商家时不出「官网购买链接覆盖率」（只会是一排 0%）
        detail = shopping_detail_by_region(args.collect, regions)
        meta["shopping_offers_returned"] = any(row["detailed"] for row in detail.values())
        details = build_details(args.collect, config, regions, bank, all_objects(config))
        facts = build_facts(index, config, regions)
        facts["source_limit"] = args.source_limit
        write_json(args.out, {"schema": SCHEMA, "meta": meta, "slices": slices,
                              "details": details, "facts": facts})
    finally:
        shutil.rmtree(run_root, ignore_errors=True)

    print(f"写出 {args.out}")
    print(f"切片 {len(slices)} 个；对象 {len(config['objects'])} 个；品牌词表 {lexicon_status}")
    for region in regions + [""]:
        base = slices[f"{region}||"]
        kpi, counts = base["kpis"], base["_counts"]
        print(f"  {region or '全部国家'}: 提及率 {kpi['mention_rate']}  排名 {kpi['mention_rank']}  "
              f"声量份额 {kpi['share_of_voice']}  平均位置 {kpi['average_rank']}  "
              f"引用份额 {kpi['official_share']}  "
              f"官网引用率 {kpi['official_citation_rate']}（{kpi['official_citation_counts']}）  "
              f"带官网的提及率 {kpi['linked_mention_rate']}（{kpi['linked_mention_counts']}）  "
              f"(有效答案 {counts['valid_answers']}/{counts['answers']}，"
              f"discovery {counts['discovery_answers']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
