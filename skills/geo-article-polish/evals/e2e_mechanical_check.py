"""geo-article-polish 机械质检端到端自检：不联网、不花钱。

它防的失败方式：
F1 干净文章被误报（质检卡住发布）
F2 占位符、** 残留、CTA、绝对化营销词漏检，带着内部痕迹发布
F3 标题截断（冒号结尾）漏检
F4 含表格的 HTML 没注入表格样式也通过（发布后表格无边框）
F5 完整 HTML 缺 head 必需元素也通过
F6 「best practices」这类正常短语被当成绝对化营销词误报
F7 问句不足只该告警，不该让退出码变 1

报告写到 reports/mechanical-check-e2e.md。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "mechanical_check.py"
CSS = "<style>table { border-collapse: collapse; width: 100%; }</style>"
HEAD = ('<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        '<meta name="description" content="d"><title>{title}</title>{css}</head><body><article>{body}</article></body></html>')
GOOD_BODY = ("<h2>Which dash cam suits rideshare drivers?</h2><p>Pick a dual-channel unit. "
             "Need night vision? Look at the sensor. Follow best practices for mounting.</p>")


def page(title="Choosing a Dash Cam for Rideshare", body=GOOD_BODY, css=CSS):
    return HEAD.format(title=title, body=body, css=css)


CASES = [
    ("F1 干净文章通过", page(), 0, []),
    ("F6 best practices 不误报", page(), 0, []),
    ("F2 占位符", page(body=GOOD_BODY + "<p>See {keyword} now?</p>"), 1, ["PLACEHOLDER"]),
    ("F2 ** 残留", page(body=GOOD_BODY + "<p>**bold**</p>"), 1, ["BOLD_RESIDUE"]),
    ("F2 CTA", page(body=GOOD_BODY + "<p>立即购买</p>"), 1, ["CTA"]),
    ("F2 绝对化营销词", page(body=GOOD_BODY + "<p>The ultimate dash cam.</p>"), 1, ["SUPERLATIVE"]),
    ("F3 标题截断", page(title="Best dash cams for drivers:"), 1, ["TITLE_TRUNCATED"]),
    ("F4 表格无样式", page(body=GOOD_BODY + "<table><tr><td>a</td></tr></table>", css=""), 1, ["TABLE_CSS_MISSING"]),
    ("F5 缺 head", "<html><body><p>Is it good? Yes? Ok.</p></body></html>", 1, ["NO_DOCTYPE", "NO_TITLE_TAG"]),
    ("F7 问句不足只告警", page(body="<p>Pick a dual-channel unit.</p>"), 0, ["FEW_QUESTIONS"]),
]


def main() -> int:
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (name, html, want_rc, want_codes) in enumerate(CASES):
            f = Path(tmp) / f"a{i}.html"
            f.write_text(html, encoding="utf-8")
            out = Path(tmp) / f"r{i}.json"
            r = subprocess.run([sys.executable, str(SCRIPT), str(f), "--json-out", str(out)],
                               capture_output=True, text=True)
            codes = [x["code"] for x in json.loads(out.read_text())[str(f)]]
            ok = bool(r.returncode == want_rc and all(c in codes for c in want_codes) and (want_codes or not codes))
            results.append((name, ok, f"退出码 {r.returncode}，问题 {codes}"))
            print(("✓ " if ok else "✗ ") + name + ("" if ok else f"：{results[-1][2]}"))
    passed = sum(ok for _, ok, _ in results)
    rp = SKILL / "reports" / "mechanical-check-e2e.md"
    rp.parent.mkdir(exist_ok=True)
    rp.write_text("# 机械质检端到端自检\n\n" + f"{passed}/{len(results)} 通过（`python3 evals/e2e_mechanical_check.py`）\n\n"
                  + "\n".join(f"- {'通过' if ok else '失败'}：{n}" + ("" if ok else f"（{d}）") for n, ok, d in results) + "\n",
                  encoding="utf-8")
    print(f"{passed}/{len(results)} 通过；报告 {rp}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
