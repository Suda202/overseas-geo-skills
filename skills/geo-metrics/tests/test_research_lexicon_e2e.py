"""词表调研端到端（2026-12-14）：prepare → 模型交结果 → merge 校验写回 → 复用不重查。

防的失败方式：
1. 目标品牌、别的品类品牌被列进待查（目标品牌只用品牌方给的）；
2. 没有依据网址的结果被收下；
3. 别名或域名抢了别的品牌的被收下，或冗余别名挡住调研完成；
4. 常用英文词别名没进 case_sensitive_aliases 就被收下；
5. 写回后再 prepare 仍列出已调研品牌（应复用）；新加的品牌没被列出；
6. 部分退回的品牌被标成已调研，补交退回项时被拒；
7. 写回的词表读不出来，或新别名不参与识别。
"""
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT = SCRIPTS / "research_lexicon.py"
sys.path.insert(0, str(SCRIPTS))
from geo_presales_core.lexicon import load_lexicon  # noqa: E402


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def rows(path: Path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_research_once_then_reuse(tmp_path):
    lex = tmp_path / "lexicon.json"
    lex.write_text(json.dumps({"brands": [
        {"name": "Acme", "aliases": ["Acme"], "domains": ["acme.com"], "type": "target"},
        {"name": "Zen Leaf", "aliases": ["Zen Leaf"], "domains": ["zenleaf.com"], "type": "competitor_configured"},
        {"name": "Kiro Tea", "aliases": ["Kiro Tea"], "domains": [], "type": "competitor_open"},
        {"name": "Navi Maps", "aliases": ["Navi Maps"], "domains": [], "type": "competitor_open", "same_category": False},
    ]}), encoding="utf-8")
    out = tmp_path / "work"
    assert run("check", "--lexicon", lex).returncode == 1
    assert run("prepare", "--lexicon", lex, "--out", out).returncode == 0
    todo = rows(out / "lexicon-research-todo.jsonl")
    assert [t["name"] for t in todo] == ["Zen Leaf", "Kiro Tea"]  # 配置竞品在前；目标、别的品类不查

    (out / "lexicon-research").mkdir()
    (out / "lexicon-research" / "batch-001.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"name": "Zen Leaf", "aliases": ["ZL Matcha", "Acme", "Zen Leaf Ceremonial", "Leaf"],
         "official_domains": ["https://www.zenleaf.co.uk/", "acme.com"],
         "evidence": ["https://zenleaf.com/about"]},
        {"name": "Kiro Tea", "aliases": ["Kiro"], "official_domains": ["kirotea.com"], "evidence": []},
    ]), encoding="utf-8")
    r = run("merge", "--lexicon", lex, "--out", out)
    assert r.returncode == 1, r.stdout
    reasons = {(x["name"], x["field"], json.dumps(x["value"])): x["reason"]
               for x in rows(out / "lexicon-research-rejected.jsonl")}
    assert "已归 Acme" in reasons[("Zen Leaf", "aliases", json.dumps("Acme"))]
    assert ("Zen Leaf", "aliases", json.dumps("Zen Leaf Ceremonial")) not in reasons
    assert "常用英文词" in reasons[("Zen Leaf", "aliases", json.dumps("Leaf"))]
    assert "已归 Acme" in reasons[("Zen Leaf", "official_domains", json.dumps("acme.com"))]
    assert "依据" in reasons[("Kiro Tea", "evidence", "[]")]
    data = json.loads(lex.read_text(encoding="utf-8"))
    zen = next(b for b in data["brands"] if b["name"] == "Zen Leaf")
    assert zen["aliases"] == ["Zen Leaf", "ZL Matcha"] and zen["domains"] == ["zenleaf.com", "zenleaf.co.uk"]
    assert not any(b.get("researched") for b in data["brands"] if b["name"] == "Kiro Tea")

    # 部分退回的品牌保留合格写回，但仍留在待查清单，补交退回项后才标记已调研
    assert "researched" not in zen
    assert run("check", "--lexicon", lex).returncode == 1
    (out / "lexicon-research" / "batch-001.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"name": "Zen Leaf", "aliases": ["Leaf"], "case_sensitive_aliases": ["Leaf"],
         "evidence": ["https://zenleaf.com/about"]},
        {"name": "Kiro Tea", "aliases": ["Kiro"], "case_sensitive_aliases": ["Kiro"],
         "official_domains": ["kirotea.com"], "evidence": ["https://kirotea.com/about"]},
    ]), encoding="utf-8")
    r = run("merge", "--lexicon", lex, "--out", out)
    assert r.returncode == 0, r.stdout
    assert run("check", "--lexicon", lex).returncode == 0

    # 复用：再跑 prepare 不列已调研的；新收进词表的品牌才列
    data = json.loads(lex.read_text(encoding="utf-8"))
    assert data["case_sensitive_aliases"] == ["Leaf", "Kiro"]
    zen = next(b for b in data["brands"] if b["name"] == "Zen Leaf")
    assert zen["aliases"] == ["Zen Leaf", "ZL Matcha", "Leaf"]
    assert zen["researched"]["evidence"] == ["https://zenleaf.com/about"]
    data["brands"].append({"name": "Hoshi", "aliases": ["Hoshi"], "domains": [], "type": "competitor_open"})
    lex.write_text(json.dumps(data), encoding="utf-8")
    assert run("prepare", "--lexicon", lex, "--out", out).returncode == 0
    assert [t["name"] for t in rows(out / "lexicon-research-todo.jsonl")] == ["Hoshi"]

    entries, _, status = load_lexicon(lex)
    assert status == "loaded"
    kiro = next(e for e in entries if e["name"] == "Kiro Tea")
    assert "Kiro" in kiro["aliases"] and kiro["domains"] == ["kirotea.com"]


def test_redundant_aliases_do_not_block_research(tmp_path):
    lex = tmp_path / "lexicon.json"
    lex.write_text(json.dumps({
        "brands": [
            {"name": "Zen Leaf", "aliases": ["ZL Matcha"], "type": "competitor_configured"},
            {"name": "One", "aliases": ["One Prime"], "exclude_canonical_alias": True},
            {"name": "ZTX", "aliases": []},
            {"name": "QVM", "aliases": []},
            {"name": "星芽", "aliases": []},
        ],
        "case_sensitive_aliases": ["ZTX"],
    }, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "work"
    batch = out / "lexicon-research" / "batch-001.jsonl"
    batch.parent.mkdir(parents=True)
    batch.write_text("\n".join(json.dumps({
        "name": name, "aliases": aliases, "evidence": ["https://example.com/about"],
        "case_sensitive_aliases": ["QVM"] if name == "QVM" else [],
    }, ensure_ascii=False) for name, aliases in [
        ("Zen Leaf", ["ZL Matcha", "Zen Leaf Ceremonial", "ZL Matcha Reserve"]),
        ("One", ["One Studio"]),
        ("ZTX", ["ztx Studio"]),
        ("QVM", ["qvm Studio"]),
        ("星芽", ["星芽探索版"]),
    ]), encoding="utf-8")

    result = run("merge", "--lexicon", lex, "--out", out)
    assert result.returncode == 0, result.stdout
    assert rows(out / "lexicon-research-rejected.jsonl") == []
    assert run("check", "--lexicon", lex).returncode == 0
    data = {b["name"]: b for b in json.loads(lex.read_text(encoding="utf-8"))["brands"]}
    assert all(b.get("researched") for b in data.values())
    assert data["Zen Leaf"]["aliases"] == ["ZL Matcha"]
    assert data["One"]["aliases"] == ["One Prime", "One Studio"]
    assert data["ZTX"]["aliases"] == ["ztx Studio"]
    assert data["QVM"]["aliases"] == ["qvm Studio"]
    assert data["星芽"]["aliases"] == []
    assert run("prepare", "--lexicon", lex, "--out", out).returncode == 0
    assert rows(out / "lexicon-research-todo.jsonl") == []
