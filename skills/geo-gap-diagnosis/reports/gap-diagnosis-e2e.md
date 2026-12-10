# 缺口诊断 e2e（2026-12-10 20:50）

85/85 通过

| 用例 | 结果 | 说明 |
|---|---|---|
| R1 layer_readings 输出四份文件 | 通过 | 有效回答 37，平台 {'chatgpt': 37}，题 6；强制联网平台 ['chatgpt']
本品 Veyra，官网 ['veyra.com']，同类品牌 3 个；
问题清单 {'TEXT_NOT_IN_BANK': 1, 'DUPLICATE_ANSWER': 1}（见 issues.json）
 |
| R2 Q1 零提及、领先竞品识别为 Lumo | 通过 | [1.0, 0.6457, 1.0] |
| R3 ChatGPT 强制联网口径记「强制」 | 通过 | {'强制': 7} |
| R4 Q1 官网未进检索（search_result 只有第三方和竞品） | 通过 | [0.0, 0.0, 0.3543] |
| R5 Q2 官网进检索与被引都 100% | 通过 | [1.0, 0.6457, 1.0] [1.0, 0.6457, 1.0] |
| R6 Q5 只有 2 条有效回答（门 0 的依据） | 通过 | 2 |
| R7 重复回答与无解题都登记进 issues | 通过 | ['DUPLICATE_ANSWER', 'TEXT_NOT_IN_BANK'] |
| R8 有未解题时退出码 1 | 通过 | rc=1 |
| G1 低优先级过不了门 1 → 暂不做 | 通过 | 门 1 未过 |
| G2 有效回答不足过不了门 0 → 观察 | 通过 | 门 0 未过 |
| G3 已领先的题 → 守住 | 通过 | 守住 |
| G4 Q1 定位到断点 3（官网没进检索层） | 通过 | 3 官网没进检索层 / 有检索字段的 7 条回答里官网进检索 0%（0/7） |
| G5 断点 3 的载体是官网、负责方内容团队 | 通过 | 官网 内容团队 |
| G6 无标注、无页面缺口时 Q3 退回观察 | 通过 | 守住 / 点名题 |
| C1 主约束明显劣势过不了门 2 → 转产品 | 通过 | 门 2 未过 |
| C2 其余题受站点可达性低影响改判断点 1 | 通过 | 1 抓取不可达 |
| C3 断点 1 的负责方是官网技术 | 通过 | 官网技术 |
| L1 prepare 产出批次文件与 auto-zgap | 通过 | 送模型标注 37 条，2 批；自动记 Z-GAP 21 条。批次在 /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/labels/batches
 |
| L2 点名题 Q3 送模型标注，标注品牌含本品 | 通过 | [{"answer_id": "46be885a76fc", "question_id": "G-03", "question": "is Veyra solar charger reliable", "platform": "chatgpt", "label_brands": ["Veyra"], "body": "Veyra works outdoors, but buyers report  |
| L3 引文逐字对上的标注被接受 | 通过 | {"code": "X-WARN", "constraint": "", "quote": "Veyra works outdoors", "reason": "\u53ea\u9002\u5408\u77ed\u9014"} |
| L4 引文对不上、漏标、Q-FIT 缺约束都被退回 | 通过 | rejected=3 |
| L5 退回条目写了原因 | 通过 | [{"answer_id": "46be885a76fc", "file": "m1.jsonl", "line": 8, "reason": "Veyra \u7684 quote \u5728\u6b63\u6587\u91cc\u627e\u4e0d\u5230"}, {"answer_id": "46be885a76fc", "file": "m1.jsonl", "line": 9, " |
| L6 merge 后 labels.json 带 _fact_errors 结构 | 通过 |  |
| L7 sample 产出人工抽检表 | 通过 | 抽了 1 条到 /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/labels/sample-review.csv（按值分层，种子 20261116）
 |
| L8 抽检表有 agree 列 | 通过 | ['answer_id', 'question', 'platform', 'brand', 'code', 'constraint', 'quote', 'agree', 'note'] |
| L9 --score 算出一致率 | 通过 | 已判 1/1，一致 1，一致率 100%；按值 X-WARN 1/1
 |
| L10 点名题有标注后定位到断点 7（被提及没被推荐） | 通过 | 7 被提及但没被推荐 / 被提及 7 条里推荐占比 0%，最多的是 X-WARN：Veyra works outdoors |
| P1 page_gap 输出 json 与 csv | 通过 | 页面 3 个，抓到 2 个；题×页面 7 行，{'页面缺口': 5, '未知': 1, '答案缺口': 1}
[1/3] ok https://reviewhub.example/guides
[2/3] http_403 https://reviewhub.example/reviews
[3/3] ok https://reviewhub.example/van
 |
| P2 没提本品、提了两家竞品的页面判页面缺口 | 通过 | [{"url": "https://reviewhub.example/guides", "gap": "\u9875\u9762\u7f3a\u53e3"}, {"url": "https://reviewhub.example/guides", "gap": "\u9875\u9762\u7f3a\u53e3"}, {"url": "https://reviewhub.example/revi |
| P3 提到本品但引用它的回答没提 → 答案缺口 | 通过 | [{"url": "https://reviewhub.example/guides", "gap": "\u9875\u9762\u7f3a\u53e3"}, {"url": "https://reviewhub.example/guides", "gap": "\u9875\u9762\u7f3a\u53e3"}, {"url": "https://reviewhub.example/revi |
| P4 403 页面记抓取失败、不猜 | 通过 | [{"url": "https://reviewhub.example/guides", "fetch": "ok", "gap": "\u9875\u9762\u7f3a\u53e3"}, {"url": "https://reviewhub.example/guides", "fetch": "ok", "gap": "\u9875\u9762\u7f3a\u53e3"}, {"url": " |
| P5 官网已在检索层时，页面缺口接进诊断判断点 5 | 通过 | 5 页面缺口 / https://reviewhub.example/guides（被引 7 条，提了 Lumo、Nexo） |
| D1 三份产物都在 | 通过 | 机会 6 行：{'测试': 3, '观察': 1, '守住': 1, '暂不做': 1}；断点 {'3 官网没进检索层': 1, '7 被提及但没被推荐': 1, '5 页面缺口': 1}
 |
| D2 md 里写断点与决定 | 通过 | # Veyra 优化机会诊断（自动初稿）

本文件由 `diagnose.py` 生成，是分析师的初稿：每条「测试」的原因假设、候选页面都要按 gap-cause-action-table.md 的三项核对（回答原文、被引来源、官网与产品事实）确认后再交内容团队。

## 数据与口径

- 有效回答 37 条，平台 {'chatgpt': 37}；采集目录 1 个。
- 强制联网的平台：chatg |
| D3 json 带每题行与元信息 | 通过 | ['params', 'meta', 'crawlability', 'rows'] |
| D4 退出码 0 | 通过 | rc=0 |
| K1 四份产物都在、退出码 0 | 通过 | 题 6：竞争难度 {'高': 5, '不适用': 1}；优化难度 {'中': 2, '低': 2, '不适用': 1, '高': 1}；主题 1 → /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/difficulty
 |
| K2 两家竞品每次都在、每答只列 2 家 → 竞争难度高（与客户无关） | 通过 | 高 / 前三品牌占 100% 的推荐；推荐稳定性 1.00；每次回答平均列 2.0 家 |
| K3 无障碍、本题没出现但同主题别的题出现过 → 优化难度中，依据给竞品参照页 | 通过 | 中 / 没有挡路的障碍；品牌认知基础弱：本题没提到本品，但同主题、同市场别的题提到过本品；可参照被引最多的竞品页 https://lumo.example/camping |
| K4 本品是提及最多的品牌 → 现状记已领先，认知基础有 → 优化难度低，不进可先做 | 通过 | 已领先 / 低 |
| K5 点名题 → 不适用 | 通过 | {'question_id': 'G-03', 'topic': 'brand reliability', 'prompt_type': 'Evaluation', 'priority': '高', 'question': 'is Veyra solar charger reliable', 'n': 7, '竞争难度': '不适用', '竞争格局': '—', '竞争情况': '题面点名本品', |
| K6 第三方主导 → 优化难度高并写出原因 | 通过 | 第三方主导：只有 0% 的有引用回答引了厂商官网 |
| K7 有效回答不到 7 条 → 照判、标预判 | 通过 | 2 / 中 |
| K8 引用太少 → 跳过第三方主导；本题出现过 → 优化难度低并写明没判第三方主导 | 通过 | 已出现 / 没有挡路的障碍（引用太少，没判是否第三方主导）；品牌认知基础有：本题 29% 的回答提到本品 |
| K9 不再输出已达标、轮换位；点名题竞争难度不适用 | 通过 | 不适用 |
| K10 主题：Lumo 每道题都在、份额领先 → 单一主导（只作依据） | 通过 | 单一主导 / Lumo 在 ≥80% 的题里都出现；声量份额第一领先第二 15% |
| K11 主题竞争难度、优化难度都取多数档并写分布与现状 | 通过 | 高 / 中 / 低 2 · 中 2 · 高 1 / 已领先 1 · 已出现 1 · 未出现 3 |
| K12 可先做的题 = 优化难度低在前、中在后，不含已领先和判高 | 通过 | G-06、G-01、G-05 |
| K13 每题只有 1 次回答 → 照判、标预判；没给障碍读数时依据写明；竞争难度只按集中度、不判高 | 通过 | 中 / 没有挡路的障碍（没给只改官网的障碍读数，只判了品类错位）；品牌认知基础弱：本题没提到本品，但同主题、同市场别的题提到过本品 |
| K14 回答基本不推荐同类品牌 → 品类错位，判高（不再不判） | 通过 | 高 / 品类错位：只有 0% 的回答出现同类品牌，AI 回答这道题基本不推荐品牌；只改官网改变不了 |
| K15 本题、同主题都没提到本品，官网也没被引 → 认知基础无，优化难度高 | 通过 | 高 / 没有挡路的障碍（没给只改官网的障碍读数，只判了品类错位）；品牌认知基础无：本题和同主题、同市场别的题都没提到本品，官网也没被引用 |
| B1 退出码 0、三份产物都在 | 通过 | 回测 16 题 → /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/backtest/out；补了内容：优化难度 方向一致（显著），竞争难度 方向一致（显著）
 |
| B2 复测缺的题、题面改过的题列出且剔除 | 通过 | ['GONE'] / ['EDIT'] |
| B3 点名题不进、已领先单列不比 | 通过 | rows=16 leading=1 |
| B4 按补没补内容分组，检验只看补了内容的一组 | 通过 | ['低', '高'] |
| B5 低档 6/6 出现、高档 0/6 → 方向一致且显著（Fisher） | 通过 | 低档对高档：低档复测出现 100%，高档 0%，p=0.002 |
| B6 两期变化写进报告 | 通过 | # 难度回测 · Veyra（2026-12-10）

基线 18 道可判的题，能对上 16 道；复测缺 1 道、题面改过 1 道，已领先 1 道单列不比。复测来源：CSV /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/backtest/after.csv。两期变化：模型换过。

## 全部（15 道）

### |
| B7 台账每题一行；同一客户重跑替换不重复 | 通过 | 17 |
| B8 没给补了哪些题 → 写明不能检验 | 通过 | # 难度回测 · 未命名（2026-12-10）

基线 18 道可判的题，能对上 16 道；复测缺 1 道、题面改过 1 道，已领先 1 道单列不比。复测来源：CSV /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/backtest/after.csv。

**没给「官网补了哪些题」的清单，不能检验难度判得准不准 |
| B9 能对上的题不到基线可判题的一半 → 退出码 2 | 通过 | 基线可判 18 题，能对上的只有 5 题（复测缺 13、题面改过 0），不足一半，停止：先核对两期题号
 |
| A1 标题写到条件 → 是；品类词不算条件 | 通过 | P1=是 P3=否 / 题目自己的条件词 5 个，最多一篇中 3 个：「Countertop Water Purifiers for Renters Who Can't Modify the Plumbing」 |
| A2 同一篇的地区版本去重、复测后才发的不算 | 通过 | https://veyra.example/en-hk/blogs/news/renters-plumbing:同一篇文章的其他地区版本; https://veyra.example/blogs/news/mineral-water-guide:发布于 2026-12-01，晚于复测 2026-10-23 |
| A3 只能靠网址判的文章最多给待判 | 通过 | 待判 / 题目自己的条件词 5 个，最多一篇中 2 个：「shallow purifier narrow counter」 |
| A4 非拉丁题面 → 待判并写原因；点名题不出 | 通过 | 题面不是拉丁字母，脚本分不了词，逐篇人工判 |
| A5 草稿还有待判 → backtest 停下并列题号 | 通过 | /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/article/out/touched-draft.csv 里有 2 道题没定是 / 否（P2、P5）：读文章标题和小标题逐条定完再跑
 |
| F1 抓到 5 页、404 和 403 记失败不补 | 通过 | 找页面：只用 --url；共 7 页，抓到 5 页（其中代理补抓 0 页），仍失败 2 页（不猜）
[1/7] ok 378 http://127.0.0.1:52552/
[2/7] ok 398 http://127.0.0.1:52552/pages/about
[3/7] ok 378 http://127.0.0.1:52552/policies/terms
[4/7] http_403 |
| F2 正文按块保留换行（页脚和条款段不被吞） | 通过 | Terms
Mailing address: 30 Old Road, Sheridan, WY.
Veyra SolarPack 20 is priced at $129.99.
Filler text for length. Filler text for length. Filler text for length. Filler text for length. Filler text f |
| F3 长页面切成多段、不截断 | 通过 | 15 段 / 5 页切成 15 段，2 个批次；按 references/facts-extraction.md 抽，交回 /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/facts-draft/extracted/*.jsonl
 |
| F4 原文逐字对不上、值不在原文里都退回 | 通过 | 原文在这一段里找不到（逐字） 值不在原文里 |
| F5 同一型号两个价格标冲突、可变标是 | 通过 | [{"草稿编号": "D-002", "对象": "Veyra SolarPack 20", "属性": "price", "值": "$129.99", "原文": "Veyra SolarPack 20 is priced at $129.99.", "页面": "http://127.0.0.1:52552/policies/terms", "可变": "是", "冲突": "官网另有写法： |
| F6 确认列没填完拒绝生成 facts.md | 通过 | 确认表没填完，不生成：4 行确认列为空、填错，或「改」没写改正值、「新增」缺对象属性值：D-001、D-002、D-003、D-004
 |
| F7 只用确认行生成：删掉的不在、新增的在、带 F 编号 | 通过 | facts.md 4 条（删 1 条）→ /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/facts.md
# 品牌事实表（标注用，4 条）

由 `facts_draft.py` 从官网抽取、逐字校验，经品牌方逐条确认（/var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/ |
| F8 已有 facts.md 不覆盖 | 通过 | /var/folders/r5/hrm2b2gn6n39ck3tzwwrjlzs0p32h9/T/gap-e2e-ke36zjbc/facts.md 已存在，不覆盖；确认要替换加 --force
 |
| T1 八条错误都有出处结论 | 通过 | 事实错误 8 条，官网页面 5 个；出处 {'官网自相矛盾': 2, '第三方页面': 1, '混淆别家': 1, '未知': 2, '混淆型号': 2}
 |
| T2 错误价在官网条款页 → 官网自相矛盾，出处指向条款页 | 通过 | {"answer_id": "459af08fc2c0", "question_id": "G-01", "platform": "chatgpt", "basis": "F-01", "quote": "It costs $129.99.", "correct": "$149.99", "wrong_values": "$129.99", "cause": "官网自相矛盾", "carrier" |
| T3 只在被引第三方页 → 第三方页面，附片段 | 通过 | {"answer_id": "5bd6f3245d29", "question_id": "G-01", "platform": "chatgpt", "basis": "F-01", "quote": "Price around $99", "correct": "$149.99", "wrong_values": "$99", "cause": "第三方页面", "carrier": "第三方 |
| T4 标了 other_entity → 混淆别家 | 通过 | 混淆别家 |
| T5 被引页抓不到 → 未知，不当成没写 | 通过 | {"answer_id": "2b5cbc62f902", "question_id": "G-01", "platform": "chatgpt", "basis": "F-01", "quote": "costs $111.11", "correct": "$149.99", "wrong_values": "$111.11", "cause": "未知", "carrier": "待定",  |
| T6 哪里都没有，但官网有页面没抓到（403；404 不算）→ 未知，不判未找到 | 通过 | {"answer_id": "2597a87ab529", "question_id": "G-01", "platform": "chatgpt", "basis": "F-01", "quote": "costs $222.22", "correct": "$149.99", "wrong_values": "$222.22", "cause": "未知", "carrier": "待定",  |
| T7 旧标注没有 wrong_value 时从 quote 抽出价格 | 通过 | $129.99 |
| T10 错误值是事实表另一条的值 → 混淆型号，指出是哪条 | 通过 | {"answer_id": "459af08fc2c0", "question_id": "G-01", "platform": "chatgpt", "basis": "F-09", "quote": "It costs $149.99 with 1.2 kg weight", "correct": "$139.99", "wrong_values": "$149.99", "cause": " |
| T11 正确事实是价格时只追价格，不追原句里顺带的 1080p / 20 W | 通过 | $129.99 |
| T12 错误值是官网另一个产品页上的值（片段里没有被判错的型号）→ 混淆型号，不判官网自相矛盾 | 通过 | {"answer_id": "5bd6f3245d29", "question_id": "G-01", "platform": "chatgpt", "basis": "F-02", "quote": "SolarPack 20 sells for $89.99", "correct": "$149.99", "wrong_values": "$89.99", "cause": "混淆型号",  |
| T8 诊断事实行写出处分布、载体按出处定、附官网出处页 | 通过 | {"机会编号": "O-002", "对象": "事实：F-01", "题号": "G-01", "题面": "", "主题": "", "类型": "准确性", "业务优先级": "高", "有效回答": "5", "本品提及率": "", "领先竞品": "", "领先竞品提及率": "", "官网进检索率": "", "官网被引率": "", "推荐分布": "", "过门情况": "通过" |
| T9 md 注明已溯源 | 通过 | # Veyra 优化机会诊断（自动初稿）

本文件由 `diagnose.py` 生成，是分析师的初稿：每条「测试」的原因假设、候选页面都要按 gap-cause-action-table.md 的三项核对（回答原文、被引来源、官网与产品事实）确认后再交内容团队。

## 数据与口径

- 有效回答 37 条，平台 {'chatgpt': 37}；采集目录 1 个。
- 强制联网的平台：chatg |
