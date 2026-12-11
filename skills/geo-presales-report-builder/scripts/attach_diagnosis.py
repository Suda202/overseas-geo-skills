"""把分析师写的诊断内容接进 report-data.json 顶层 ``diagnosis`` 键。

诊断与行动的判断（主题优先级、冲突、缺的页面、行动清单）由分析师读报告后写成
diagnosis.json；本脚本只做接入，不改写内容，渲染层原样展示。缺字段照常写入，
由渲染层按空表处理，不在这里报错。

diagnosis.json 结构（字段都是可选的）：
    {"scope_note": "...",
     "module_insights": {"overview": {"headline": "...", "points": [...]}, ...},
                         # 键：overview / competition / sources / distribution / shopping
     "topics": [{"topic", "priority", "opt_priority", "opt_priority_basis", "gap": [短句, ...]}],
     "conflicts": [{"item", "ai_says", "site_says", "impact", "fix"}],
     "missing_pages": [{"priority", "topic", "type", "page", "content", "where", "evidence", "reference", "check_note"}],
     # 2026-12-11 起：gap 写 2–4 条短句；「做什么」不再写在 topics.next，并进行动清单的 content；
     # check_note 是内部核对记录（查过哪些页、用什么词查），不显示。字数上限见 LENGTH_LIMITS，超了只警告。
     "actions": [{"action", "owner", "priority", "topic", "measure"}]}

用法：
    python3 attach_diagnosis.py --report report-data.json --diagnosis diagnosis.json [--difficulty <目录>] --out report-data.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="把诊断与行动写入 report-data.json")
    parser.add_argument("--report", type=Path, required=True, help="report-data.json 路径")
    parser.add_argument("--diagnosis", type=Path, required=True, help="分析师写的 diagnosis.json")
    parser.add_argument("--difficulty", type=Path,
                        help="difficulty.py 的输出目录或 difficulty.json：报告没接难度模块时，障碍检查从这里读（不写进报告）")
    parser.add_argument("--out", type=Path, required=True, help="输出路径（可与 --report 相同）")
    return parser.parse_args(argv)


# 字数上限（不计空白和 ** 加粗标记），超了只警告不阻断（Suda 2026-12-11）。
# 定法：表格每格是「一句结论 + 一条证据」能写下的长度；诊断卡是各模块唯一的结论层，放宽。
# Ulike 12-11 版诊断模块正文 3748 字，主要来自主题诊断与行动清单重复写同一件事、核对过程写进正文，
# 上限只兜底，不靠它压字数。
LENGTH_LIMITS = {
    "gap_item": 60,        # 差在哪每条
    "gap_items": (2, 4),   # 差在哪条数
    "page": 30,            # 要做什么（标题）
    "content": 100,        # 写什么（常要列几项，和为什么同宽）
    "evidence": 100,       # 为什么
    "headline": 60,        # 诊断卡结论
    "point": 120,          # 诊断卡每条
    "points": (3, 4),      # 诊断卡条数
}


def text_len(value) -> int:
    return len(re.sub(r"\s|\*\*", "", str(value or "")))


def check_lengths(diagnosis: dict) -> None:
    """非阻断自检：字数与写法（2026-12-11）。"""
    lim = LENGTH_LIMITS
    notes = []
    topic_names = [str(t.get("topic") or "") for t in diagnosis.get("topics") or []]
    for t in diagnosis.get("topics") or []:
        name = t.get("topic")
        gap = t.get("gap")
        if isinstance(gap, str):
            notes.append(f"主题「{name}」gap 是一段文字，改成 2–4 条短句的列表")
        elif isinstance(gap, list):
            lo, hi = lim["gap_items"]
            if not lo <= len(gap) <= hi:
                notes.append(f"主题「{name}」gap {len(gap)} 条，应 {lo}–{hi} 条")
            for i, item in enumerate(gap, 1):
                if text_len(item) > lim["gap_item"]:
                    notes.append(f"主题「{name}」gap 第 {i} 条 {text_len(item)} 字，上限 {lim['gap_item']}")
        if str(t.get("next") or "").strip():
            notes.append(f"主题「{name}」还写了 next：「做什么」并进行动清单（content），topics 里不再写")
    pages = diagnosis.get("missing_pages") or []
    topic_fields = []
    for i, row in enumerate(pages, 1):
        topic = str(row.get("topic") or row.get("for_topic") or "")
        topic_fields.append(topic)
        if not topic and str(row.get("priority") or "") != "可选":
            notes.append(f"行动清单第 {i} 条「{str(row.get('page'))[:20]}」没写 topic（对应哪个主题）")
        for field in ("page", "content", "evidence"):
            n = text_len(row.get(field))
            if n > lim[field]:
                notes.append(f"行动清单第 {i} 条 {field} {n} 字，上限 {lim[field]}"
                             + ("；核对过程挪到 check_note" if field == "evidence" else ""))
    for t in diagnosis.get("topics") or []:
        name = str(t.get("topic") or "")
        # 主题名本身可能带「、」（「肤色、毛发与身体状况适用」），按全名子串对，不按分隔符拆
        if str(t.get("opt_priority") or t.get("priority") or "") in ("高", "中") and pages \
                and not any(name and name in field for field in topic_fields):
            notes.append(f"主题「{name}」优先级{t.get('opt_priority') or t.get('priority')}，行动清单里没有对应这个主题的行动")
    for key, block in (diagnosis.get("module_insights") or {}).items():
        if not isinstance(block, dict):
            continue
        if text_len(block.get("headline")) > lim["headline"]:
            notes.append(f"诊断卡 {key} headline {text_len(block.get('headline'))} 字，上限 {lim['headline']}")
        points = block.get("points") or []
        lo, hi = lim["points"]
        if not lo <= len(points) <= hi:
            notes.append(f"诊断卡 {key} points {len(points)} 条，应 {lo}–{hi} 条")
        for i, p in enumerate(points, 1):
            if text_len(p) > lim["point"]:
                notes.append(f"诊断卡 {key} 第 {i} 条 {text_len(p)} 字，上限 {lim['point']}")
    if notes:
        print(f"警告：诊断写法与字数（diagnosis-writing.md「篇幅」）{len(notes)} 处：")
        for n in notes:
            print(f"  - {n}")


def check_missing_pages(diagnosis: dict) -> None:
    """非阻断自检：写「新建」的行动要说明已核对现有站点。"""
    rows = diagnosis.get("missing_pages") or []
    suspects = []
    for i, row in enumerate(rows, start=1):
        page = str(row.get("page") or "")
        evidence = str(row.get("evidence") or "") + str(row.get("check_note") or "")
        if ("新建" in page or "新增" in page) and not any(k in evidence for k in ("已查", "核对", "现有页", "现有")):
            suspects.append((i, page[:48]))
    if suspects:
        print("警告：以下行动写「新建」，但 evidence 未说明已核对现有站点（写清单前先拉 sitemap 与产品/方案/案例页核对）：")
        for i, page in suspects:
            print(f"  {i}. {page}")
    inv = diagnosis.get("site_inventory")
    if isinstance(inv, list) and inv:
        print(f"已登记核对站点页面：{len(inv)} 条")


# 「品牌没有 / 不在」类否定断言。断言错了会直接生成错的行动（2026-12-02 IOTCOMM：名录里其实有本品，
# 诊断写成「不在名录」，行动清单让品牌方去做已经做过的认证）。这里不判对错，只把句子列出来逼核对。
ABSENCE = re.compile(
    r"不在[^，。；]{0,12}(名录|名单|目录|榜单|列表)|未(获|取得|通过)?认证|没有[^，。；]{0,8}认证"
    r"|没有(出现|被提到|提到)|都没(有)?出现|完全没|从未(出现|被)|未被提及|进不了名单")
# 目标品牌在该主题有提及时，不能写「没出现」类断言
NOT_SEEN = re.compile(r"不在[^，。；]{0,8}名单|没有出现|都没(有)?出现|完全没(有)?(被)?(提到|出现)|未被提及|没被提到|从未出现")
# conflicts 只放 AI 说错或说不清的；AI 没说就不是冲突
AI_SILENT = re.compile(r"尚未|没有(引用|提到|提及)|未(引用|提到|提及)|没提")


# 发现、替代题：题面没点本品，AI 自己挑候选。判「有没有出现」只数这两类题的回答（2026-12-10）。
# 「被提及」只看正文里有没有品牌名（明细 brands 的 target），不判 AI 是否在推荐它——推荐是主观判断，容易错（Suda 2026-12-10）
RECOMMEND_INTENTS = {"发现", "替代"}
# difficulty.py 判的三种障碍在报告里的原因短句（attach_difficulty.opt_reason）
BARRIER_REASONS = {"AI 推荐的多是别的品类", "竞品的关键参数更强", "AI 主要引用第三方网站"}


def topic_mentions(report: dict) -> dict:
    """按 report-data 明细数每个主题的回答数与目标品牌被提及数，发现、替代题和点名题分开。

    返回 {topic: {"rec": 发现、替代题回答数, "rec_hit": 其中提到品牌的, "named": 点名类回答数, "named_hit": …}}。
    """
    questions = {int(q["qid"]): q for q in (report.get("meta") or {}).get("questions") or []
                 if str(q.get("qid", "")).isdigit()}
    counts: dict = {}
    for key, row in (report.get("details") or {}).items():
        try:
            qid = int(key.split("|")[2].partition("-r")[0])
        except (IndexError, ValueError):
            continue
        q = questions.get(qid)
        if q is None:
            continue
        kind = "rec" if q.get("intent") in RECOMMEND_INTENTS else "named"
        hit = any(b.get("target") for b in row.get("brands") or [])
        entry = counts.setdefault(q.get("topic") or "", {"rec": 0, "rec_hit": 0, "named": 0, "named_hit": 0})
        entry[kind] += 1
        entry[f"{kind}_hit"] += 1 if hit else 0
    return counts


def prompts_from_difficulty(report: dict, path: Path) -> dict:
    """直接读 difficulty.json，换成报告题号 → {opt_reason}，只给障碍检查用（2026-12-10：售前报告统计完就跑难度，
    但不一定出难度模块）。题号对法与 attach_difficulty 相同：先对题号，再对题面。"""
    import attach_difficulty as ad
    src = path / "difficulty.json" if path.is_dir() else path
    diff = json.loads(src.read_text(encoding="utf-8"))
    questions = (report.get("meta") or {}).get("questions") or []
    by_text = {ad.norm(q.get("en")): q for q in questions}
    by_id = {str(q.get("question_id")): q for q in questions if q.get("question_id")}
    out = {}
    for p in diff.get("prompts") or []:
        q = by_id.get(str(p["question_id"])) or by_text.get(ad.norm(p.get("question")))
        if q and p.get("n") and p.get("优化难度") in ad.LEVELS:
            out[str(q["qid"])] = {"opt_reason": ad.opt_reason((p.get("detail") or {}).get("opt_code") or "", p.get("detail") or {}, "")[0]}
    return out


def topic_barriers(report: dict, prompts: dict | None = None) -> dict:
    """每个主题评估过的题数和有障碍的题数：{topic: (有障碍, 评估过)}。
    难度取报告里接入的（5c）；没接时用 --difficulty 读进来的。"""
    prompts = (report.get("difficulty") or {}).get("prompts") or prompts or {}
    topic_of = {str(q.get("qid")): q.get("topic") or "" for q in (report.get("meta") or {}).get("questions") or []}
    out: dict = {}
    for qid, entry in prompts.items():
        topic = topic_of.get(str(qid))
        if topic is None:
            continue
        barrier, total = out.get(topic, (0, 0))
        out[topic] = (barrier + (1 if entry.get("opt_reason") in BARRIER_REASONS else 0), total + 1)
    return out


def basis_line(topic: dict, head: str) -> str:
    """opt_priority_basis 里以 head 开头的那一行（去掉 head 和冒号）。"""
    for line in str(topic.get("opt_priority_basis") or "").splitlines():
        if line.strip().startswith(head):
            return line.strip()[len(head):].lstrip("：: ")
    return ""


def iter_texts(diagnosis: dict):
    mi = diagnosis.get("module_insights") or {}
    for name, block in mi.items():
        if isinstance(block, dict):
            yield f"诊断卡 {name}", str(block.get("headline") or "")
            for i, pt in enumerate(block.get("points") or [], 1):
                yield f"诊断卡 {name} 第 {i} 条", str(pt)
    for t in diagnosis.get("topics") or []:
        for field in ("gap", "next", "opt_priority_basis", "changeability_basis"):
            value = t.get(field)
            yield f"主题「{t.get('topic')}」{field}", "；".join(map(str, value)) if isinstance(value, list) else str(value or "")
    for i, row in enumerate(diagnosis.get("missing_pages") or [], 1):
        for field in ("page", "content", "evidence"):
            yield f"行动清单第 {i} 条 {field}", str(row.get(field) or "")


def check_claims(report: dict, diagnosis: dict, extra_prompts: dict | None = None) -> None:
    """非阻断自检：否定断言、与读数矛盾的「没出现」、AI 没说话的冲突、主题名对不上。"""
    known = [t for t in ((report.get("meta") or {}).get("topics") or [])]
    for t in diagnosis.get("topics") or []:
        if known and t.get("topic") not in known:
            print(f"警告：主题诊断里的「{t.get('topic')}」不是报告主题（报告主题：{'、'.join(known)}）")

    mentions = topic_mentions(report)
    for t in diagnosis.get("topics") or []:
        c = mentions.get(t.get("topic"))
        if not c:
            continue
        # 有发现、替代题的主题只数这两类：点名题里品牌必然被提到，不能拿来否定「没出现」
        if c["rec"]:
            n, scope = c["rec_hit"], f"发现、替代题 {c['rec']} 条回答里"
        else:
            n, scope = c["named_hit"], f"点名题 {c['named']} 条回答里"
        for field in ("gap", "next", "opt_priority_basis", "changeability_basis"):
            value = t.get(field)
            text = "；".join(map(str, value)) if isinstance(value, list) else str(value or "")
            m = NOT_SEEN.search(text)
            if n and m:
                print(f"警告：主题「{t.get('topic')}」{scope}有 {n} 条提到目标品牌，{field} 却写「{m.group(0)}」，"
                      "回到素材包「本品被提及的回答」核对")

    barriers = topic_barriers(report, extra_prompts)
    for t in diagnosis.get("topics") or []:
        barrier, total = barriers.get(t.get("topic"), (0, 0))
        effect = basis_line(t, "只改官网的效果")
        if total and barrier * 2 > total and effect[:1] in ("好", "高"):
            print(f"警告：主题「{t.get('topic')}」评估过的 {total} 道题里 {barrier} 道有障碍（品类错位 / 硬规格劣势 / "
                  f"第三方主导），只改官网的效果却写「{effect[:12]}」；过半有障碍不能写「好」")

    hits = [(where, m.group(0), text) for where, text in iter_texts(diagnosis) for m in [ABSENCE.search(text)] if m]
    if hits:
        print("提醒：以下是「品牌没有 / 不在」类断言，确认每条都查过一手来源"
              "（官网原文、名录或目录页原文，用品牌名、别名和官网域名搜，不只用公司全称）：")
        for where, word, text in hits:
            print(f"  - {where}：「{word}」… {text[:60]}")

    for i, row in enumerate(diagnosis.get("conflicts") or [], 1):
        said = str(row.get("ai_says") or "")
        if AI_SILENT.search(said):
            print(f"警告：冲突第 {i} 条「{row.get('item')}」的 AI 说法是「{said[:30]}」——AI 没说就不是冲突，"
                  "官网自身口径不一致改放行动清单（统一关键数字）")


def check_shopping_insight(report: dict, diagnosis: dict) -> None:
    """非阻断自检：商品卡模块会出，诊断却没写 module_insights.shopping 时提醒（2026-12-11）。"""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from render_report import shopping_switch  # 与渲染层同一个开关判据
    if not shopping_switch(report).get("enabled"):
        return
    if not ((diagnosis.get("module_insights") or {}).get("shopping")):
        print("警告：报告会出「购物商品卡」模块，但 diagnosis.json 的 module_insights 没有 shopping 卡；"
              "按 geo-gap-diagnosis diagnosis-writing.md「诊断卡」补写，素材见 materials.md「商品卡」一节")


def main() -> int:
    args = parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    diagnosis = json.loads(args.diagnosis.read_text(encoding="utf-8"))
    report["diagnosis"] = diagnosis
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    check_missing_pages(diagnosis)
    check_lengths(diagnosis)
    extra = prompts_from_difficulty(report, args.difficulty) if args.difficulty else None
    check_claims(report, diagnosis, extra)
    check_shopping_insight(report, diagnosis)
    topics = len((diagnosis.get("topics") or [])) if isinstance(diagnosis, dict) else 0
    conflicts = len((diagnosis.get("conflicts") or [])) if isinstance(diagnosis, dict) else 0
    pages = len((diagnosis.get("missing_pages") or [])) if isinstance(diagnosis, dict) else 0
    actions = len((diagnosis.get("actions") or [])) if isinstance(diagnosis, dict) else 0
    print(f"诊断接入：主题 {topics} / 冲突 {conflicts} / 缺页 {pages} / 行动 {actions} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
