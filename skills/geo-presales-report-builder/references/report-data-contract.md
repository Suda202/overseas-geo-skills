# report-data.json 接口契约

本文件是「数据层」与「渲染层」之间的唯一接口。数据层由 `scripts/build_report_data.py` 产出 `report-data.json`，渲染层由 `scripts/render_report.py` 消费。

## 顶层结构

```json
{
  "schema": "geo-presales-report-data/v1",
  "meta": { ... },
  "slices": { "<region>|<platform>|<topic>": { ... } },
  "details": { "<region>|<platform>|<NNNN>": { ... } },
  "facts": { ... }
}
```

## facts（页面多选筛选用的逐条回答事实，2026-11-07）

预算切片只覆盖单选组合；数据筛选多选时，页面用 `assets/report-engine.js` 从 `facts` 现算。只存可加的原始事实，不存百分比。`build_report_data.build_facts` 写主体，`attach_sentiment.py` 补 `claims` 与 `sentiment`，`attach_comparison.py` 补 `comparisons` 与 `comparison_target`。

| 字段 | 内容 |
|---|---|
| `objects` | 全部纳入品牌（目标、配置竞品、开放品牌），顺序同 `all_objects(config)`；下文的对象下标指这里 |
| `domains` / `urls` / `source_types` | 引用的域名、页面、来源类型字典；`source_types[i].bucket` 是 7 类展示类别 |
| `answers[]` | 每条有效回答：`r` 市场、`p` 平台显示名、`q` 题号、`n` 第几次、`m` 提到的品牌 `[对象下标, 位置]`、`c` 每条引用 `[官网归属对象下标或 -1, 域名下标, 来源类型下标, 页面下标或 -1, 是否表格行]`、`s` 商品卡（平台不支持为 null）`{f 本条是否带商品字段, t 卡数, k [[对象下标或 -1, 卡位, 是否官网链接, SKU 下标或 -1]]}` |
| `visibility_groups` / `shopping_scope` | 提及类样本的意图组（2026-11-23 起为全部意图类型）、商品卡统计的意图类型（同为全部意图类型） |
| `sku_names` / `source_limit` / `bucket_order` / `bucket_fill` / `competition_fills` | 与 Python 侧同值的常量 |
| `claims[]` | 每条 Claim：`r` `p`（平台内部名）`k`（回答键）`q` `b` 品牌 `t` 归一后的 claim 文本 `d` 方向 `a` Attribute `h` Theme，目标品牌带 `e` 证据句 |
| `sentiment` | 展示品牌、目标品牌、明细情感列适用的题号、平台显示名 → 内部名 |
| `comparisons[]` | 每条对比题回答的判读（2026-12-14）：`r` 市场、`p` 平台显示名、`q` 题号、`o` 对手（题面里除本品外的品牌，多个用「 / 」连）、`w` 结果 `win`/`loss`/`tie`。页面 `winRate` 按 geo-metrics core `comparison.tally` 同一规则现算 |

`answers` 的顺序与 `collect_answers` 一致（平台 → 市场 → 回答）：页面类别取首次出现、域名类别并列取先出现，顺序不同结果就会不同。`scripts/check_engine_parity.js` 用每个预算切片对应的单选组合跑引擎并逐项比对，是这一节的门禁。渲染时有 `facts` 就不把 `slices` 嵌进 HTML。

## details（抽屉明细）

放在顶层而不是切片里：同一题的答案会出现在多个切片，放进切片会让文件成倍膨胀。抽屉按当前国家与平台查找；「全部国家」时取该平台第一个可用市场。

```json
{
  "question_zh": "中文释义",
  "answer": "该题在该平台该市场的回答原文（最多 6000 字）",
  "brands": [{"name": "Bewinch ★", "domain": "bewinch.com", "rank": 1, "target": true}],
  "citations": [{"title": "页面标题", "url": "https://…", "host": "forbes.com"}]
}
```

- `brands` 列出词表全集中在该回答正文被识别到的品牌，`rank` 是首次出现次序。
- `citation_occurrences` = 该回答正文里 pill（`([来源名][N])`）的出现次数；`citation_share` = 其中指向本品官网的比例。**引用份额有四个计算层级且都保留**：单条回答（本字段）、单题（`records[].citation_share`）、单平台（平台切片的 `kpis.official_share`）、多回答多平台（`||` 切片）。
- `citations` 由 geo-metrics 的引用抽取生成；优先按供应商字段的 `cited_count` 计次，字段缺失时按正文 pill 回退（Alexa 走平台编号映射）；不把只有检索记录、未引用的来源充数。缺定义行的 pill 按位置回退解析 URL（那是解析，不是计数来源），解析不出则记 unresolved。列表来自该平台自己的引用字段（AIO=`source`、Gemini=`citations`、ChatGPT=`content_references`、Perplexity=`web_results`），URL 为空或为平台站内跳转的条目已丢弃。
- `comparison`（只有对比题的回答有，`attach_comparison.py` 写）：`{winner, opponent, quote, outcome}`，抽屉「对比结论」展示 AI 推荐了谁和原句。
- **中文译文**：采集数据不含译文，由 `export_translations.py` 导出原文、外部翻译后经 `attach_translations.py` 回填为 `answer_zh_html`。缺字段时抽屉只显示「回答原文」一个 tab。
- `answer_html` 与 `answer_zh_html` 都是在数据层由 markdown 转换并转义过的成品 HTML，渲染层直接注入，不要再二次转义。

## meta

| 字段 | 类型 | 说明 |
|---|---|---|
| `brand` | string | 目标品牌名，如 `Bewinch` |
| `brand_display` | string | 展示名，含 `★`，如 `Bewinch ★` |
| `brand_suffixes` | string[] | 存量数据兜底：展示时从品牌名剥掉的品类/产品线后缀（`--brand-suffixes` 注入）；空数组时渲染层用内置净水器词表兜底。品牌名本身必须是常用的代表性品牌名（`Braun`，不是 `Braun Silk·expert`），新数据不需要这个字段（Suda 2026-12-04） |
| `official_domain` | string | 官网域名，如 `bewinch.com` |
| `category` | string | 品类中文名，如 `台式净饮机` |
| `generated_at` | string | ISO 时间戳 |
| `regions` | string[] | 市场代码，渲染为顶层 tab，如 `["MY","SG"]` |
| `platforms` | string[] | 平台显示名，渲染为平台 tab，如 `["AIO","Gemini","ChatGPT","Perplexity"]` |
| `topics` | string[] | 监测主题全称 |
| `intents` | string[] | 诊断意图中文标签，取自 `shared/canonical-intent-mapping.md` |
| `tags` | string[] | 标签，取自题库 |
| `questions` | object[] | 每题的静态信息，见下 |

`questions[]` 条目：

```json
{"qid": 1, "en": "英文 Prompt 原文", "zh": "中文释义", "topic": "台式轻饮机", "intent": "发现", "tag": "品牌进入"}
```

## slices 的键

`"<region>|<platform>|<topic>"`。`platform` 用平台显示名，`topic` 用主题全称。**必须同时提供全量切片**，即 `platform` 为 `""` 表示「全部平台」、`topic` 为 `""` 表示「全部主题」，因此每个 region 下有 `(len(platforms)+1) × (len(topics)+1)` 个切片。

## 单个 slice

```json
{
  "kpis": {
    "mention_rate": "60.0%",
    "mention_rank": "3",
    "share_of_voice": "24.0%",
    "average_rank": "4.1",
    "official_share": "6.0%",
    "official_citation_rate": "41.7%",
    "official_citation_counts": "25/60",
    "linked_mention_rate": "78.8%",
    "linked_mention_counts": "26/33"
  },
  "competition": {
    "mention": [["显示名","domain.com","78.0%","100%","",1]],
    "share": [20, 26, 21, 17, 16],
    "rank": [["显示名","domain.com","2.4"],["…","…","4.1","target"]]
  },
  "brand_display": ["显示名","竞品A","竞品B","竞品C","开放品牌"],
  "matrix": {
    "platforms": ["ChatGPT","AIO","Gemini","Perplexity"],
    "mention":  [{"name":"Bewinch ★","target":true,"vals":[64,51,52,54]}],
    "share":    [{"name":"…","target":true,"vals":[27,16,22,19]}],
    "rank":     [{"name":"…","target":true,"vals":[4.1,3.8,4.4,4.6]}],
    "sent":     [{"name":"…","target":true,"vals":[100,66.7,100,100]}],
    "official": [{"name":"…","target":true,"vals":[6,3,8,4]}]
  },
  "sources": {
    "total_citations": 83,
    "official_share": "6.0%",
    "types": [["自有网站","15.0%","37","green"]],
    "domains": [["fragrance.com","31.0%","社交平台"]],
    "subdomains": [["shop.fragrance.com","fragrance.com","12.0%","社交平台"]],
    "third_party_domains": [["fragrance.com","31.0%","社交平台"]],
    "pages": [["byrdie.com/best-colognes","媒体网站","提及","20.5%"]],
    "official_pages": [["chanel.com/us/…","2.4%"]]
  },
  "sentiment": {
    "summary": {"total":12,"pos":10,"neu":1,"neg":1,"pos_rate":"90.9%","neg_rate":"9.1%"},
    "claims": {
      "pos": [{"label":"免安装零管线","count":37,
               "evidence":{"sentence":"英文原句","region":"MY","platform":"aio","question_id":"0043"}}],
      "neg": [{"label":"加水耗材负担","count":2,"evidence":{...}}]
    },
    "matrix": {
      "columns": ["正向情感占比","正向信号","负向信号"],
      "rows": [
        {"brand":"Bewinch","target":true,"values":["96.3%","157","6"]},
        {"brand":"Coway","values":["81.7%","107","24"]}
      ]
    }
  },
  "shopping": {
    "schema_version": "geo-presales-shopping/v1",
    "by_platform": {
      "chatgpt": {
        "valid_answers": 100, "scope_answers": 68, "shopping_answers": 25,
        "shopping_mode_rate": {"numerator": 25, "denominator": 68, "raw": 0.368, "display": "37%"},
        "shopping_mode_rate_by_intent": {"discovery": {"…": "…"}},
        "all_intent_shopping_answers": 32,
        "target": {"name": "Bewinch", "shopping_visibility": {"numerator": 2, "denominator": 25, "…": "…"},
                   "shopping_exposure_rate": {"…": "…"}, "average_card_position": {"…": "…"}, "card_count": 3},
        "brands": [], "products": [], "target_products": [],
        "competitor_products_where_target_absent": [], "merchants": [],
        "target_offer_channel": {"offer_count": 3, "official": {"…": "…"}, "third_party": {"…": "…"}},
        "by_question": {"0001": {"valid_answers": 2, "shopping_answers": 1, "target_present_answers": 0, "brands": []}}
      }
    },
    "unsupported_platforms": ["perplexity"],
    "methodology": {"…": "…"}
  },
  "records": [
    {
      "qid": 1, "en": "…", "zh": "…",
      "mention_rate": "66.7%", "rank": "2.0", "share": "20.0%",
      "citation_share": "6.0%", "sentiment": "90.9%",
      "discovery": true, "mentioned": true
    }
  ]
}
```

### 各字段的硬性约定

**competition**

- `mention` 每行 6 项：`[显示名, 域名, 百分比字符串, 条宽百分比字符串, fill 颜色, 原始排名数字]`。颜色取值 `""`（墨色）/`gold`/`blue`/`cyan`/`green`/`amber`/`red`。目标品牌必须是 `gold`。
- 展示行：目标品牌 + 本主题所属产品线的配置竞品 + 按提及率从高到低补的开放品牌，**合计 7 行**（Suda 2026-12-11，取代 2026-12-04 的固定前 4 个开放品牌）。**配置竞品必留**：Case 的「竞品 N 主题」限定该竞品只在哪些主题的切片里展示，未限定则所有主题都展示；全部主题切片与「类型:X」意图切片展示全部配置竞品。
- `share` 是与 `mention` **同序**的数字数组，单位是百分比数值（如 `20` 表示 20%）。
- `rank` 每行 3 或 4 项：`[显示名, 域名, 平均提及位置字符串]`，目标品牌行加第 4 项 `"target"`。品牌名必须与 `mention` 里逐字一致。
- 三者的顺序：`mention` 按提及率降序，`rank` 按平均提及位置升序。

**brand_display**

- 可见度与情感共用的展示品牌名数组，与 `competition.mention` 同集（按提及率降序），合计 7 个（品牌总数不足 7 个时全列）。
- 本品和配置竞品必留，按提及率补开放品牌到合计 7 个（Suda 2026-12-11）。
- 情感模块的正负向占比与竞品情感矩阵按这个数组取列，没判读的品牌显示「—」；旧数据没有这个字段时退回 `meta.sentiment_brands`。

**matrix**

- `platforms` 是列顺序，取值来自 `meta.platforms`（不含「全部平台」）。
- 每个 metric 是行数组，行对象字段：`name`（含 ★）、`target`（布尔，可选）、`vals`（数字数组，与 `platforms` 同序）。缺失值用 `null`。
- `rank` 的 `vals` 是一位小数，`mention`/`share`/`sent`/`official` 是百分比数值。
- 行集合与 `competition.mention` 一致（也就是 `slice.brand_display`，默认补足 7 行，配置品牌更多时保留全数），但**行序按正向占比从大到小**（Suda 2026-11-27；无信号品牌按「—」排最后）。页面情感总览条与 `report-engine.js` 现算的 `sentiment.matrix` 用同一排序，所以 `check_engine_parity.js` 比对的行序也按正向占比，不按提及率。

**sources**

- `types` 每行 4 项：`[类别中文名, 百分比字符串, 计数字符串, fill 颜色]`。类别固定 7 类：`自有网站`/`竞品网站`/`社交平台`/`媒体网站`/`新闻稿平台`/`机构网站`/`其他`；**行按引用条数降序排列**（同数按上述固定序兜底）。不得自行增删——后端 `SOURCE_TYPES` 是分类口径，报告展示类别是另一回事，以原型为准。
- `domains` 每行 3 项：`[域名, 引用份额字符串, 类别中文名]`，按未去重引用次数降序。条数由 `build_report_data.py --source-limit` 决定：售前默认前 20 行，售后传 `0` 出全量（Suda 2026-10-19）；`pages`、`official_pages` 同此规则。渲染层每页 10 行分页，不在渲染层再截。
- `subdomains` 每行 4 项：`[host, 所属域名, 引用份额字符串, 类别中文名]`。只收非根域 host（host 与所属域名相同的不出，域名行已覆盖），所以这批行就是子域。按所属域名分组，组内按未去重引用次数降序，每个域名最多 5 个子域；域名榜每行可展开显示。份额分母与 `domains` 相同。应用商店页（`play.google.com`、`apps.apple.com`）只在这一层出现，作为 `google.com`、`apple.com` 的子域，不单列成域名（2026-12-10）。`rates.subdomains` 是对应的引用率。
- `third_party_domains` 同结构，但只收非「自有网站 / 竞品网站」的来源、最多 5 行、不受 `--source-limit` 截断——供内容规划的「第三方阵地」用，避免榜单被官网与竞品占满后该面板为空。
- `pages` 每行 4 项：`[URL, 类别中文名, 提及状态, 引用份额字符串]`，提及状态取值 `提及` 或 `未提及`。
- `official_pages` 每行 2 项：`[URL, 引用份额字符串]`。

**sentiment**

> 只有 Claim 层一种口径(`metric_basis=claim_signals`,Claim 信号统计);句级降级路径 2026-12-14 删除。切片里没有任何 claim 时是占位块,没有 `metric_basis`。

- `summary.pos_rate` 与 `neg_rate` 的分母是 `pos+neg`，**排除中性**，且两者相加为 100%。
- `summary.total` = 去重后的 Claim 信号数(同回答同品牌同 semantic claim 只计 1 次,同 Attribute 下不同 Claim 各计一次);`pos_rate_cross_platform` 是各平台先算、再对**有信号的平台等权平均**的结果(无信号平台不补 0);`platforms_with_signal` 要一并展示,否则客户会以为等权值覆盖了全部平台。
- `claims.pos` / `claims.neg` 是**归纳后的观点组**：`label` 为 4–8 字中文短语，`count` 是该观点在本切片内的出现次数，`evidence` 每组只给**一条**最有代表性的句子并附 `region`/`platform`/`question_id`（面板上的「查看对应回答」据此跳转）。
- 归纳本身是全局做的；**每个切片按成员归属过滤后重算 `count` 并重选证据**，某切片里一条都不含的观点组不出现在该切片。
- `matrix` 是**品牌情感占比表**，不是「属性 × 品牌」矩阵：按品牌给正向情感占比与正负信号数；属性维度看 `theme_matrix`。
- `theme_matrix` 是**主题 × 品牌**矩阵（`themes` / `brands` / `matrix[theme][brand]`），与 `matrix` 并存的另一维度，别混用：
  - 单元格展示该品牌在该主题下的**正向情感占比**（`rate`，正向 Claim 信号 ÷ 正负 Claim 信号），不显示正负次数和代表描述（Suda 2026-12-14）。`pos`/`neg` 用于计算和排序；`top_attribute` + `top_dir` 是该主题下计数最高的 attribute，保留在数据层供下钻和诊断取证。
  - 主题取 claims 自带的 `theme`（geo-metrics 聚类 2 的产物），由 geo-metrics `theme_brand_matrix` 计算。
  - 展示颜色与情感总览条同一档位：≥80% 绿、60% 至 80% 褐、<60% 红，无数据 `—` 黑；主题列与非目标品牌表头黑，目标品牌高亮。
- `rows[].values` 与 `columns` 同序；`target` 为真的行是本品。末列「代表证据」要求句子明确点名该品牌且不含其他展示品牌，并优先取 60 字以上的完整句（标题式短句说明不了问题）。
- `by_brand` 按品牌给 `signal_total` / `positive_signals` / `negative_signals` / `pos_rate` / `pos_rate_cross_platform` / `platforms_with_signal` / `by_platform` / `by_attribute` / `by_theme`。切片里没有任何 claim 时是占位块，`by_brand` 只有 `positive`/`negative`/`pos_rate`（全 0 和「—」），没有 `metric_basis`。

**shopping**

- 由 core `compute_metrics` 产出（`metrics["shopping"]`，实现在 `geo_presales_core/shopping.py`），本层原样挂到切片上，不重算。口径以 `geo-metrics` 的统计范围契约「购物层指标」为准。
- `by_platform` 键是平台目录名（`chatgpt` / `overview` / `aimode` / `gemini`）。全部平台切片也只给逐平台结果，不合池。没有商品字段的平台进 `unsupported_platforms`，不出现在 `by_platform` 里。
- 比率字段都是 core 的 `{numerator, denominator, raw, display}` 结构，分子分母随值携带；分母为 0 时 `raw=null`、`display="—"`。
- `products` / `competitor_products_where_target_absent` / `merchants` 各截前 20 行；`target_products` 全量。
- 每个平台另有 `product_field_returned`(本切片里有没有回答带商品字段)。2026-11-07 起不再算商品、商家、商品卡份额和首位率（`products`、`target_products`、`merchants`、`target_offer_channel` 等字段已删）。
- `scope_answers` 是全部意图类型的有效回答（2026-11-23 起），商品卡触发率和商品卡提及率都在这批回答里算；`shopping_mode_rate_by_intent` 另给逐意图触发率，`all_intent_shopping_answers` 是全部意图里出卡的回答数，两者只作诊断。
- 进 HTML 时 `render_report.slim_for_html` 只保留购物商品卡模块要用的：每平台的触发数与触发率、目标品牌和配置竞品的商品卡提及率与平均位置；逐题下钻剥掉。另写 `meta.shopping = {enabled, basis, no_field_platforms}`（见 render-spec.md「购物商品卡模块」）。`sources` 另有 `official_citation_rate` 和 `rates`（类别、域名、页面的引用率），见 render-spec.md「引用模块」。

**意图类型切片**

- 题库有两种以上意图类型时，每个地区 × 平台再出一组「类型:X」切片（topic 位写 `类型:发现`），前端选了意图类型、没选主题时用。`meta.intent_topics` 给每类意图下的主题，`meta.type_topic_prefix` 是前缀。

**records**

- 每题一行。
- `discovery` 是布尔，取该题的诊断意图是否为 `discovery`；`target_in_question` 是布尔，取题面是否点名目标品牌（用与正文识别同一套别名匹配）；`mentioned` 是布尔，取目标品牌在该题的有效回答里是否出现过；该题在本切片无有效答案时 `mentioned` 为 `null`（与 `rank` 的 `—` 同步）。
- `mention_rank`（本题的提及率排名，按提及回答数在全部纳入对象里排并列名次，本品没被提到为 `—`）、`position`（本品被提到时的平均提及位置）、`citation_rate`（正文至少引用一次官网的回答 ÷ 有效回答）给问题明细用；`rank` 是旧字段（本品平均位置，没提到时写对象总数），保留兼容。
- 前三者原是内容规划「官网阵地」清单的取数判据（内容规划模块 2026-11-07 已从 HTML 删掉，字段保留）：**`(discovery || target_in_question) && !mentioned`** 才是内容缺口。理由是该题的目标品牌为被期待对象——发现题里用户没点名品牌，品牌本该争夺一席；题面点名目标品牌时，AI 说不出它的话就是缺口；而题面只点名竞品的评价题、以及只问品类选择标准的品类认知题不算。**不要**让渲染层去比 `intent` 的中文标签或 `mention_rate` 的百分比字符串。
- `sentiment` 仅情绪题有值，其余为 `null`。**该列是目标品牌口径**（目标品牌在该题该切片的正向 Claim 信号占比）；`—` 表示目标品牌在该切片无正负 Claim 信号，属正常空值，不是回填缺陷——发现题的回答常只罗列品牌（中性提及），评价题问竞品时目标品牌可能不在答案里。抽屉内「每个回答的逐品牌情感」是另一个功能（`details[key].sentiment`），两者定位不同。
- **`details[key].sentiment` 有提及门禁**：只列该回答里**有 Claim 信号**的品牌（`build_answer_sentiment` 按 `(question_id, region, platform)` 匹配判读结果），没提到的品牌不出现。聚合板块（主题矩阵、品牌占比条）是全批次统计，换展示品牌可整体替换；逐回答**不得硬塞**——客户中途换竞品的完整规则见 [客户中途换竞品](competitor-swap.md)。
- `mention_rate`/`share`/`citation_share` 是该题在该切片下的值。

## 口径来源

- 可见度、声量、平均提及位置、引用、机会分档：复用 `geo-metrics/scripts/geo_presales_core` 的 `prepare_answers` 与 `compute_metrics`。
- 可见度和引用统计覆盖所选切片的全部有效回答，不限发现题。情感样本按 geo-metrics `SENTIMENT_INTENTS`（发现、替代、对比、评估、信任）选题。
- 提及率、声量份额、平均提及位置、引用份额及正负向情感占比先按平台计算，再对有分母的平台等权平均。提及率分母是在同平台提到至少一个纳入品牌的有效回答数；声量份额分母是同平台全部品牌提及次数，每答每品牌最多一次。纳入对象 = 目标品牌 + 全部配置竞品 + 开放品牌词表命中的品牌。完整公式见 [统计口径契约](../../geo-metrics/references/metric-scope-and-copy-contract.md)。
- 正文为空的回答不进提及、引用及情感分母；AIO 返回成功但未触发概览时，仍算采集有效。
- `kpis.official_share`（引用份额）= 各平台指向目标品牌官网的引用次数 ÷ 同平台同切片全部引用次数，再对有引用的平台等权平均，分子分母都不去重；`sources.types`（来源类别）、`sources.domains`、`sources.pages`、`sources.official_pages` 的份额与它同分母、同样不去重。
- `kpis.official_citation_rate`（官网引用率）= 至少引用一次官网的有效回答数 ÷ 有效回答数；`official_citation_counts` 以 `分子/分母` 给出，无回答时为 `—` 与 `0/0`。按回答计票，与 `official_share`（按次数）和 `linked_mention_rate`（分母是被提及的回答）都不同。只供统计与下游读取，`render_report.slim_for_html` 会剥掉，不进售前 HTML。
- `kpis.linked_mention_rate`（带官网的提及率）= 在提及目标品牌的有效回答中，至少引用其官网一次的回答数 ÷ 提及目标品牌的有效回答数；`linked_mention_counts` 以 `分子/分母` 给出。未被提及时为 `—` 与 `0/0`。`competition_all[].linked_mention_rate` 是各对象按同一口径的小数值（无提及为 `null`）。它与 `official_share`（官网引用次数 ÷ 全部引用次数）分母不同、回答不同问题，不得互相换算。各平台给链接的方式不同，跨平台比较看平台切片，不拿「全部平台」切片的数去比单个平台。这三个字段只供统计与下游读取，`render_report.slim_for_html` 会把它们剥掉，不进售前 HTML。

**竞品情感矩阵（主题 × 品牌，渲染层规则）**：列顺序与情感占比条一致，按各品牌跨平台等权的正向占比从大到小（2026-11-27）；所有品牌在该主题都无信号的主题行不展示（整行「—」没有信息量）。引擎的 `theme_matrix.themes` 仍是全量主题，收行在 `report.js` 的 `renderSentimentMatrix` 做。
