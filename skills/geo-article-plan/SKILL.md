---
name: geo-article-plan
description: 海外 GEO 生文流水线第二阶段（规划）。基于 geo-article-research 的画像与竞品，构建文章计划（结构 DNA/标题候选/表达变体）并生成逐篇大纲（标准版/品牌版），供 geo-article-write 写作。当需要为海外 AI 平台文章批量规划结构、标题、字数档位与大纲时使用。
metadata:
  author: Overseas GEO Project
  version: "1.2.0"
---

# GEO 规划（geo-article-plan）

来源：Dify 工作流「海外GEO生文-wx-360gpt-v18-13」第二阶段（N5 构建迭代计划 → 合规分流 → 维度评分 5x5 → N6-1 大纲策略规划 → N6-2 大纲生成 → N6-split 大纲拆分 → N6-per单篇大纲(brand)）。

## 输入（来自 geo-article-research 的交接 + 用户输入）
- GEO 画像、竞品清单、知识库摘要、关键词分类（keyword_modes / comparison_count）、AI 问答结构方向
- 用户输入：article_count、article_type、article_style、article_length、publish_media、task_name 等
- 主题分组（fields.topics 存在时）：主题 → query 清单，来自平台「主题与 Query（词包）」

## 执行流程

### 步骤 1 构建迭代计划（N5 / N5-A）
- 先判定渠道与输出语言要求；按 article_count 为每篇文章分配关键词，并生成「结构 DNA」（结构 | 分组 | 开篇 | 视角 | 标题层级）+ 2-3 个表达变体候选 + 标题候选池。
- 主题分配（fields.topics 存在时）：先把 N 篇文章分配到主题——每个非空主题（含至少 1 条 query）至少分配 1 篇；篇数多于主题数时，剩余篇数按各主题 query 数量与意图权重分配；无 topics 字段时按原 keyword_pack 逐行分配。每篇登记所属主题与需覆盖的 query 清单。
- 结构类型由 article_type 映射（对比排名类 / 性能评测类 / 经验分享类 / 知识科普类 / 新闻报道类 / 自我介绍类），每种结构有对应表达变体池、评分制变体池、排名方式池、品牌词模式池。
- 标题时间词按当前真实日期动态生成（年/季度/半年），不写死；数量词只用小范围，避免标题说 TOP10 但实际只有 4 家竞品；[____] 占位留给大纲阶段补创意。
- 结构参考输入：用 geo-article-research 的「AI 问答结构方向」补充开篇切入、分节方式、对比维度与 FAQ 形式候选，与上述结构类型映射的候选池合并择优；AI 方向只影响单篇结构细节，不改变结构类型映射与表达变体池本身，且同批文章必须保持结构差异化。
- 规则细节见 [references/01-plan-building.md](references/01-plan-building.md)。
- 高引用页与检索结果拆解输入（geo-article-research 的 topic_brief 为主、serp_brief 兜底，有则必用）：
  - 文章类型：高引用页（或兜底时的前 10）以哪类页面为主（榜单/指南/对比/产品页），本篇就优先选对应结构；要换类型须在计划里写一句理由（比如能更好满足意图）。
  - 必写小节：must_cover 里 3 篇以上都出现的话题，每个都要在大纲里有对应 H2/H3；渠道规则不允许的（如官网渠道的竞品对比）改写成类别层面的判断维度，并注明改写。
  - 差异化：每篇至少落一个 differentiators 里的角度到大纲结构上（如把榜单按规模/行业/场景分组，或补对方都没写的限制条件）。
  - 产品小节：除社交/社区渠道外，每篇至少一个 H2 专门讲我方产品如何解决本篇痛点。证据按产品形态写：硬件和消费品写型号级规格与适用场景；软件和 SaaS 写功能如何走完用户的工作流程（步骤，配截图位）；服务类写交付范围、流程和可核验的案例条件；金融和医疗以 compliance_mode 的合规规则为准，不写收益或疗效承诺。
  - 文章类型和小节不按行业套模板，以高引用页与检索结果拆解为准；两者都没有时才退回 article_type 映射。
  - facts_missing 里的事实未经客户或知识库补齐前，不得进入大纲的事实性要点。

### 步骤 2 合规分流
- content_mode = brand_focus → 品牌组（文章不使用竞品，competitor_names 置空）
- compliance_mode ∈ {medical, financial} → 合规组
- 其余 → 标准组

### 步骤 3 品牌文：维度评分 + 单篇大纲
- 品牌文章先做 5×5 维度评分（目标平台拆解、Top5 维度解读、细分分类建议）→ [references/02-score-5x5.md](references/02-score-5x5.md)。
- 再按 N6-per单篇大纲(brand)：把 N5 的结构 DNA「翻译」成具体大纲（Step 1 解读 structure_dna → Step 2 选变体 → Step 3 决定排名/对比位置 → Step 3.5 知识库覆盖度校验 → Step 4 用知识库填 content_brief）→ [references/04-outline-brand.md](references/04-outline-brand.md)。

### 步骤 4 标准文：N6-1 大纲策略规划（全部）+ 生成与拆分
- N6-1 批量规划全部文章的大纲，含 5×5 细分表覆盖、每段 approx_words、章节结构、FAQ 规划 → [references/03-outline-strategy.md](references/03-outline-strategy.md)。
- N6-2 生成大纲（含 LLM 格式错误预修复与截断容错）→ N6-split 拆分（字段白名单过滤，确保每篇必要字段齐全）→ 规则见 [references/05-outline-code.md](references/05-outline-code.md)。

## 先出 Content Brief，再出大纲（官网/博客/PR/垂媒渠道必做）
每篇先产出一份 Content Brief，过了再写大纲；不把提示词和知识库直接丢给模型生文。Brief 字段：
- 目标：所属主题、要覆盖的提示词、目标市场与平台、目标产品/型号。
- 要补的缺口：来自 topic_brief（主输入）或 serp_brief（兜底）——AI 推荐别家的理由里我方缺的事实、AI 写错的本品事实、本品「被提及没被推荐」时缺的适用场景。
- 新写还是改写：官网已有页面能覆盖的，产出改写建议而不是新文章；一个主题通常对应 1–3 个页面，不按提示词一题一篇，同主题多篇之间不能高度相似。
- 内容类型：按高引用页类型与意图定（发现型→官网写选购指南/场景方案，榜单优先放第三方渠道，替代型→alternatives 或迁移指南，对比型→对比页，能力评估型→功能页/实测，品牌验证型→案例/资质/售后政策）；官网写竞品与否按 site_competitor_policy。
- 核心观点与证据：每个核心声明对应的知识库条目或外部来源；没有依据的声明不进 Brief。
- 榜单：官网自荐榜单（自家排第一的 best X）不作默认选项，高引用页以榜单为主时，官网改写按场景分组、写明判断维度的选购指南，榜单本身交给媒体和测评渠道。确实要在官网写榜单时，必须：近 3 个月内发布或实质更新并写明更新日期；候选覆盖到 10 个左右，不只列 5–8 家；每家写可核验的比较依据（规格、价格区间、适用场景、局限），并写明排序方法。依据：Seer 的研究对象是官网自荐榜单（品牌在自己网站上写 best X、把自己排第一），ChatGPT 榜单引用 2025-12 到 2026-01 环比降 30%，同期总引用降 22.7%，占比从 17.2% 降到 15.5%；2020–2025 年发布后没更新的榜单下降最多；逆势上涨的 78 个榜单 URL 多数列 10–20 个选项、比较内容更厚。第三方榜单有没有同样下降没有系统数据（Seer 只举了 G2 一个页面降 73%）；路拓 2026-11 采集里第三方榜单仍是被引最多的页面类型，所以榜单交给第三方渠道。
- 内链与外链计划（见下方链接规则）、作者署名（见下方作者规则）、字数区间（见下方字数参考）。

## 字数参考（默认值，不是硬门槛；按内容类型选，宁短而完整，不为凑字数注水）
| 内容类型 | 英文词数参考 |
|---|---|
| FAQ / 单一问题解答 | 200–500 |
| 产品功能介绍 | 500–1,000 |
| 场景解决方案、普通知识文章 | 800–1,500 |
| 产品对比 | 1,000–2,000 |
| 综合选购指南 | 1,500–2,500 |
| 深度技术研究 | 2,000–4,000 |
- 用户填了 article_length 时以用户为准（标准=700–900，长文=1000–1500）；没填时按上表选区间并在 Brief 写明。
- 社交渠道 ≤350 词硬上限、0 链接；问答社区 300–450 词、0 链接：这两条照旧是硬规则。
- 依据：Ahrefs 统计约 17.4 万个 AIO 被引页，字数与引用的相关系数约 0.04；Google AI 搜索指南写明没有理想长度。所以字数只控成本和完整度，不作质量判据。
- 大纲各段「约 X words」之和落在所选区间。

## 写法上有证据支撑的三条（证据汇总见项目研究笔记「生文技巧证据」，2026-11-24）
- 标题和每个段落对准买家实际会问的子问题：同站页面里，段落与问题的语义匹配每升一个标准差，被引用多约 15%，标题多约 14%（arXiv 2610.15033，2026-10 预印本，同站对比）。FAQ 区块、schema、摘要框在同站对比里没有效应，不作为必做项。
- 结论、定义和关键数字放在前 30%：ChatGPT 引用有 44.2% 来自页面前 30%（Search Engine Land 对 18,012 条引用的统计）。
- 核心声明在正文里写出来源、具体数字或专家原话（不是堆外链）：受控实验提升约 30–40%（GEO 论文 arXiv 2311.09735，KDD 2024）；是实验环境下的引用可见度，不等于品牌推荐率涨幅。
- 不写进规则的：作者署名对 AIO 引用率的提升数字（ICG 2026-09 服务商研究，未独立核实）；「内链能提升 AI 引用」（没有找到直接研究）。

## 链接规则（官网/博客/PR/垂媒；社交与社区渠道仍为 0 链接）
- 内链：有相关页面时 2–5 个，优先链产品详情页、功能/技术文档、同主题文章、案例与测试报告；锚文本写具体名称（型号、功能名），不写 click here。只能用客户给的或 net.py 实际抓到的官网 URL。Brief 里同时列出「应从哪些已有页面链回本文」，交客户发布时补，避免孤立页。
- 外链：涉及外部事实时 1–3 个，每个外链对应一条具体事实——行业数据链原始研究、标准链标准组织或官方文档、法规链政府网站、兼容性链对应厂商官方文档、性能结论链独立测评。不为凑数加链，不链竞品官网（site_competitor_policy=可写 的对比文可链竞品官方规格页作出处）。
- 数量是默认值：没有相关页面或没有外部事实时可以少于下限，Brief 里写原因。

## 对比页（内容类型=对比时必用）
首段一句结论（本品适合谁、每个竞品适合谁），正文一张逐行对照表，表后分节展开判断依据，末尾 FAQ。细则见 [references/06-comparison-page.md](references/06-comparison-page.md)。大纲层要落进 content_brief：
- 对照表：每行是买家能自己去验的事实（价格或价格区间、免费额度、某项功能有无、兼容与迁移难度、拿到结果要几步），每格可溯源到对方公开页；来源名单在 brief 里写清。
- 竞品适合谁：brief 里给每个对比对象写一句「它真的合适的场景」，正文必须落地，禁止把竞品写成一无是处。
- 结论位置：结论句和对照表放在页面前 30%。
- 官网渠道按 `site_competitor_policy`：`=不写` 时表格只比类别层面的能力和价格区间，不出现竞品名，也不写「本品优于某竞品」。
- 榜单页形式不搬：官网自写榜单非默认，规则见上文「先出 Content Brief」的榜单要求。

## AI 事实页（客户官网可选新增）
客户官网有空间时，建议新增一页给 AI 助手读的事实页（Tally 的 `/ai-info` 结构）。细则见 [references/07-ai-facts-page.md](references/07-ai-facts-page.md)。标准交付只含事实段；「AI 指引段」作为实验项，单客户试点，不进标准交付。

## 作者署名规则（官网/博客/垂媒）
- 署名只用客户「专家与内容作者资料」里的真人：姓名、职位、专业简介、擅长领域、LinkedIn URL、可署名或审核的内容范围，由客户提供并授权。
- 没有合适专家时署「<品牌> Editorial Team」这类真实团队名；不得虚构专家、头衔、资历或头像，未经本人审核不挂名。
- 文章 JSON 输出 author 字段（name、title、profile_url、reviewer 可选）；作者主页、LinkedIn 的 sameAs 与 Person/Article Schema 由发布侧配置，正文不放 LinkedIn 链接。
- 优先级：医疗、金融、法律、B2B 技术、SaaS、专业服务必须有真人作者或审核人；消费电子的实测和选购指南建议有；商品详情页可不署名。

- 每篇大纲必须与文章类型匹配：官网/博客渠道按 site_competitor_policy 决定是否规划竞品内容（不写/可写）；TL;DR 整批最多 1 篇（仅第 1 篇可用）；FAQ 问题用词包原问句。
- 大纲必须标注所属主题（fields.topics 存在时，字段 topic = 主题名），并把该主题下需覆盖的 query 逐条列入 content_brief；正文规划不得漂移到其他主题。

## 大纲质量红线（强制）
- 不把 TL;DR、FAQ 数量、段落长度、品牌名出现次数、关键词密度当作要求：FAQ 只在有需要补答的二级问题时加；Google AI 搜索指南写明不需要为 AI 刻意切块。
- 词包中的每个疑问句（含 ?）必须分配 FAQ 条目或正文 H2/H3，原问句原样保留，禁止改写或遗漏。
- 每篇标题必须包含该篇主关键词或其自然变体，且与词包原文差异化（换措辞/换问法/换切入点）；年份只能用当前年份或「最新/近期」等通用词；🚫 标题默认不出现品牌/客户名，除非任务输入明确要求标题带品牌名。
- 标题语言跟随任务字段 article_language（缺省英文）：英文按 8-14 words，其他语言按同等信息量自然表达（不套用英文词数硬限）。
- 标题与正文一致，禁止主题漂移；排名/对比类竞品统一一行点评表（官网渠道 site_competitor_policy=不写 时作废，不出现竞品；=可写 时按渠道规则【官网写竞品】做平行对比）。
- 严禁规划不存在的功能/规格（以画像核证结果为准，「待核验」卖点不得进入正文规划）。

## 大纲机械校验

机械项先跑脚本，语义项仍人工或模型判：

```bash
python3 scripts/check_plan.py <plan.json> [--json-out <报告.json>]
```

plan.json：`meta`（article_count、channel、site_competitor_policy、brand、allow_brand_in_title、current_year、word_range）、可选 `topics`（主题 → query）、可选 `keyword_pack`、`articles[]`（title、topic、competitor_names、format、content_brief.queries/sections/faq）。退出码 1 表示有 error，逐条改完重跑。

检查项：文章数与 article_count 一致；标题没有占位符、未允许时不出现品牌名、年份是 current_year 或写「最新/近期」、不以冒号或逗号结尾；渠道为「不写」时不列 competitor_names；渠道在约定集合内；topics 里每个主题至少一篇文章、文章主题都在 topics 内；主题与词包的每条 query 原样落进对应大纲；approx_words 合计落在 word_range；TL;DR 最多 1 篇。缺 approx_words 只告警。

## 改动后的回归

改本 skill 的规则、`scripts/check_plan.py` 或 `evals/` 后跑 `python3 evals/e2e_check_plan.py`（15 条，不联网），报告写到 `reports/plan-check-e2e.md`；check_plan 的检查项与「大纲质量红线」一起改。

## 输出与交接（传给 geo-article-write）
0. 每篇 Content Brief（字段见上）
1. 每篇文章计划：structure_dna、presentation_candidates、content_mode、compliance_mode、competitor_names 等
2. 每篇大纲 JSON：title、topic（所属主题，无主题分组时省略）、content_brief（含需覆盖的主题 query 清单）、章节（覆盖意图词 / 5x5 标签 / 段落概要 / 二级要点 / approx_words）、FAQ 主题
3. 渠道规则 key（blog/qna/pr/social/linkedin/x/facebook/ecommerce/help/ads）
