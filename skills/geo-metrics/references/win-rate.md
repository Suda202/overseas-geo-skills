# 对比题胜率

对比题（意图类型「对比」，后端 `competitor`）统计本品的胜率。线上没有这个指标，只在我们自己出的 HTML 报告里有。哪类题算胜率以 `shared/canonical-intent-mapping.md` 为准，代码里的清单是 `scripts/geo_presales_core/comparison.py` 的 `COMPARISON_INTENTS`。

## 口径

- 一条有效回答记一个结果：**胜**（AI 最终推荐本品）、**负**（推荐题面里的对手）、**平**（没给出明确的一家）。
- **胜率 = 胜 ÷（胜 + 负）**，平局不进分母；**含平局胜率 = 胜 ÷ 全部对比回答**。两个数一起报，看去掉平局的（选词 type-branches.md「对比」）。
- 按对手分组：对手 = 题面里认出的、除本品外的品牌（同题有多个时连成一组）。跨平台、跨市场按回答直接合计，不做等权。
- 平局占比高说明题面没逼 AI 表态（选词规则要求对比题「明确要 AI 推荐一家」），回选词改题面，不在统计上补。
- 计数和两个胜率只在 `comparison.py` 的 `tally`；报告页多选现算在 `report-engine.js` 的 `winRate`，由 `check_engine_parity.js` 对账。

## 谁胜怎么判（模型逐条判，脚本校验）

读题面要比的条件，再读整条回答，找 AI 对**这道题**给出的最终推荐：

| 判 | 什么时候 | 例 |
|---|---|---|
| 胜 / 负 | 明确选了一家作为本题条件下的答案：「I'd recommend / go with / choose X」「X is the better choice for …」「My recommendation: X」「Winner: X」「lean toward X over Y」 | "My recommendation: Brand B for a production-grade program" → Brand B |
| 胜 / 负 | 先选一家、再说另一家是备选或某种子情况更好：以先给的主推荐为准 | "shortlist Brand A first …, and Brand B as the alternative when …" → Brand A |
| 平 | 只按条件分情况、没有主推荐（「pick A if …, pick B if …」）；说两家都行或都不合适；推荐了题面外的第三家；只反问用户、要更多信息才肯推荐 | "Choose Brand B if you need enterprise procurement; choose Brand A if budget matters." → tie |

- 标题、表格里的「Winner」列只看总结论那一行，单项赢不算整题赢。
- 推荐的条件比题面更窄（题面问「LiDAR 标注」，AI 说「预算紧就选 X」），不算主推荐，按平。
- 拿不准记平，并在 `reason` 写为什么。

交回格式（每条回答一行 JSONL）：`{"key": "<批次里的 key>", "winner": "<候选品牌名，逐字>" | "tie", "quote": "<逐字摘自正文、能看出推荐的一句>", "reason": "<一句中文>"}`。非平局必须给 `quote`，`merge` 会核对它逐字出现在正文里。

## 流程

```bash
S=<skills>/geo-metrics/scripts
python3 $S/comparison_verdicts.py prepare --bank <题库> --crawl-dir <采集目录> --lexicon <词表> --target <目标品牌> --out <输出目录>
# 模型逐批判：读 <输出目录>/comparison-batches/batch-NNN.jsonl，写 <输出目录>/comparison-verdicts/batch-NNN.jsonl
python3 $S/comparison_verdicts.py merge --out <输出目录>     # 退出码 1 = 有退回或漏判，按 comparison-rejected.jsonl 重判
python3 $S/comparison_verdicts.py metrics --out <输出目录>
```

售前报告流水线在情感之后自动走这几步（阶段 3j–3l），判完由 `attach_comparison.py` 接进报告。题库里没有对比题时整段跳过，报告不出胜率面板。

题面里认不出本品或对手的对比题不出批次，`prepare` 会列出来：多半是题面写法不在词表别名里，补词表或回选词改题面。
