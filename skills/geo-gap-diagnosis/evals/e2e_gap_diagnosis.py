#!/usr/bin/env python3
"""缺口诊断端到端校验（1.1.0，2026-11-17）。不联网、不花钱。

用假品牌（Veyra / Lumo / Nexo）和一份自造采集目录，跑通四个脚本的完整链路：
  R  layer_readings：归题、去重、强制联网判定、官网进检索与被引、同名回答去重、无解题登记
  G  diagnose：门 0/1/2、已领先守住、断点 1/3/5/7、约束明显劣势转产品、点名题靠标注
  L  label_batches：prepare 出的批次与 Z-GAP、merge 的校验与退回、sample 抽检与一致率
  P  page_gap：页面缺口 / 答案缺口 / 抓取失败（用预置缓存，不真联网）
  D  端到端产物：diagnosis.csv / .json / .md 三份都在，结论写进 md
  F  facts_draft：本地假官网抓取、切段、逐字校验、冲突、确认表门禁、只用确认行（1.4.0）
  T  trace_errors：错误值在官网 / 第三方 / 别家 / 抓不到 / 哪都没有，接进事实行（1.4.0）
  A  article_touch：文章 URL → 补没补内容草稿（通用品类词、地区版本去重、复测后发布、非拉丁题面、待判拦截）
  B  backtest_difficulty：题号对不上、题面改过、点名题与已领先、补没补内容分组、显著性、台账（2026-11-30）

产物：reports/gap-diagnosis-e2e.md；临时目录跑完删除。

    python3 evals/e2e_gap_diagnosis.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
LAYER = SKILL / "scripts/layer_readings.py"
LABELS = SKILL / "scripts/label_batches.py"
PAGE = SKILL / "scripts/page_gap.py"
DIAG = SKILL / "scripts/diagnose.py"
DIFF = SKILL / "scripts/difficulty.py"
FACTS = SKILL / "scripts/facts_draft.py"
TRACE = SKILL / "scripts/trace_errors.py"
BACKTEST = SKILL / "scripts/backtest_difficulty.py"
ARTICLE = SKILL / "scripts/article_touch.py"
REPORT = SKILL / "reports/gap-diagnosis-e2e.md"

TARGET = "Veyra"
COMP_A, COMP_B = "Lumo", "Nexo"
THIRD = "reviewhub.example"
results: list[tuple[str, bool, str]] = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f" —— {detail[:300]}" if detail and not ok else ""))


def run(cmd, cwd=None):
    proc = subprocess.run([sys.executable, "-I", *map(str, cmd)], cwd=cwd, capture_output=True, text=True)
    return proc


# ------------------------------------------------------------------ 夹具

QUESTIONS = [
    {"question_id": "G-01", "topic_id": "t1", "topic": "portable solar chargers",
     "prompt_type": "Discovery", "priority": "高", "user_question": "best portable solar charger for camping"},
    {"question_id": "G-02", "topic_id": "t1", "topic": "portable solar chargers",
     "prompt_type": "Discovery", "priority": "高", "user_question": "best solar charger for backpacking"},
    {"question_id": "G-03", "topic_id": "t2", "topic": "brand reliability",
     "prompt_type": "Evaluation", "priority": "高", "user_question": "is Veyra solar charger reliable"},
    {"question_id": "G-04", "topic_id": "t1", "topic": "portable solar chargers",
     "prompt_type": "Discovery", "priority": "低", "user_question": "cheapest solar charger"},
    {"question_id": "G-05", "topic_id": "t1", "topic": "portable solar chargers",
     "prompt_type": "Discovery", "priority": "高", "user_question": "solar charger for RV trips"},
    {"question_id": "G-06", "topic_id": "t1", "topic": "portable solar chargers",
     "prompt_type": "Discovery", "priority": "高", "user_question": "best solar charger for van life"},
]

# 每题的正文与引用：8 条里 Q1 零提及、Q2 领先、Q6 低提及但官网常被引
BODIES = {
    "G-01": "For camping, reviewers usually point to Lumo and Nexo. Lumo folds flat; Nexo charges two devices.",
    "G-02": "Veyra is the top pick for backpacking. Lumo is a solid second option.",
    "G-03": "Veyra works outdoors, but buyers report it is not suitable for long trips.",
    "G-04": "For a cheap option, Lumo and Nexo are the usual suggestions.",
    "G-05": "Most guides recommend Lumo for RV trips.",
    "G-06": "Van lifers often choose Lumo. Nexo is occasionally mentioned; Veyra rarely comes up.",
}

ANSWER_SLUG = {qid: qid.lower().replace("-", "_") for qid in BODIES}


def write_bank(root: Path) -> Path:
    bank = {
        "config": {"brand_name": TARGET, "aliases": ["Veyra"], "official_domain": "veyra.com",
                   "competitors": [{"name": COMP_A, "domain": "lumo.com"}, {"name": COMP_B, "domain": "nexo.com"}],
                   "topics": [{"topic_id": "t1", "topic": "portable solar chargers", "priority": "高"},
                              {"topic_id": "t2", "topic": "brand reliability", "priority": "高"}]},
        "questions": QUESTIONS,
    }
    path = root / "bank.json"
    path.write_text(json.dumps(bank, ensure_ascii=False), encoding="utf-8")
    return path


def write_lexicon(root: Path) -> Path:
    lex = {"brands": [
        {"name": TARGET, "type": "target", "aliases": ["Veyra"], "domains": ["veyra.com"]},
        {"name": COMP_A, "type": "competitor", "aliases": ["Lumo"], "domains": ["lumo.com"]},
        {"name": COMP_B, "type": "competitor", "aliases": ["Nexo"], "domains": ["nexo.com"]},
    ]}
    path = root / "lexicon.json"
    path.write_text(json.dumps(lex, ensure_ascii=False), encoding="utf-8")
    return path


def citations_for(qid, runs):
    if qid in ("G-02",):
        return [{"url": "https://www.veyra.com/backpacking", "title": "Backpacking kit", "cited_count": runs},
                {"url": f"https://{THIRD}/guides", "title": "Guide", "cited_count": 0}]
    if qid == "G-06":
        return [{"url": "https://www.veyra.com/van", "title": "Van kit", "cited_count": runs},
                {"url": f"https://{THIRD}/van", "title": "Van guide", "cited_count": runs},
                {"url": f"https://{THIRD}/guides", "title": "Guide", "cited_count": runs}]
    if qid == "G-03":
        return [{"url": f"https://{THIRD}/guides", "title": "Guide", "cited_count": runs},
                {"url": f"https://{THIRD}/reviews", "title": "Reviews", "cited_count": runs}]
    return [{"url": f"https://{THIRD}/guides", "title": "Guide", "cited_count": runs}]


def retrieval_for(qid):
    if qid in ("G-01", "G-04"):
        return [f"https://{THIRD}/guides", "https://www.lumo.com/products"]
    if qid == "G-02":
        return ["https://www.veyra.com/backpacking"]
    if qid == "G-06":
        return ["https://www.veyra.com/van", f"https://{THIRD}/van"]
    if qid == "G-03":
        return ["https://www.veyra.com/about", f"https://{THIRD}/reviews"]
    return []


def write_collect(root: Path):
    run = root / "collect" / "run-1"
    counts = {"G-05": 2}  # 门 0：只有 2 条
    for q in QUESTIONS:
        text = q["user_question"]
        qid = q["question_id"]
        runs = counts.get(qid, 7)
        folder = run / "scraper.chatgpt" / "US"
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(1, runs + 1):
            # 每次运行正文略有不同，避免被当成重复回答去重
            body = BODIES[qid] + f" Sources checked on day {i}."
            if qid == "G-06" and i > 2:  # 只在 2/7 条里提到本品，留出提及缺口
                body = "Van lifers often choose Lumo. Nexo is occasionally mentioned." + f" Sources checked on day {i}."
            payload = {"status": "success", "task_result": {
                "prompt": text,
                "result_text": body,
                "content_references": citations_for(qid, 1),
                "search_result": [{"url": u} for u in retrieval_for(qid)],
            }}
            (folder / f"{qid.replace('-', '')}{i:02d}.json").write_text(json.dumps(payload), encoding="utf-8")
    # 同名回答写两遍 → DUPLICATE_ANSWER
    dup_dir = run / "scraper.chatgpt" / "US"
    dup = {"status": "success", "task_result": {
        "prompt": QUESTIONS[0]["user_question"], "result_text": BODIES["G-01"] + " Sources checked on day 1.",
        "content_references": citations_for("G-01", 1),
        "search_result": [{"url": u} for u in retrieval_for("G-01")]}}
    (dup_dir / "G0199.json").write_text(json.dumps(dup), encoding="utf-8")
    # 不在题库的题 → UNRESOLVED
    odd = {"status": "success", "task_result": {"prompt": "some prompt not in the bank",
                                               "result_text": "An unrelated answer about something else entirely."}}
    (dup_dir / "G0000.json").write_text(json.dumps(odd), encoding="utf-8")
    (run / "collect-manifest.json").write_text(json.dumps({
        "questions_file": "bank.json", "web_search": True, "platforms": ["chatgpt"]}), encoding="utf-8")
    return run


def readings(root: Path):
    write_collect(root)
    out = root / "readings"
    proc = run([LAYER, "--bank", root / "bank.json", "--collect", root / "collect",
                "--lexicon", root / "lexicon.json", "--out", out])
    data = json.loads((out / "readings.json").read_text(encoding="utf-8"))
    issues = json.loads((out / "issues.json").read_text(encoding="utf-8"))
    return proc, out, data, issues


def q_of(data, qid):
    return next(q for q in data["questions"] if q["question_id"] == qid)


# ------------------------------------------------------------------ 用例

def case_layer(root: Path):
    proc, out, data, issues = readings(root)
    check("R1 layer_readings 输出四份文件",
          (out / "readings.json").exists() and (out / "answers.jsonl").exists()
          and (out / "readings.csv").exists() and (out / "issues.json").exists(),
          proc.stdout + proc.stderr)
    q1 = q_of(data, "G-01")
    merged = q1["platforms"]["合并"]
    check("R2 Q1 零提及、领先竞品识别为 Lumo", merged["target_mention"][0] == 0 and merged["leader"] == COMP_A,
          json.dumps(merged["leader_mention"]))
    check("R3 ChatGPT 强制联网口径记「强制」", merged["grounded"].get("强制") == 7, str(merged["grounded"]))
    check("R4 Q1 官网未进检索（search_result 只有第三方和竞品）",
          merged["official_retrieved"][0] == 0, str(merged["official_retrieved"]))
    q2 = q_of(data, "G-02")
    m2 = q2["platforms"]["合并"]
    check("R5 Q2 官网进检索与被引都 100%", m2["official_retrieved"][0] == 1 and m2["official_cited"][0] == 1,
          f"{m2['official_retrieved']} {m2['official_cited']}")
    q5 = q_of(data, "G-05")
    check("R6 Q5 只有 2 条有效回答（门 0 的依据）", q5["platforms"]["合并"]["n"] == 2,
          str(q5["platforms"]["合并"]["n"]))
    codes = {i["code"] for i in issues}
    check("R7 重复回答与无解题都登记进 issues", "DUPLICATE_ANSWER" in codes and len(codes) >= 2, str(sorted(codes)))
    check("R8 有未解题时退出码 1", proc.returncode == 1, f"rc={proc.returncode}")


def case_gates(root: Path, rd: Path):
    proc = run([DIAG, "--readings", rd, "--out", root / "diag-gates"])
    rows = list(csv.DictReader((root / "diag-gates" / "diagnosis.csv").open(encoding="utf-8-sig")))
    by_q = {r["题号"]: r for r in rows}
    check("G1 低优先级过不了门 1 → 暂不做", by_q["G-04"]["过门情况"] == "门 1 未过"
          and by_q["G-04"]["决定"] == "暂不做", by_q["G-04"]["过门情况"])
    check("G2 有效回答不足过不了门 0 → 观察", by_q["G-05"]["过门情况"] == "门 0 未过"
          and by_q["G-05"]["决定"] == "观察", by_q["G-05"]["过门情况"])
    check("G3 已领先的题 → 守住", by_q["G-02"]["决定"] == "守住", by_q["G-02"]["决定"])
    check("G4 Q1 定位到断点 3（官网没进检索层）", by_q["G-01"]["断点"].startswith("3 "),
          by_q["G-01"]["断点"] + " / " + by_q["G-01"]["证据"])
    check("G5 断点 3 的载体是官网、负责方内容团队",
          by_q["G-01"]["载体"] == "官网" and by_q["G-01"]["负责方"] == "内容团队",
          f"{by_q['G-01']['载体']} {by_q['G-01']['负责方']}")
    check("G6 无标注、无页面缺口时 Q3 退回观察", by_q["G-03"]["决定"] == "观察"
          or by_q["G-03"]["过门情况"] == "点名题", by_q["G-03"]["决定"] + " / " + by_q["G-03"]["过门情况"])


def case_constraints(root: Path, rd: Path):
    cons = root / "constraints.json"
    cons.write_text(json.dumps({"G-01": {"relative": "明显劣势", "basis": "容量只有竞品一半"}}), encoding="utf-8")
    site = root / "site.json"
    site.write_text(json.dumps({"crawlability": "低", "source": "官网诊断报告 2026-11"}), encoding="utf-8")
    proc = run([DIAG, "--readings", rd, "--constraints", cons, "--site-audit", site, "--out", root / "diag-cons"])
    rows = list(csv.DictReader((root / "diag-cons" / "diagnosis.csv").open(encoding="utf-8-sig")))
    by_q = {r["题号"]: r for r in rows}
    check("C1 主约束明显劣势过不了门 2 → 转产品", by_q["G-01"]["过门情况"] == "门 2 未过"
          and by_q["G-01"]["决定"] == "转产品", by_q["G-01"]["过门情况"])
    check("C2 其余题受站点可达性低影响改判断点 1", by_q["G-06"]["断点"].startswith("1 "), by_q["G-06"]["断点"])
    check("C3 断点 1 的负责方是官网技术", by_q["G-06"]["负责方"] == "官网技术", by_q["G-06"]["负责方"])


def prepare_and_merge(root: Path, rd: Path):
    out = root / "labels"
    proc = run([LABELS, "prepare", "--readings", rd, "--out", out])
    batches = sorted((out / "batches").glob("*.jsonl"))
    check("L1 prepare 产出批次文件与 auto-zgap", bool(batches) and (out / "auto-zgap.json").exists(),
          proc.stdout + proc.stderr)
    batch_rows = [json.loads(line) for b in batches for line in b.read_text(encoding="utf-8").splitlines() if line.strip()]
    q3_rows = [r for r in batch_rows if r.get("question_id") == "G-03"]
    check("L2 点名题 Q3 送模型标注，标注品牌含本品", bool(q3_rows) and TARGET in (q3_rows[0].get("label_brands") or []),
          json.dumps(q3_rows[:1])[:300])
    # 写回模型标注：合法一条 + 引文对不上一条 + 漏标一条 + Q-FIT 缺约束一条
    lab_dir = out / "labels"
    lab_dir.mkdir(parents=True, exist_ok=True)
    row = q3_rows[0]
    quote = "Veyra works outdoors"
    valid = [{"answer_id": r["answer_id"], "labels": {TARGET: {"code": "X-WARN", "quote": quote,
                                                              "reason": "只适合短途"}}} for r in q3_rows]
    bad_quote = {"answer_id": row["answer_id"], "labels": {TARGET: {"code": "X-WARN", "quote": "not in the text at all"}}}
    missing = {"answer_id": row["answer_id"], "labels": {}}
    no_constraint = {"answer_id": row["answer_id"], "labels": {TARGET: {"code": "Q-FIT", "quote": quote}}}
    (lab_dir / "m1.jsonl").write_text("\n".join(json.dumps(x) for x in valid + [bad_quote, missing, no_constraint]) + "\n",
                                      encoding="utf-8")
    proc = run([LABELS, "merge", "--readings", rd, "--out", out])
    labels = json.loads((out / "labels.json").read_text(encoding="utf-8"))
    rejected = [json.loads(line) for line in (out / "labels-rejected.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()]
    ok_label = (labels.get(row["answer_id"]) or {}).get(TARGET) or {}
    check("L3 引文逐字对上的标注被接受", ok_label.get("code") == "X-WARN", json.dumps(ok_label))
    check("L4 引文对不上、漏标、Q-FIT 缺约束都被退回", len(rejected) >= 3, f"rejected={len(rejected)}")
    check("L5 退回条目写了原因", all("reason" in r for r in rejected), json.dumps(rejected[:2])[:300])
    check("L6 merge 后 labels.json 带 _fact_errors 结构", "_fact_errors" in labels)
    return out


def case_labels(root: Path, rd: Path):
    out = prepare_and_merge(root, rd)
    proc = run([LABELS, "sample", "--out", out, "--n", "1"])
    csv_path = out / "sample-review.csv"
    check("L7 sample 产出人工抽检表", csv_path.exists(), proc.stdout + proc.stderr)
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8-sig"))) if csv_path.exists() else []
    check("L8 抽检表有 agree 列", rows and "agree" in rows[0], str(list(rows[0].keys()) if rows else []))
    if rows:
        rows[0]["agree"] = "Y"
        with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    proc = run([LABELS, "sample", "--out", out, "--score"])
    check("L9 --score 算出一致率", "一致率" in proc.stdout or "agreement" in proc.stdout.lower(), proc.stdout + proc.stderr)
    # 用这份标注跑诊断，验证第 7 断点
    proc = run([DIAG, "--readings", rd, "--labels", out / "labels.json", "--out", root / "diag-labels"])
    diag_rows = list(csv.DictReader((root / "diag-labels" / "diagnosis.csv").open(encoding="utf-8-sig")))
    q3 = next(r for r in diag_rows if r["题号"] == "G-03")
    check("L10 点名题有标注后定位到断点 7（被提及没被推荐）", q3["断点"].startswith("7 "),
          q3["断点"] + " / " + q3["证据"][:150])


def build_page_cache(pg_out: Path):
    cache = pg_out / "pages"
    cache.mkdir(parents=True, exist_ok=True)

    def seed(url, text, status="ok"):
        key = hashlib.sha1(url.encode()).hexdigest()
        (cache / f"{key}.txt").write_text(text, encoding="utf-8")
        (cache / f"{key}.status").write_text(status, encoding="utf-8")

    seed(f"https://{THIRD}/guides",
         "<html><body><h1>Portable solar charger guide</h1><p>Our picks: Lumo and Nexo. "
         "Lumo folds flat and Nexo charges two devices at once. Runners-up included several brands.</p></body></html>")
    seed(f"https://{THIRD}/van",
         "<html><body><h1>Van life chargers</h1><p>Veyra makes a compact kit. Lumo and Nexo are also "
         "popular picks among van lifers, with Lumo winning most comparisons.</p></body></html>")
    seed(f"https://{THIRD}/reviews", "<html><body>Access denied</body></html>", status="http_403")


def case_pages(root: Path, rd: Path):
    pg = root / "pagegap"
    build_page_cache(pg)
    proc = run([PAGE, "--readings", rd, "--out", pg])
    data = json.loads((pg / "page_gap.json").read_text(encoding="utf-8"))
    pages = data["pages"]
    rows = list(csv.DictReader((pg / "page_gap.csv").open(encoding="utf-8-sig")))
    check("P1 page_gap 输出 json 与 csv", (pg / "page_gap.json").exists() and (pg / "page_gap.csv").exists(),
          proc.stdout + proc.stderr)
    check("P2 没提本品、提了两家竞品的页面判页面缺口",
          any(r["gap"] == "页面缺口" and "/guides" in r["url"] for r in rows),
          json.dumps([{k: r[k] for k in ("url", "gap")} for r in rows])[:300])
    check("P3 提到本品但引用它的回答没提 → 答案缺口",
          any(r["gap"] == "答案缺口" and r["url"].endswith("/van") for r in rows),
          json.dumps([{k: r[k] for k in ("url", "gap")} for r in rows])[:300])
    check("P4 403 页面记抓取失败、不猜",
          any(str(r.get("fetch")) == "http_403" and r["gap"] == "未知" for r in rows),
          json.dumps([{k: r.get(k) for k in ("url", "fetch", "gap")} for r in rows])[:300])
    # 页面缺口接进诊断 → 断点 5
    proc = run([DIAG, "--readings", rd, "--pagegap", pg, "--out", root / "diag-pages"])
    rows = list(csv.DictReader((root / "diag-pages" / "diagnosis.csv").open(encoding="utf-8-sig")))
    q6 = next(r for r in rows if r["题号"] == "G-06")
    check("P5 官网已在检索层时，页面缺口接进诊断判断点 5", q6["断点"].startswith("5 "),
          q6["断点"] + " / " + q6["证据"][:150])


def case_outputs(root: Path, rd: Path):
    out = root / "diag-final"
    proc = run([DIAG, "--readings", rd, "--labels", root / "labels" / "labels.json",
                "--pagegap", root / "pagegap", "--out", out])
    check("D1 三份产物都在", all((out / f).exists() for f in ("diagnosis.csv", "diagnosis.json", "diagnosis.md")),
          proc.stdout + proc.stderr)
    md = (out / "diagnosis.md").read_text(encoding="utf-8")
    check("D2 md 里写断点与决定", "断点" in md and "决定" in md, md[:200])
    payload = json.loads((out / "diagnosis.json").read_text(encoding="utf-8"))
    check("D3 json 带每题行与元信息", "rows" in payload and "meta" in payload, str(list(payload)[:5]))
    check("D4 退出码 0", proc.returncode == 0, f"rc={proc.returncode}")


def case_difficulty(root: Path, rd: Path):
    """竞争难度与优化难度（2026-11-30 第四版）：竞争难度与客户无关；优化难度 = 障碍 → 品牌认知基础；回答少照判。"""
    ch = root / "changeability.csv"
    with ch.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["question_id", "suggested", "step", "reason", "top_competitor_pages"])
        w.writeheader()
        w.writerow({"question_id": "G-04", "suggested": "低", "step": "第三方主导",
                    "reason": "只有 0% 的有引用回答引了厂商官网", "top_competitor_pages": ""})
        w.writerow({"question_id": "G-01", "suggested": "高", "step": "官网差距",
                    "reason": "Lumo 官网在 100% 的有引用回答里被引，本品官网 0%",
                    "top_competitor_pages": "https://lumo.example/camping"})
        w.writerow({"question_id": "G-06", "suggested": "", "step": "引用样本不足",
                    "reason": "有引用的回答只有 1 条", "top_competitor_pages": ""})
    out = root / "difficulty"
    proc = run([DIFF, "--readings", rd, "--changeability", ch, "--out", out])
    check("K1 四份产物都在、退出码 0", proc.returncode == 0 and all(
        (out / f).exists() for f in ("prompts.csv", "topics.csv", "difficulty.md", "difficulty.json")),
          proc.stdout + proc.stderr)
    data = json.loads((out / "difficulty.json").read_text(encoding="utf-8"))
    by_q = {r["question_id"]: r for r in data["prompts"]}
    g1, g2, g3, g4, g5, g6 = (by_q[f"G-0{i}"] for i in range(1, 7))
    check("K2 两家竞品每次都在、每答只列 2 家 → 竞争难度高（与客户无关）",
          g1["竞争难度"] == "高" and "前三品牌" in g1["竞争依据"], f"{g1['竞争难度']} / {g1['竞争依据']}")
    check("K3 无障碍、本题没出现但同主题别的题出现过 → 优化难度中，依据给竞品参照页",
          g1["优化难度"] == "中" and "认知基础弱" in g1["优化依据"] and "lumo.example/camping" in g1["优化依据"],
          f"{g1['优化难度']} / {g1['优化依据']}")
    check("K4 本品是提及最多的品牌 → 现状记已领先，认知基础有 → 优化难度低，不进可先做",
          g2["现状"] == "已领先" and g2["优化难度"] == "低" and g2["认知基础"] == "有", f"{g2['现状']} / {g2['优化难度']}")
    check("K5 点名题 → 不适用", g3["优化难度"] == "不适用", str(g3))
    check("K6 第三方主导 → 优化难度高并写出原因", g4["优化难度"] == "高" and "第三方主导" in g4["优化依据"],
          g4["优化依据"])
    check("K7 有效回答不到 7 条 → 照判、标预判", g5["预判"] == "预判" and g5["优化难度"] in ("高", "中", "低"),
          f"{g5.get('n')} / {g5['优化难度']}")
    check("K8 引用太少 → 跳过第三方主导；本题出现过 → 优化难度低并写明没判第三方主导",
          g6["优化难度"] == "低" and "引用太少" in g6["优化依据"] and g6["现状"] == "已出现",
          f"{g6['现状']} / {g6['优化依据']}")
    text = json.dumps(data, ensure_ascii=False)
    check("K9 不再输出已达标、轮换位；点名题竞争难度不适用",
          all(w not in text for w in ("已达标", "轮换位")) and g3["竞争难度"] == "不适用",
          "、".join(w for w in ("已达标", "轮换位") if w in text) or g3["竞争难度"])
    t1 = next(t for t in data["topics"] if t["topic"] == "portable solar chargers")
    check("K10 主题：Lumo 每道题都在、份额领先 → 单一主导（只作依据）",
          t1["竞争格局"] == "单一主导" and "Lumo" in t1["竞争依据"], f"{t1['竞争格局']} / {t1['竞争依据']}")
    check("K11 主题竞争难度、优化难度都取多数档并写分布与现状",
          t1["竞争难度"] in ("高", "中", "低") and t1["优化难度"] in ("高", "中", "低") and bool(t1["竞争难度分布"])
          and bool(t1["优化难度分布"]) and bool(t1["现状"]),
          f"{t1['竞争难度']} / {t1['优化难度']} / {t1['优化难度分布']} / {t1['现状']}")
    check("K12 可先做的题 = 优化难度低在前、中在后，不含已领先和判高", t1["可先做的题"].startswith("G-06")
          and "G-01" in t1["可先做的题"] and "G-02" not in t1["可先做的题"] and "G-04" not in t1["可先做的题"],
          t1["可先做的题"])
    # 每题只剩 1 次回答：照判，不因次数少而不判（Suda 2026-11-30）
    one = root / "readings-one"
    one.mkdir(exist_ok=True)
    (one / "readings.json").write_text((rd / "readings.json").read_text(encoding="utf-8"), encoding="utf-8")
    seen, keep = set(), []
    for line in (rd / "answers.jsonl").read_text(encoding="utf-8").splitlines():
        qid = json.loads(line)["question_id"]
        if qid not in seen:
            seen.add(qid)
            keep.append(line)
    (one / "answers.jsonl").write_text("\n".join(keep) + "\n", encoding="utf-8")
    out1 = root / "difficulty-one"
    run([DIFF, "--readings", one, "--out", out1])
    d1 = json.loads((out1 / "difficulty.json").read_text(encoding="utf-8"))
    g1 = next(r for r in d1["prompts"] if r["question_id"] == "G-01")
    check("K13 每题只有 1 次回答 → 照判、标预判；没给障碍读数时依据写明；竞争难度只按集中度、不判高",
          g1["优化难度"] in ("高", "中", "低") and g1["预判"] == "预判" and "没给只改官网的障碍读数" in g1["优化依据"]
          and g1["竞争难度"] != "高" and "稳定性没算" in g1["竞争依据"],
          f"{g1['优化难度']} / {g1['优化依据']}")
    # 回答里基本不出现同类品牌 → 品类错位判高
    nb = root / "readings-nobrand"
    nb.mkdir(exist_ok=True)
    (nb / "readings.json").write_text((rd / "readings.json").read_text(encoding="utf-8"), encoding="utf-8")
    lines = []
    for line in (rd / "answers.jsonl").read_text(encoding="utf-8").splitlines():
        a = json.loads(line)
        if a["question_id"] == "G-01":
            a["brands"] = []
        lines.append(json.dumps(a, ensure_ascii=False))
    (nb / "answers.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    run([DIFF, "--readings", nb, "--out", root / "difficulty-nobrand"])
    dn = json.loads((root / "difficulty-nobrand" / "difficulty.json").read_text(encoding="utf-8"))
    g1 = next(r for r in dn["prompts"] if r["question_id"] == "G-01")
    check("K14 回答基本不推荐同类品牌 → 品类错位，判高（不再不判）",
          g1["优化难度"] == "高" and "品类错位" in g1["优化依据"], f"{g1['优化难度']} / {g1['优化依据']}")
    nc = root / "readings-nocog"
    nc.mkdir(exist_ok=True)
    (nc / "readings.json").write_text((rd / "readings.json").read_text(encoding="utf-8"), encoding="utf-8")
    lines = []
    for line in (rd / "answers.jsonl").read_text(encoding="utf-8").splitlines():
        a = json.loads(line)
        a["brands"] = [b for b in a["brands"] if b != "Veyra"]
        a["official_cited"] = False
        lines.append(json.dumps(a, ensure_ascii=False))
    (nc / "answers.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    run([DIFF, "--readings", nc, "--out", root / "difficulty-nocog"])
    dc = json.loads((root / "difficulty-nocog" / "difficulty.json").read_text(encoding="utf-8"))
    g1 = next(r for r in dc["prompts"] if r["question_id"] == "G-01")
    check("K15 本题、同主题都没提到本品，官网也没被引 → 认知基础无，优化难度高",
          g1["优化难度"] == "高" and g1["认知基础"] == "无", f"{g1['优化难度']} / {g1['优化依据']}")



def case_article_touch(root: Path):
    """文章对题：按 article_touch.py 开头列的出错方式各造一处，不联网（--no-fetch 用清单标题和网址）。"""
    at = root / "article"
    at.mkdir(exist_ok=True)
    prompts = [
        {"question_id": "P1", "question": "Which countertop water purifier brands work for renters who cannot modify the plumbing?", "优化难度": "中"},
        {"question_id": "P2", "question": "Which countertop water purifier brands have models shallow enough for a narrow kitchen counter?", "优化难度": "高"},
        {"question_id": "P3", "question": "Which countertop water purifier brands offer the best warranty and after-sales service?", "优化难度": "中"},
        {"question_id": "P4", "question": "Which countertop water purifier brands add minerals back into the filtered water?", "优化难度": "低"},
        {"question_id": "P5", "question": "เครื่องกรองน้ำยี่ห้อไหนดี", "优化难度": "中"},
        {"question_id": "P6", "question": "Is Veyra reliable?", "优化难度": "不适用"},
    ]
    (at / "difficulty.json").write_text(json.dumps({"prompts": prompts}, ensure_ascii=False), encoding="utf-8")
    with (at / "articles.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["url", "published", "title"])
        w.writerow(["https://veyra.example/en-sg/blogs/news/renters-plumbing", "2026-10-01",
                    "Countertop Water Purifiers for Renters Who Can't Modify the Plumbing"])
        w.writerow(["https://veyra.example/en-hk/blogs/news/renters-plumbing", "2026-10-01",
                    "Countertop Water Purifiers for Renters Who Can't Modify the Plumbing"])
        w.writerow(["https://veyra.example/blogs/news/shallow-purifier-narrow-counter", "2026-10-02", ""])
        w.writerow(["https://veyra.example/blogs/news/mineral-water-guide", "2026-12-01",
                    "Minerals Added Back Into Filtered Water"])
    run([ARTICLE, "--articles", at / "articles.csv", "--baseline", at, "--out", at / "out", "--retest-date", "2026-10-23",
         "--no-fetch"])
    rows = {r["question_id"]: r for r in csv.DictReader((at / "out" / "touched-draft.csv").open(encoding="utf-8-sig"))}
    arts = list(csv.DictReader((at / "out" / "articles.csv").open(encoding="utf-8-sig")))
    check("A1 标题写到条件 → 是；品类词不算条件", rows["P1"]["touched"] == "是" and rows["P3"]["touched"] == "否",
          f"P1={rows['P1']['touched']} P3={rows['P3']['touched']} / {rows['P1']['basis']}")
    check("A2 同一篇的地区版本去重、复测后才发的不算",
          sum(1 for a in arts if a["source"] == "不算") == 2 and rows["P4"]["touched"] == "否",
          "; ".join(f"{a['url']}:{a['fetch']}" for a in arts if a["source"] == "不算"))
    check("A3 只能靠网址判的文章最多给待判", rows["P2"]["touched"] == "待判", f"{rows['P2']['touched']} / {rows['P2']['basis']}")
    check("A4 非拉丁题面 → 待判并写原因；点名题不出", rows["P5"]["touched"] == "待判" and "拉丁" in rows["P5"]["basis"]
          and "P6" not in rows, rows["P5"]["basis"])
    # 草稿里有待判时 backtest 拒绝
    (at / "base").mkdir(exist_ok=True)
    (at / "base" / "difficulty.json").write_text(json.dumps({"prompts": [
        {"question_id": "P1", "question": "q", "优化难度": "低", "现状": "已出现", "detail": {"target_rate": 0.2, "n": 5}}]},
        ensure_ascii=False), encoding="utf-8")
    (at / "after.csv").write_text("question_id,answers,mentioned\nP1,5,3\n", encoding="utf-8")
    proc = run([BACKTEST, "--baseline", at / "base", "--after", at / "after.csv", "--touched", at / "out" / "touched-draft.csv",
                "--out", at / "bt"])
    check("A5 草稿还有待判 → backtest 停下并列题号", proc.returncode != 0 and "没定是 / 否" in (proc.stdout + proc.stderr),
          (proc.stdout + proc.stderr)[-200:])


def case_backtest(root: Path):
    """难度回测：按 backtest_difficulty.py 开头列的 8 种出错方式各造一处。"""
    bt = root / "backtest"
    bt.mkdir(exist_ok=True)
    prompts = []
    # 低档 6 道、高档 6 道、中档 3 道；1 道已领先；1 道点名题；1 道复测缺；1 道题面改过
    for i in range(6):
        prompts.append({"question_id": f"L{i}", "question": f"low {i}", "优化难度": "低", "竞争难度": "低", "现状": "已出现",
                        "认知基础": "有", "detail": {"target_rate": 0.2, "n": 5}})
        prompts.append({"question_id": f"H{i}", "question": f"high {i}", "优化难度": "高", "竞争难度": "高", "现状": "未出现",
                        "认知基础": "无", "detail": {"target_rate": 0.0, "n": 5}})
    for i in range(3):
        prompts.append({"question_id": f"M{i}", "question": f"mid {i}", "优化难度": "中", "竞争难度": "中", "现状": "未出现",
                        "认知基础": "弱", "detail": {"target_rate": 0.0, "n": 5}})
    prompts += [
        {"question_id": "TOP", "question": "top", "优化难度": "低", "竞争难度": "中", "现状": "已领先", "detail": {"target_rate": 1.0, "n": 5}},
        {"question_id": "NAMED", "question": "is Veyra good", "优化难度": "不适用", "竞争难度": "不适用", "现状": "—", "detail": {}},
        {"question_id": "GONE", "question": "gone", "优化难度": "低", "竞争难度": "低", "现状": "已出现", "detail": {"target_rate": 0.2, "n": 5}},
        {"question_id": "EDIT", "question": "old wording", "优化难度": "高", "竞争难度": "高", "现状": "未出现", "detail": {"target_rate": 0.0, "n": 5}},
    ]
    (bt / "difficulty.json").write_text(json.dumps({"prompts": prompts}, ensure_ascii=False), encoding="utf-8")
    after = [("L%d" % i, 10, 6, "low %d" % i) for i in range(6)] + [("H%d" % i, 10, 0, "high %d" % i) for i in range(6)]
    after += [("M%d" % i, 10, 2, "mid %d" % i) for i in range(3)]
    after += [("TOP", 10, 9, "top"), ("NAMED", 10, 10, "is Veyra good"), ("EDIT", 10, 5, "new wording")]
    with (bt / "after.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["question_id", "answers", "mentioned", "question"])
        w.writerows(after)
    with (bt / "touched.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["question_id", "touched"])
        for i in range(6):
            w.writerow([f"L{i}", "是"])
            w.writerow([f"H{i}", "是"])
        for i in range(3):
            w.writerow([f"M{i}", "否"])
    ledger = bt / "ledger.csv"
    proc = run([BACKTEST, "--baseline", bt, "--after", bt / "after.csv", "--touched", bt / "touched.csv",
                "--out", bt / "out", "--client", "Veyra", "--note", "模型换过", "--ledger", ledger])
    data = json.loads((bt / "out" / "backtest.json").read_text(encoding="utf-8"))
    md = (bt / "out" / "backtest.md").read_text(encoding="utf-8")
    check("B1 退出码 0、三份产物都在", proc.returncode == 0 and all(
        (bt / "out" / f).exists() for f in ("backtest.md", "backtest.json", "rows.csv")), proc.stdout + proc.stderr)
    check("B2 复测缺的题、题面改过的题列出且剔除", data["missing_in_after"] == ["GONE"] and data["reworded"] == ["EDIT"],
          f"{data['missing_in_after']} / {data['reworded']}")
    check("B3 点名题不进、已领先单列不比", data["rows"] == 16 and data["leading"] == 1, f"rows={data['rows']} leading={data['leading']}")
    g = data["groups"]["补了内容"]["优化难度"]
    check("B4 按补没补内容分组，检验只看补了内容的一组", "补了内容" in data["groups"] and "没补内容" in data["groups"]
          and "中" not in g["levels"] and "← 检验难度看这一组" in md, str(list(g["levels"])))
    check("B5 低档 6/6 出现、高档 0/6 → 方向一致且显著（Fisher）", g["verdict"][0] == "方向一致（显著）"
          and "p=0.002" in g["verdict"][1], g["verdict"][1])
    check("B6 两期变化写进报告", "模型换过" in md, md[:200])
    run([BACKTEST, "--baseline", bt, "--after", bt / "after.csv", "--touched", bt / "touched.csv",
         "--out", bt / "out", "--client", "Veyra", "--ledger", ledger])
    check("B7 台账每题一行；同一客户重跑替换不重复", ledger.exists() and len(ledger.read_text(encoding="utf-8-sig").splitlines()) == 17,
          str(len(ledger.read_text(encoding="utf-8-sig").splitlines())) if ledger.exists() else "无台账")
    # 没给 touched：写明不能检验
    run([BACKTEST, "--baseline", bt, "--after", bt / "after.csv", "--out", bt / "out2"])
    md2 = (bt / "out2" / "backtest.md").read_text(encoding="utf-8")
    check("B8 没给补了哪些题 → 写明不能检验", "不能检验难度判得准不准" in md2, md2[:200])
    # 每档不到 5 道：样本不足
    small = [r for r in after if r[0] in ("L0", "L1", "H0", "H1", "M0")]
    with (bt / "after-small.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["question_id", "answers", "mentioned", "question"])
        w.writerows(small)
    proc = run([BACKTEST, "--baseline", bt, "--after", bt / "after-small.csv", "--out", bt / "out3"])
    check("B9 能对上的题不到基线可判题的一半 → 退出码 2", proc.returncode == 2, proc.stdout)

SITE_PAGES = {
    "/": "<html><body><h1>Veyra solar</h1><p>Veyra SolarPack 20 delivers 20 W of power.</p>"
         "<p>Contact us at support@veyra.example</p></body></html>",
    "/pages/about": "<html><body><h1>About Veyra</h1><p>Veyra was founded in 2019 in Austin, Texas.</p>"
                    "<p>Compared with Lumo Flex 40 W, our panel folds smaller.</p></body></html>",
    "/policies/terms": "<html><body><h2>Terms</h2><p>Mailing address: 30 Old Road, Sheridan, WY.</p>"
                       "<p>Veyra SolarPack 20 is priced at $129.99.</p></body></html>",
    "/pages/locked": None,  # 403：官网没抓全
    "/products/minipack-10": "<html><body><h1>Veyra MiniPack 10</h1><p>Price: $89.99</p></body></html>",
    "/products/solarpack-20": "<html><body><h1>Veyra SolarPack 20</h1><p>Price: $149.99</p>"
                              "<p>Weight 1.2 kg. Warranty 2 years.</p></body></html>",
}


def serve_site():
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/pages/locked":
                self.send_response(403)
                self.end_headers()
                return
            body = SITE_PAGES.get(self.path)
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            data = (body + "<p>" + "Filler text for length. " * 12 + "</p>").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def case_facts(root: Path):
    """事实表：抓取 → 切段 → 逐字校验 → 冲突 → 确认表没填完拒绝 → 只用确认行生成。"""
    srv, base = serve_site()
    out = root / "facts-draft"
    try:
        proc = run([FACTS, "crawl", "--out", out, "--delay", "0", "--no-proxy",
                    *sum((["--url", base + p] for p in SITE_PAGES), []),
                    "--url", base + "/missing"])
    finally:
        srv.shutdown()
    idx = json.loads((out / "pages.json").read_text(encoding="utf-8"))
    check("F1 抓到 5 页、404 和 403 记失败不补", sum(v["status"] == "ok" for v in idx.values()) == 5
          and idx[base + "/missing"]["status"] == "http_404" and idx[base + "/pages/locked"]["status"] == "http_403",
          proc.stdout + proc.stderr)
    terms = (out / "pages" / idx[base + "/policies/terms"]["file"]).read_text(encoding="utf-8")
    check("F2 正文按块保留换行（页脚和条款段不被吞）", "Sheridan, WY" in terms and "\n" in terms, terms[:200])
    proc = run([FACTS, "prepare", "--out", out, "--brand", TARGET, "--chunk-chars", "200"])
    chunks = [json.loads(l) for b in sorted((out / "batches").glob("*.jsonl"))
              for l in b.read_text(encoding="utf-8").splitlines() if l.strip()]
    check("F3 长页面切成多段、不截断", len(chunks) > 4 and all(len(c["text"]) <= 200 for c in chunks),
          f"{len(chunks)} 段 / {proc.stdout}")
    def chunk_with(url_tail, needle):
        return next(c for c in chunks if c["url"].endswith(url_tail) and needle in c["text"])
    c_prod = chunk_with("/products/solarpack-20", "$149.99")
    c_terms = chunk_with("/policies/terms", "$129.99")
    c_about = chunk_with("/pages/about", "founded")
    extracted = [
        {"chunk_id": c_prod["chunk_id"], "facts": [
            {"subject": "Veyra SolarPack 20", "attribute": "price", "value": "$149.99", "quote": "Price: $149.99",
             "volatile": True},
            {"subject": "Veyra SolarPack 20", "attribute": "weight", "value": "1.2 kg", "quote": "Weight 1.2 kg.",
             "volatile": False},
            {"subject": "Veyra SolarPack 20", "attribute": "warranty", "value": "3 years",
             "quote": "Warranty 3 years."}]},  # 改写原文 → 退回
        {"chunk_id": c_terms["chunk_id"], "facts": [
            {"subject": "Veyra SolarPack 20", "attribute": "price", "value": "$129.99",
             "quote": "Veyra SolarPack 20 is priced at $129.99.", "volatile": True}]},
        {"chunk_id": c_about["chunk_id"], "facts": [
            {"subject": "Veyra", "attribute": "founded", "value": "2019",
             "quote": "Veyra was founded in 2019 in Austin, Texas."},
            {"subject": "Veyra", "attribute": "founded", "value": "2018",
             "quote": "Veyra was founded in 2019 in Austin, Texas."}]},  # 值不在原文 → 退回
    ]
    (out / "extracted").mkdir(exist_ok=True)
    (out / "extracted" / "e1.jsonl").write_text("\n".join(json.dumps(x) for x in extracted) + "\n", encoding="utf-8")
    proc = run([FACTS, "merge", "--out", out])
    rows = list(csv.DictReader((out / "facts-draft.csv").open(encoding="utf-8-sig")))
    rejected = [json.loads(l) for l in (out / "facts-rejected.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    reasons = " ".join(r["reason"] for r in rejected)
    check("F4 原文逐字对不上、值不在原文里都退回", len(rejected) == 2 and "逐字" in reasons and "值不在原文" in reasons,
          reasons)
    prices = [r for r in rows if r["属性"] == "price"]
    check("F5 同一型号两个价格标冲突、可变标是", len(prices) == 2 and all(r["冲突"] for r in prices)
          and all(r["可变"] == "是" for r in prices), json.dumps(prices, ensure_ascii=False)[:300])
    facts_md = root / "facts.md"
    proc = run([FACTS, "finalize", "--out", out, "--facts", facts_md])
    check("F6 确认列没填完拒绝生成 facts.md", proc.returncode == 2 and not facts_md.exists(), proc.stderr[:200])
    for r in rows:
        r["确认"] = "删" if r["值"] == "$129.99" else "通过"
    rows.append({c: "" for c in rows[0]} | {"对象": "Veyra", "属性": "headquarters address",
                                            "值": "Austin, Texas", "确认": "新增", "备注": "品牌方邮件 11-23"})
    with (out / "facts-draft.csv").open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.DictWriter(h, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    proc = run([FACTS, "finalize", "--out", out, "--facts", facts_md])
    md = facts_md.read_text(encoding="utf-8") if facts_md.exists() else ""
    check("F7 只用确认行生成：删掉的不在、新增的在、带 F 编号",
          proc.returncode == 0 and "$129.99" not in md and "Austin, Texas" in md and "F-01" in md, proc.stdout + md[:300])
    proc = run([FACTS, "finalize", "--out", out, "--facts", facts_md])
    check("F8 已有 facts.md 不覆盖", proc.returncode == 2, proc.stderr[:200])
    return out


def case_trace(root: Path, rd: Path, site_out: Path):
    """错误溯源：官网自相矛盾 / 第三方 / 混淆别家 / 未知 / 未找到，并接进 diagnose 的事实行。"""
    answers = [json.loads(l) for l in (rd / "answers.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    pick = answers[:5]
    pg = root / "pagegap-trace"
    (pg / "pages").mkdir(parents=True, exist_ok=True)
    third_ok, third_bad = "https://blog.example/review", "https://blocked.example/x"

    def seed(url, text, status="ok"):
        k = hashlib.sha1(url.encode()).hexdigest()
        (pg / "pages" / f"{k}.txt").write_text(text, encoding="utf-8")
        (pg / "pages" / f"{k}.status").write_text(status, encoding="utf-8")
    seed(third_ok, "Our review: the Veyra SolarPack 20 ships with Android 14 firmware and costs about $99.")
    seed(third_bad, "", "http_403")
    for a in pick:
        a["third_cited_urls"] = [third_ok]
    pick[3]["third_cited_urls"] = [third_bad]
    pick[4]["third_cited_urls"] = []
    rd2 = root / "readings-trace"
    shutil.copytree(rd, rd2)
    ids = {a["answer_id"] for a in pick}
    (rd2 / "answers.jsonl").write_text("\n".join(json.dumps(next((p for p in pick if p["answer_id"] == a["answer_id"]), a))
                                                 for a in answers) + "\n", encoding="utf-8")
    fe = lambda a, quote, **kw: dict({"brand": TARGET, "quote": quote, "correct": "$149.99", "basis": "F-01",
                                      "answer_id": a["answer_id"], "question_id": a["question_id"],
                                      "platform": a["platform"]}, **kw)
    errors = [fe(pick[0], "It costs $129.99."),                                   # 官网条款页
              fe(pick[1], "Price around $99", wrong_value="$99"),                  # 第三方
              fe(pick[2], "Zyppy kit priced $80", error_type="other_entity"),      # 混淆别家
              fe(pick[3], "costs $111.11"),                                        # 被引页 403 → 未知
              fe(pick[4], "costs $222.22")]                                        # 无被引 → 未找到出处
    errors += [fe(pick[0], "It costs $149.99 with 1.2 kg weight", basis="F-09", correct="$139.99"),  # 混淆：别条事实的值
               fe(pick[4], "Priced at $129.99, 20 W output and 1080p video"),  # 只追同类值（价格）
               fe(pick[1], "SolarPack 20 sells for $89.99", basis="F-02")]   # 官网别的产品的价
    labels = {"_fact_errors": errors}
    lp = root / "labels-trace.json"
    lp.write_text(json.dumps(labels), encoding="utf-8")
    out = root / "trace"
    proc = run([TRACE, "--readings", rd2, "--labels", lp, "--site-pages", site_out, "--pagegap", pg,
                "--facts", root / "facts.md", "--out", out, "--no-fetch"])
    rows = json.loads((out / "trace.json").read_text(encoding="utf-8")) if (out / "trace.json").exists() else []
    causes = [r["cause"] for r in rows]
    check("T1 八条错误都有出处结论", len(rows) == 8, proc.stdout + proc.stderr)
    if len(rows) == 8:
        check("T2 错误价在官网条款页 → 官网自相矛盾，出处指向条款页",
              causes[0] == "官网自相矛盾" and any("/policies/terms" in u for u in rows[0]["official_sources"]),
              json.dumps(rows[0], ensure_ascii=False)[:300])
        check("T3 只在被引第三方页 → 第三方页面，附片段", causes[1] == "第三方页面" and rows[1]["snippets"].get(third_ok),
              json.dumps(rows[1], ensure_ascii=False)[:300])
        check("T4 标了 other_entity → 混淆别家", causes[2] == "混淆别家", causes[2])
        check("T5 被引页抓不到 → 未知，不当成没写", causes[3] == "未知" and rows[3]["unfetched_cited"] == [third_bad],
              json.dumps(rows[3], ensure_ascii=False)[:300])
        check("T6 哪里都没有，但官网有页面没抓到（403；404 不算）→ 未知，不判未找到", causes[4] == "未知"
              and rows[4]["site_pages_failed"] >= 1, json.dumps(rows[4], ensure_ascii=False)[:300])
        check("T7 旧标注没有 wrong_value 时从 quote 抽出价格", rows[0]["wrong_values"] == "$129.99", rows[0]["wrong_values"])
        check("T10 错误值是事实表另一条的值 → 混淆型号，指出是哪条",
              causes[5] == "混淆型号" and rows[5]["same_value_facts"], json.dumps(rows[5], ensure_ascii=False)[:300])
        check("T11 正确事实是价格时只追价格，不追原句里顺带的 1080p / 20 W",
              rows[6]["wrong_values"] == "$129.99", rows[6]["wrong_values"])
        check("T12 错误值是官网另一个产品页上的值（片段里没有被判错的型号）→ 混淆型号，不判官网自相矛盾",
              causes[7] == "混淆型号" and rows[7]["value_on_other_product"], json.dumps(rows[7], ensure_ascii=False)[:300])
    proc = run([DIAG, "--readings", rd2, "--labels", lp, "--trace", out, "--out", root / "diag-trace"])
    drows = list(csv.DictReader((root / "diag-trace" / "diagnosis.csv").open(encoding="utf-8-sig")))
    fact = next((r for r in drows if r["对象"] == "事实：F-01"), {})
    check("T8 诊断事实行写出处分布、载体按出处定、附官网出处页",
          "官网自相矛盾" in fact.get("主原因（假设）", "") and fact.get("载体") in ("官网", "第三方页面", "待定")
          and "/policies/terms" in fact.get("证据", ""), json.dumps(fact, ensure_ascii=False)[:400])
    md = (root / "diag-trace" / "diagnosis.md").read_text(encoding="utf-8")
    check("T9 md 注明已溯源", "已溯源" in md, md[:300])


def main() -> int:
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="gap-e2e-"))
    try:
        write_bank(tmp)
        write_lexicon(tmp)
        case_layer(tmp)
        proc, rd, _data, _issues = readings(tmp)
        case_gates(tmp, rd)
        case_constraints(tmp, rd)
        case_labels(tmp, rd)
        case_pages(tmp, rd)
        case_outputs(tmp, rd)
        case_difficulty(tmp, rd)
        case_backtest(tmp)
        case_article_touch(tmp)
        site_out = case_facts(tmp)
        case_trace(tmp, rd, site_out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    lines = [f"# 缺口诊断 e2e（{datetime.now():%Y-%m-%d %H:%M}）", "",
             f"{passed}/{total} 通过", "", "| 用例 | 结果 | 说明 |", "|---|---|---|"]
    for name, ok, detail in results:
        lines.append(f"| {name} | {'通过' if ok else '**失败**'} | {detail.replace('|', '\\|')[:200]} |")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{passed}/{total} 通过，报告：{REPORT}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
