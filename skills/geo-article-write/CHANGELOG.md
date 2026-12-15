## 1.1.1 语言口径与回归说明

- 输出语言统一按任务字段 `article_language`（缺省英文），SKILL 正文原先「全文英文」与自身 references 及上游 plan/research 冲突，已改。
- 补「改动后的回归」：文章级机械项由 geo-article-polish 的 `mechanical_check.py` 判，语义项按 04-quality-check.md 抽样例人工核对。

## 2026-12-14 外部审查第二档修复

修复文章流程审查问题，统一规则并增强输入和结果校验。

# geo-article-write 修订记录

## 1.0.0（2026-11-27）开始记版本

- 此前没有版本号，以 2026-11-27 磁盘上的内容为 1.0.0 基线；规则的修订写在这里，SKILL.md 正文只写现在的规则。
