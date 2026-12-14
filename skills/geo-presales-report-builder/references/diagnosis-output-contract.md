# 产物字段

## diagnosis.csv（一行一个机会）

| 列 | 含义 |
|---|---|
| 机会编号 | O-001 起，按决定（测试 → 先补研究 → 观察 → 守住 → 转产品 → 暂不做 → 不适用）、业务优先级、竞争格局、题号排序 |
| 对象 | 「品牌」「SKU：<名>」「事实：<编号>」 |
| 题号、题面、主题、类型、业务优先级 | 来自题库；SKU 和事实行的题号是涉及的全部题 |
| 有效回答 | 合并后的分母；事实行是写错的回答数 |
| 本品提及率、领先竞品、领先竞品提及率 | 带分子分母；领先竞品只在同类品牌里找 |
| 官网进检索率、官网被引率 | 只用有检索字段的平台；SKU 行是该 SKU 页 |
| 推荐分布 | 被提及回答里各推荐状态的条数；对比题是首推胜负；SKU 行是 SKU 出现率 |
| 过门情况 | 门 0–3 哪道没过，或「通过」「已领先」「点名题」「不适用」 |
| 断点 | 第一断点编号和名称；「未定位」 |
| 主原因（假设） | 断点对应的原因假设，待三项核对 |
| 证据 | 数字、引用页、标注原句 |
| 证据强度 | 实测 / 推断（写明缺什么）/ 模型标注 |
| 次要发现 | 其他成立的断点、平台分歧、事实错误指向、不可观察的层 |
| 分平台读数 | 各平台本品提及率、官网被引率和条数；平台方向不同时结论分平台写，不合并 |
| 决定 | 测试 / 观察 / 先补研究 / 守住 / 转产品 / 暂不做 / 不适用 |
| 载体、缺口、信息怎么变好（候选）、最接近的现有页面（候选，需人确认） | 动作四要素；页面候选取自检索和引用里出现过的官网页面 |
| 主指标、对照题组、最早复测 | 度量契约；对照题组是同主题同类型、本期没派动作的题 |

事实行（对象「事实：F-xx」）跑过 `trace_errors.py` 时：主原因写出处分布（如「官网自相矛盾 2、第三方页面 1」），载体和动作按最多的那类出处定，证据末尾附出处 URL，最接近的现有页面填写错的那页官网。没跑时沿用原来的假设写法，diagnosis.md 的「数据与口径」会注明未溯源。
| 负责方 | 内容团队 / 渠道与 PR / 官网技术 / 品牌方 |

## diagnosis.md

自动初稿：数据与口径（平台、强制联网、可达性、标注和页面抓取覆盖、阈值）→ 结论分布 → 每条「测试」「先补研究」的展开 → 其余决定的表。交内容团队前由分析师按 [gap-diagnosis.md](gap-diagnosis.md) 第 8 步改写。

## 中间产物

| 目录 | 文件 | 用途 |
|---|---|---|
| readings/ | answers.jsonl、readings.json、readings.csv、cited_pages.csv、issues.json | 逐回答七层记录；逐题 × 平台读数；归题问题清单 |
| labels/ | batches/、labels/（模型交回）、auto-zgap.json、labels.json、labels-rejected.jsonl、sample-review.csv、sample-score.json | 标注全过程与抽检 |
| pagegap/ | pages/（正文缓存）、page_gap.json、page_gap.csv | 被引第三方页面的抓取与缺口判定 |
| facts-draft/ | pages.json、pages/、batches/、extracted/（模型交回）、facts-rejected.jsonl、facts-draft.csv | 官网事实抽取与品牌方确认表（`facts_draft.py`，判据 facts-extraction.md） |
| trace/ | trace.json、trace.csv、cited/（被引页面缓存） | 每条事实错误的出处与片段（`trace_errors.py`） |
| difficulty/ | prompts.csv、topics.csv、difficulty.md、difficulty.json | 每道提示词、每个主题的优化难度（竞争情况作依据）（diagnosis-rules.md 第 8 节），可单独在试跑后跑 |
| touched/ | touched-draft.csv、articles.csv | 文章 URL → 每题补没补内容的草稿（article_touch.py），「待判」由 Agent 复核后存成 touched.csv |
| backtest/ | backtest.md、backtest.json、rows.csv；另追加 evals/backtest-ledger.csv | 难度回测：基线判的档位对照复测涨幅（diagnosis-rules.md 第 8.6 节），有复测时跑 |
