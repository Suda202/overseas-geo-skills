"""attach_difficulty.py：竞争难度与品牌无关、优化难度三档（障碍 → 认知基础）；现状、竞争格局只作说明；对客不出内部用语。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "attach_difficulty.py"
INTERNAL = ("达标", "守住", "轮换位", "固定竞品", "可改变性", "same_category", "预判", "Jaccard", "集中度")


def _prompt(qid, text, comp, opt, code, status, **detail):
    base = {"slots": 3, "mean_slots": 3.2, "top3": 0.7, "jaccard": 0.8, "fixed": [], "named_any": 1.0,
            "target_rate": 0.0, "leader": "Lumo", "leader_rate": 0.8, "change_attr": "", "change_pages": ""}
    base.update(detail)
    base["opt_code"] = code
    base["status"] = status
    return {"question_id": qid, "question": text, "n": 7, "竞争难度": comp, "优化难度": opt, "预判": "", "detail": base}


def _run(tmp: Path, prompts, topics):
    report = {"meta": {"brand": "Veyra", "questions": [
        {"qid": i + 1, "en": p["question"], "topic": "露营充电"} for i, p in enumerate(prompts)]}}
    (tmp / "r.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    (tmp / "d.json").write_text(json.dumps({"prompts": prompts, "topics": topics}, ensure_ascii=False), encoding="utf-8")
    subprocess.run([sys.executable, "-I", str(SCRIPT), "--report", str(tmp / "r.json"), "--difficulty",
                    str(tmp / "d.json"), "--out", str(tmp / "o.json")], check=True, capture_output=True)
    return json.loads((tmp / "o.json").read_text(encoding="utf-8"))["difficulty"]


def test_competition_and_optimization(tmp_path):
    prompts = [
        _prompt("Q1", "best camping solar charger", "高", "中", "weak", "未出现", fixed=["Lumo", "Nexo"],
                change_pages="https://lumo.example/camping"),
        _prompt("Q2", "solar charger for van life", "中", "低", "known", "已领先", target_rate=0.86, leader_rate=0.86),
        _prompt("Q3", "cheap solar charger", "低", "高", "third_party", "已出现", target_rate=0.29, jaccard=0.3),
        _prompt("Q4", "is Veyra reliable", "不适用", "不适用", "", ""),
        _prompt("Q5", "how to size a solar panel", "不判", "高", "category", "未出现", slots=0, mean_slots=0,
                named_any=0.05),
        _prompt("Q6", "foldable solar panel", "中", "低", "known", "已出现", target_rate=0.14),
        _prompt("Q7", "solar charger for hiking", "中", "高", "unknown", "未出现"),
    ]
    topics = [{"topic": "t1", "detail": {"pattern": "多家固定", "fixed": ["Lumo", "Nexo"],
                                          "question_ids": ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7"]}}]
    d = _run(tmp_path, prompts, topics)
    p = d["prompts"]
    assert "4" not in p, "点名题不评估"
    assert p["1"]["comp"] == "高" and "70%" in p["1"]["comp_text"] and "基本相同" in p["1"]["comp_text"], "竞争难度说人话"
    assert "Lumo 和 Nexo 几乎每次都在" in p["1"]["comp_text"], "中英混排留空格"
    assert p["1"]["opt"] == "中" and p["1"]["opt_reason"] == "AI 在相关问题里见过本品" and "lumo.example" in p["1"]["opt_text"]
    assert p["3"]["opt_reason"] == "AI 主要引用第三方网站" and "换得较多" in p["3"]["comp_text"]
    assert p["5"]["comp"] == "" and p["5"]["opt_reason"] == "AI 推荐的多是别的品类", "不点品牌：竞争不评估、优化判高"
    assert p["7"]["opt_reason"] == "AI 还不认识本品"
    assert "提及最多" in p["2"]["status_text"], "已领先只写进现状"
    t = d["topics"][0]
    assert t["topic"] == "露营充电"
    assert t["first"] == [6, 1], "建议先做：优化难度低在前、中在后，不含已领先"
    assert t["comp"] in ("高", "中", "低") and t["opt"] in ("高", "中", "低")
    assert t["pattern"] == "几家固定" and "Lumo 和 Nexo" in t["pattern_text"], "竞争格局标签和说明"
    text = json.dumps(d, ensure_ascii=False)
    for word in INTERNAL:
        assert word not in text, f"对客说法里出现了内部用语「{word}」"
