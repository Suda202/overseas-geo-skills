"""页面计算引擎对账的离线回归（2026-12-10）。

`check_engine_parity.js` 要带 `facts` 的 report-data，旧 fixture 没有 facts，改 report-engine.js 时没法离线对账。
这里造一个两平台、三道题（含竞品对比题）、带引用的最小采集目录，跑真 build_report_data.py，再跑对账：
1. 对账必须通过（引擎与 Python 预算切片口径一致）；
2. 把某个切片的提及率改掉后对账必须失败——证明它真的在比数，不是空过。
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
BUILD = SKILL / "scripts" / "build_report_data.py"
PARITY = SKILL / "scripts" / "check_engine_parity.js"
DOMAIN_CACHE = SKILL.parent / "geo-metrics" / "assets" / "domain-categories.json"

QUESTIONS = [
    ("best matcha powder for lattes in the US", "拿铁抹茶粉", "拿铁抹茶", "discovery"),
    ("which ceremonial matcha brand is best for beginners", "入门礼仪级", "礼仪级抹茶", "discovery"),
    ("Acme Matcha vs Zen Leaf which is better", "对比", "礼仪级抹茶", "competitor"),
]
BODIES = {
    "chatgpt": [
        "Acme Matcha is a strong pick. Zen Leaf is cheaper but bitter. ([Acme][1]) ([Review][2])\n\n"
        "[1]: https://acme.com/latte \"Acme\"\n[2]: https://teareview.com/best \"Review\"",
        "Zen Leaf and Kiro Tea lead for beginners; Acme Matcha is pricey. ([Zen][1])\n\n"
        "[1]: https://zenleaf.com/ceremonial \"Zen\"",
        "Acme Matcha tastes smoother than Zen Leaf. ([Reddit][1])\n\n[1]: https://reddit.com/r/matcha/x \"Reddit\"",
    ],
    "gemini": [
        "Kiro Tea and Acme Matcha both work for lattes. ([Acme][1])\n\n[1]: https://acme.com/ \"Acme\"",
        "Look for a fine powder and a fresh harvest date. ([Blog][1])\n\n[1]: https://teareview.com/beginner \"Blog\"",
        "Zen Leaf has better value than Acme Matcha.",
    ],
}


def _build(tmp: Path) -> Path:
    with (tmp / "q.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["query", "question_zh", "topic", "diagnosis_intent", "tags"])
        for row in QUESTIONS:
            writer.writerow([*row, ""])
    for platform, bodies in BODIES.items():
        folder = tmp / "collect" / f"scraper.{platform}" / "US"
        folder.mkdir(parents=True)
        for index, ((query, *_), body) in enumerate(zip(QUESTIONS, bodies), 1):
            payload = {"status": "success", "task_result": {"prompt": query, "result_text": body}}
            (folder / f"{index:04d}.json").write_text(json.dumps(payload), encoding="utf-8")
    # 额外一轮只提竞品：模型样本量不同，能检出先合池再计算。
    extra = tmp / "collect/scraper.gemini/US/0003-r2.json"
    extra.write_text(json.dumps({"status": "success", "task_result": {
        "prompt": QUESTIONS[2][0], "result_text": "Zen Leaf is the better option."
    }}), encoding="utf-8")
    case = {"品牌": "Acme Matcha", "官方域名": "acme.com", "竞品 1": "Zen Leaf",
            "竞品 1 官网域名": "zenleaf.com", "品类": "matcha powder"}
    (tmp / "case.json").write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    lexicon = {"brands": [{"name": "Kiro Tea", "aliases": ["Kiro Tea"], "type": "brand"}]}
    (tmp / "lex.json").write_text(json.dumps(lexicon), encoding="utf-8")
    out = tmp / "report-data.json"
    result = subprocess.run(
        [sys.executable, str(BUILD), "--collect", str(tmp / "collect"), "--questions", str(tmp / "q.csv"),
         "--case", str(tmp / "case.json"), "--lexicon", str(tmp / "lex.json"),
         "--domain-cache", str(DOMAIN_CACHE), "--allow-unjudged-domains", "离线回归样本", "--out", str(out)],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stdout[-1500:] + result.stderr[-1500:]
    return out


def _parity(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["node", str(PARITY), str(path)], capture_output=True, text=True)


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node")
def test_engine_parity_on_built_sample(tmp_path):
    data_path = _build(tmp_path)
    data = json.loads(data_path.read_text(encoding="utf-8"))
    assert data.get("facts"), "build_report_data 应产出 facts"
    assert len(data["slices"]) >= 10, f"切片太少，覆盖不到平台 × 主题 × 意图：{len(data['slices'])}"

    # ChatGPT 3/3 + Gemini 2/3 等权；声量则按品牌提及次数 3/7、2/5。
    full = data["slices"]["||"]
    assert full["kpis"]["mention_rate"] == "83.3%"
    assert full["kpis"]["share_of_voice"] == "41.4%"
    assert full["kpis"]["official_share"] == "37.5%"
    assert full["sources"]["official_share"] == "37.5%"
    by_question = {row["qid"]: row for row in full["records"]}
    assert by_question[2]["share"] == "33.3%"
    assert by_question[3]["mention_rate"] == "75.0%"
    gemini = data["slices"]["|Gemini|"]
    gemini_rows = {row["qid"]: row for row in gemini["records"]}
    assert gemini_rows[2]["mention_rate"] == "—"
    assert gemini_rows[2]["share"] == "—"

    result = _parity(data_path)
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    # 变异：改一个平台切片的目标品牌提及率，对账必须报出来
    key = next(k for k in data["slices"] if k.split("|")[1])
    kpis = data["slices"][key]["kpis"]
    assert "mention_rate" in kpis, f"切片结构变了，更新本测试：{list(kpis)}"
    kpis["mention_rate"] = "12.3%" if kpis["mention_rate"] != "12.3%" else "45.6%"
    mutated = tmp_path / "mutated.json"
    mutated.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert _parity(mutated).returncode == 1, "改了切片数字，对账却没报不一致"
