# 客户中途换竞品:聚合板块与逐回答两条路径

客户在报告生成后要求把某个展示竞品换掉(例如「Philips 出、Coway 进」)是常见返工。**聚合板块和逐回答详情走两条不同规则,不能一刀切**——这是 2026-09-18 在 Bewinch 上定的口径。

## 规则

| 位置 | 换品牌怎么做 | 理由 |
|---|---|---|
| 聚合板块(04 情感的主题矩阵、品牌占比条) | 可以整体换成新品牌的判读数据 | 它是全批次的整体统计,换品牌只改聚合口径 |
| 抽屉里的逐回答情感(`details[key].sentiment`) | **必须按「这条回答有没有提到该品牌」门禁**,不能硬塞 | 回答里没出现过的品牌,给它挂情感就是编造 |

Suda 原话:**「只有情感板块的展示可以这么搞,因为是整体的数据。但是每个回答详情还是得看有没有品牌提及再识别情感哦。」**

## 正确做法:恢复全品牌判读数据后重跑 `attach_sentiment`,不要手写补丁

`attach_sentiment.py` **不是重跑判读**——它只把磁盘上已经判好的 Claim(`claims.json`)合并进 `report-data.json`,没有任何模型调用。它的逐回答逻辑本身就是上述门禁:按 `(question_id, region, platform)` 匹配,只有该回答真的被抽出过该品牌的 Claim(即回答确实提到了它)才会挂情感。

所以换品牌的顺序是(Claim 层;句级降级路径的旧报告见文末):

1. 新品牌的 sentiment units 要已抽出(`sentiment_sentences.py extract` 按 `--lexicon` 抽全部纳入品牌,一般已有)。按 Claim 层契约补抽新品牌的 claim 追加进 `claims-raw.json`;新 claim 文本按已有 `claim-attributes.json`、`attribute-themes.json` 归类,出现新 attribute 时只补这几条映射。
2. 重跑 `sentiment_sentences.py claims-assemble`(problems 为空)和 `claims-metrics --brands "<新展示品牌列表>"`。
3. 用新的 `--brands` 列表重跑 `attach_sentiment.py --claims <claims.json>`(纯数据合并),再 verify、render。用驾驶脚本时改 `--brands` 后重跑同一命令即可(3g–3i 每次都重跑)。
4. 复核:新品牌在有提及的回答里有情感、无提及的回答里为 `—`;聚合板块的新品牌数字与 `claims-metrics.json` 对账一致。

句级降级路径(不带 `--claims` 的旧报告):判读产物是 `sentiment-batches/<品牌>-labels.json`,claims 过 `prep_sentiment_handoff.py check-claims`,再重跑 `attach_sentiment.py`。

**不要手写数据补丁改 `details[key].sentiment`**:那等于把 `build_answer_sentiment` 的门禁逻辑重新实现一遍,更容易把没提及的品牌塞进去。

## 换品牌常用伴随动作

- 品牌展开词表:新品牌的别名要补进 `geo-metrics/assets/brand_lexicon.<品类>.json`(当地语言转写别漏,漏了会系统性漏提),词表该冻结前仍要人工过一遍。
- 展示名精简:数据层的 key 可能带品类后缀(如 `Waterdrop Water Purifier`),渲染层用 `displayBrand()` 剥掉后缀让榜单读品牌本身;**别名匹配仍用全称**——精简只发生在展示层,不要在数据层改 key。
- 品牌 logo 取不到时渲染层显示首字母占位块(保持行对齐),不要留空白框。
