"""对比题胜率的端到端回归（2026-12-14）。

造最小采集目录（两平台、三道题，第 3 道是对比题），跑真脚本：build_report_data → geo-metrics
comparison_verdicts prepare / merge / metrics → attach_comparison → check_engine_parity → render_report。
防的失败方式：
1. 非对比题混进判读批次（批次里只能有对比题的回答）；
2. 判读里 winner 不是候选、quote 是编的，却被收下（merge 必须退回、退出码 1）；
3. 平局进了胜率分母（一胜一平：胜率 100%，含平局 50%）；
4. 页面引擎现算与 Python 切片不一致，或对账没在比胜率（改坏切片胜率后对账必须失败）；
5. 没有判读时报告仍出胜率面板，或有判读时不出。
需要 node；没装 node 时跳过。
"""

import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
METRICS = SKILL.parent / "geo-metrics" / "scripts" / "comparison_verdicts.py"
SCRIPTS = SKILL / "scripts"
DOMAIN_CACHE = SKILL.parent / "geo-metrics" / "assets" / "domain-categories.json"

QUESTIONS = [
    ("best matcha powder for lattes in the US", "拿铁抹茶粉", "拿铁抹茶", "discovery"),
    ("which ceremonial matcha brand is best for beginners", "入门礼仪级", "礼仪级抹茶", "discovery"),
    ("Acme Matcha or Zen Leaf: which would you recommend for lattes?", "对比", "礼仪级抹茶", "competitor"),
]
BODIES = {
    "chatgpt": ["Acme Matcha is a strong pick. Zen Leaf is cheaper.", "Zen Leaf and Kiro Tea lead for beginners.",
                "My recommendation: Acme Matcha. It tastes smoother than Zen Leaf in milk."],
    "gemini": ["Kiro Tea and Acme Matcha both work for lattes.", "Acme Matcha is beginner friendly.",
               "Pick Acme Matcha if you want smoothness; pick Zen Leaf if price matters."],
}


def run(*cmd):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True)


def build(tmp: Path) -> Path:
    with (tmp / "q.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["query", "question_zh", "topic", "diagnosis_intent", "tags"])
        for row in QUESTIONS:
            writer.writerow([*row, ""])
    for platform, bodies in BODIES.items():
        folder = tmp / "collect" / f"scraper.{platform}" / "US"
        folder.mkdir(parents=True)
        for index, ((query, *_), body) in enumerate(zip(QUESTIONS, bodies), 1):
            (folder / f"{index:04d}.json").write_text(json.dumps(
                {"status": "success", "task_result": {"prompt": query, "result_text": body}}), encoding="utf-8")
    (tmp / "case.json").write_text(json.dumps({"品牌": "Acme Matcha", "官方域名": "acme.com", "竞品 1": "Zen Leaf",
                                               "竞品 1 官网域名": "zenleaf.com", "品类": "matcha powder"},
                                              ensure_ascii=False), encoding="utf-8")
    (tmp / "lex.json").write_text(json.dumps({"brands": [
        {"name": "Acme Matcha", "aliases": ["Acme Matcha"], "type": "target"},
        {"name": "Zen Leaf", "aliases": ["Zen Leaf"], "type": "competitor"},
        {"name": "Kiro Tea", "aliases": ["Kiro Tea"], "type": "brand"}]}), encoding="utf-8")
    out = tmp / "report-data.json"
    result = run(sys.executable, SCRIPTS / "build_report_data.py", "--collect", tmp / "collect",
                 "--questions", tmp / "q.csv", "--case", tmp / "case.json", "--lexicon", tmp / "lex.json",
                 "--domain-cache", DOMAIN_CACHE, "--allow-unjudged-domains", "离线回归样本", "--out", out)
    assert result.returncode == 0, result.stdout[-1500:] + result.stderr[-1500:]
    return out


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node")
def test_win_rate_end_to_end(tmp_path):
    report = build(tmp_path)
    cmp_dir = tmp_path / "comparison"

    # 没接判读时不出面板
    html0 = tmp_path / "r0.html"
    assert run(sys.executable, SCRIPTS / "render_report.py", "--data", report, "--out", html0).returncode == 0
    assert 'id="comparison-panel"' not in html0.read_text(encoding="utf-8")

    r = run(sys.executable, METRICS, "prepare", "--bank", tmp_path / "q.csv", "--crawl-dir", tmp_path / "collect",
            "--lexicon", tmp_path / "lex.json", "--target", "Acme Matcha", "--out", cmp_dir)
    assert r.returncode == 0, r.stdout + r.stderr
    items = [json.loads(x) for p in sorted((cmp_dir / "comparison-batches").glob("*.jsonl"))
             for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert sorted(i["key"] for i in items) == ["US|chatgpt|0003|1", "US|gemini|0003|1"], items
    assert items[0]["candidates"] == ["Acme Matcha", "Zen Leaf"] and items[0]["opponent"] == "Zen Leaf"

    # 坏判读：winner 不在候选、quote 编造 → 退回
    vdir = cmp_dir / "comparison-verdicts"
    vdir.mkdir()
    (vdir / "batch-001.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"key": "US|chatgpt|0003|1", "winner": "Kiro Tea", "quote": "My recommendation: Acme Matcha."},
        {"key": "US|gemini|0003|1", "winner": "Acme Matcha", "quote": "Acme Matcha is the best overall"},
    ]), encoding="utf-8")
    r = run(sys.executable, METRICS, "merge", "--out", cmp_dir)
    assert r.returncode == 1 and "退回 2 条" in r.stdout, r.stdout

    # 好判读：一胜一平
    (vdir / "batch-001.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"key": "US|chatgpt|0003|1", "winner": "Acme Matcha", "quote": "My recommendation: Acme Matcha."},
        {"key": "US|gemini|0003|1", "winner": "tie", "quote": "", "reason": "按条件分情况，没有主推荐"},
    ]), encoding="utf-8")
    r = run(sys.executable, METRICS, "merge", "--out", cmp_dir)
    assert r.returncode == 0, r.stdout
    r = run(sys.executable, METRICS, "metrics", "--out", cmp_dir)
    assert "胜率 100.0%（去掉平局），含平局 50.0%" in r.stdout, r.stdout

    r = run(sys.executable, SCRIPTS / "attach_comparison.py", "--report", report,
            "--verdicts", cmp_dir / "comparison-verdicts.json", "--out", report)
    assert r.returncode == 0, r.stdout + r.stderr
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["slices"]["||"]["comparison"]["overall"] == {
        "wins": 1, "losses": 0, "ties": 1, "n": 2, "rate": "100.0%", "rate_with_ties": "50.0%"}
    assert data["slices"]["||拿铁抹茶"]["comparison"] is None
    assert data["details"]["US|ChatGPT|0003"]["comparison"]["outcome"] == "win"

    r = run("node", SCRIPTS / "check_engine_parity.js", report)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    key = next(k for k, v in data["slices"].items() if v.get("comparison") and k.split("|")[1])
    data["slices"][key]["comparison"]["overall"]["wins"] = 7
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run("node", SCRIPTS / "check_engine_parity.js", bad).returncode == 1, "改坏胜率，对账却没报"

    html1 = tmp_path / "r1.html"
    assert run(sys.executable, SCRIPTS / "render_report.py", "--data", report, "--out", html1).returncode == 0
    assert 'id="comparison-panel"' in html1.read_text(encoding="utf-8")
