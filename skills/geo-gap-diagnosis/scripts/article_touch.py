#!/usr/bin/env python3
"""复测流程发来的文章 URL → 每道题「官网补没补这道题要的内容」的草稿（touched-draft.csv），给 backtest_difficulty.py 用。

脚本只出草稿：能确定的写「是 / 否」，拿不准的写「待判」，由分析师（Agent）读文章标题和小标题逐条定，
改成 touched.csv 后再跑回测。backtest_difficulty.py 见到「待判」会停。规则在 diagnosis-rules.md 第 8.6 节。

写之前先列的出错方式（每条都有处理）：
1. 文章抓不到（403、超时、JS 空壳）→ 经 shared/scripts/net.py 直连 → Scrapeless 代理 → Wayback；
   仍拿不到就退回 URL 路径里的词（slug），articles.csv 记来源，靠 slug 判的题最多给「待判」。
2. 品类词把每道题都配上（countertop water purifier 出现在每道题里）→ 在 ≥50% 的题里都出现的词当通用词去掉，
   只用每道题自己的条件词比对。
3. 同义改写配不上（renters / rental、plumbing-free / no plumbing）→ 词按前 5 个字母比，差一点的给「待判」不给「否」。
4. 题面不是拉丁字母（泰语、中文没有空格分词）→ 全部「待判」，写明原因。
5. 复测之后才发的文章算进去 → 给了 --retest-date 和文章发布日期时，晚于复测的不算。
6. 同一篇文章的多个地区版本（/en-sg/、/en-hk/）重复计数 → 按路径最后一段去重。
7. 用复测结果反推（复测引用了这篇就算补了）→ 不读复测数据，只看文章本身，避免回测自己证明自己。
8. 只看标题漏掉正文里的条件 → 比对标题、meta 描述和 h1–h3 小标题；全文不比（全文几乎什么词都有，会全判「是」）。
9. 小标题里的泛词把不相干的题配成「是」（Bewinch 实测：「The Cleaning Routine in Practice」把「practical for older
   adults」配上了；FAQ 小标题会把别的题面原样抄进来）→ 「是」只认标题本身中了 ≥2 个条件词且占一半以上；
   只在小标题、描述里中的给「待判」，由 Agent 读小标题定。宁可多给待判，也不要错给「是」：错给「是」会跳过复核。

输入：
- --articles：URL 清单。txt 每行一个，或 CSV（url[, published, title]）。CSV 给了 title 时抓不到也能用标题。
- --baseline：基线 difficulty.py 的输出目录或 difficulty.json（取题号、题面、主题）。
- --retest-date（可选）：复测采集日期 YYYY-MM-DD。
- --country：抓取走代理时的节点（默认 SG）。

输出（--out）：touched-draft.csv（question_id, touched, score, basis, articles）、articles.csv（每篇文章的抓取来源、标题、小标题）。

用法：
    python3 -I article_touch.py --articles urls.txt --baseline <difficulty 目录> --out touched [--retest-date 2026-10-23]
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shared" / "scripts"))

STOP = set("""a an and are as at be best brand brands by can do does for from good has have how i in is it its
latest me most my of on or should that the their them these they this to top what when where which who why will
with you your recommend recommended suggest consider options option good great""".split())
YES_SCORE = 0.5      # 一道题自己的条件词在某篇文章里出现一半以上，且至少 2 个 → 是
MAYBE_SCORE = 0.25   # 出现 1/4 以上或只中 1 个 → 待判
GENERIC_SHARE = 0.5  # 在 ≥50% 的题里都出现的词当通用词
LATIN = re.compile(r"[a-z]")


def words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z0-9'-]+", (text or "").casefold()) if w not in STOP and len(w) > 2]


def stem(w: str) -> str:
    return w[:5]


def load_articles(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".csv":
        rows = list(csv.DictReader(text.splitlines()))
        return [{"url": r["url"].strip(), "published": (r.get("published") or "").strip(),
                 "title_hint": (r.get("title") or "").strip()} for r in rows if (r.get("url") or "").strip()]
    return [{"url": line.strip(), "published": "", "title_hint": ""}
            for line in text.splitlines() if line.strip().startswith("http")]


def slug_of(url: str) -> str:
    return unquote(urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])


def parse_page(raw: bytes) -> dict:
    t = raw.decode("utf-8", "replace")
    def grab(pat):
        return [html.unescape(re.sub(r"<[^>]+>", " ", m)).strip() for m in re.findall(pat, t, re.I | re.S)]
    title = (grab(r"<title[^>]*>(.*?)</title>") or [""])[0]
    desc = (re.findall(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']', t, re.I) or [""])[0]
    heads = [h for h in grab(r"<h[1-3][^>]*>(.*?)</h[1-3]>") if h][:40]
    return {"title": re.sub(r"\s+", " ", title), "description": html.unescape(desc), "headings": heads}


def fetch_all(arts: list[dict], country: str) -> None:
    import net  # noqa: PLC0415  （shared/scripts/net.py：直连 → 代理 → Wayback，结果按 URL 缓存）
    from concurrent.futures import ThreadPoolExecutor

    def one(a):
        try:
            head, body = net.get(a["url"], country)
        except Exception as e:  # noqa: BLE001
            head, body = f"读不到：{type(e).__name__}: {e}", None
        return head, body

    with ThreadPoolExecutor(5) as ex:
        for a, (head, body) in zip(arts, ex.map(one, arts)):
            page = parse_page(body) if body else {"title": "", "description": "", "headings": []}
            if page["title"] or page["headings"]:
                a.update(page, source="页面", fetch=head.split("——")[-1].strip()[:80])
            elif a["title_hint"]:
                a.update(title=a["title_hint"], description="", headings=[], source="清单标题", fetch=head[:80])
            else:
                a.update(title=slug_of(a["url"]).replace("-", " "), description="", headings=[], source="网址",
                         fetch=head[:80])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--articles", type=Path, required=True)
    ap.add_argument("--baseline", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--retest-date", default="")
    ap.add_argument("--country", default="SG")
    ap.add_argument("--no-fetch", action="store_true", help="不联网：只用清单里的标题或网址（测试、离线用）")
    args = ap.parse_args(argv)

    src = args.baseline / "difficulty.json" if args.baseline.is_dir() else args.baseline
    prompts = [p for p in json.loads(src.read_text(encoding="utf-8"))["prompts"]
               if p.get("优化难度") not in ("不适用", None)]

    arts, seen, dropped = [], set(), []
    for a in load_articles(args.articles):
        key = slug_of(a["url"]).casefold()
        if key in seen:
            dropped.append((a["url"], "同一篇文章的其他地区版本"))
            continue
        if args.retest_date and a["published"] and a["published"] > args.retest_date:
            dropped.append((a["url"], f"发布于 {a['published']}，晚于复测 {args.retest_date}"))
            continue
        seen.add(key)
        arts.append(a)
    if args.no_fetch:
        for a in arts:
            a.update(title=a["title_hint"] or slug_of(a["url"]).replace("-", " "), description="", headings=[],
                     source="清单标题" if a["title_hint"] else "网址", fetch="不联网")
    else:
        fetch_all(arts, args.country)
    for a in arts:
        a["title_stems"] = {stem(w) for w in words(a["title"])}
        a["stems"] = a["title_stems"] | {stem(w) for w in words(" ".join([a["description"], *a["headings"]]))}

    q_stems = {p["question_id"]: {stem(w) for w in words(p.get("question") or "")} for p in prompts}
    df = Counter(s for ss in q_stems.values() for s in ss)
    generic = {s for s, n in df.items() if n / max(len(prompts), 1) >= GENERIC_SHARE}

    rows = []
    for p in prompts:
        qid, q = p["question_id"], p.get("question") or ""
        own = q_stems[qid] - generic
        if not LATIN.search(q.casefold()):
            rows.append({"question_id": qid, "touched": "待判", "score": "", "articles": "",
                         "basis": "题面不是拉丁字母，脚本分不了词，逐篇人工判"})
            continue
        if not own:
            rows.append({"question_id": qid, "touched": "待判", "score": "", "articles": "",
                         "basis": "题面只有通用品类词，没有自己的条件，人工判"})
            continue
        scored = sorted(((len(own & a["stems"]) / len(own), len(own & a["stems"]), a) for a in arts),
                        key=lambda x: (-x[0], -x[1]))
        best, hits, top = scored[0] if scored else (0, 0, None)
        # 「是」只认标题：标题里中 ≥2 个条件词、且占一半以上；只在小标题里中的交给人判
        matched = [a for a in arts if a["source"] != "网址" and len(own & a["title_stems"]) >= 2
                   and len(own & a["title_stems"]) / len(own) >= YES_SCORE]
        if matched:
            touched = "是"
        elif best >= MAYBE_SCORE or hits >= 1:
            touched = "待判"
        else:
            touched = "否"
        show = matched or [a for sc, n, a in scored[:2] if n]
        rows.append({
            "question_id": qid, "touched": touched, "score": f"{best:.2f}",
            "articles": " ".join(a["url"] for a in show[:5]),
            "basis": (f"题目自己的条件词 {len(own)} 个，最多一篇中 {hits} 个：" +
                      "；".join(f"「{a['title'][:70]}」" for a in show[:3]) if show
                      else f"题目自己的条件词 {len(own)} 个，没有文章写到"),
        })

    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "touched-draft.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, ["question_id", "touched", "score", "basis", "articles"])
        w.writeheader()
        w.writerows(rows)
    with (args.out / "articles.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, ["url", "published", "source", "fetch", "title", "headings"])
        w.writeheader()
        for a in arts:
            w.writerow({"url": a["url"], "published": a["published"], "source": a["source"], "fetch": a["fetch"],
                        "title": a["title"], "headings": " | ".join(a["headings"][:12])})
        for u, why in dropped:
            w.writerow({"url": u, "source": "不算", "fetch": why})
    c = Counter(r["touched"] for r in rows)
    print(f"文章 {len(arts)} 篇（剔除 {len(dropped)}；靠网址判的 {sum(a['source'] == '网址' for a in arts)}）；"
          f"题 {len(rows)}：是 {c['是']}、否 {c['否']}、待判 {c['待判']} → {args.out / 'touched-draft.csv'}")
    if c["待判"]:
        print("待判的题逐条读文章标题和小标题定成 是 / 否，另存 touched.csv 再跑回测")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
