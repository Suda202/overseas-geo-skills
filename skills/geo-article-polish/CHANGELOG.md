# geo-article-polish 修订记录

## 1.1.0（2026-11-27）机械质检改成脚本

- 触发依据：Suda 2026-11-27 审阅 GEO skills 时同意「生文四件套加版本号与回归」。
- 改动：新增 `scripts/mechanical_check.py`，把 04-quality-check.md 里能机械判的标题、正文、HTML 头部、表格样式检查做成确定性脚本；新增 `evals/e2e_mechanical_check.py`（10 条用例）。语义验收不变。

## 1.0.0（2026-11-27）开始记版本

- 此前没有版本号，以 2026-11-27 磁盘上的内容为 1.0.0 基线；规则的修订写在这里，SKILL.md 正文只写现在的规则。
