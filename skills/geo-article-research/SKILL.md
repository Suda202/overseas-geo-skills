---
name: geo-article-research
description: 海外 GEO 生文流水线第一阶段（调研）。输入词包、企业/产品资料与知识库，输出关键词意图分类、GEO 画像与已验证竞品清单，供 geo-article-plan 规划文章。当用户要求面向海外 AI 平台（GEO）批量生成文章、先做关键词分类/用户画像/竞品调研时使用。
metadata:
  author: Overseas GEO Project
  version: "1.1.0"
---

# GEO 调研（geo-article-research）

来源：Dify 工作流「海外GEO生文-wx-360gpt-v18-13」第一阶段（N1 代码预处理 → 知识库检索 → N2 关键词分类 → N4 GEO 画像分析 → N3na 竞品研究）。本 skill 只做分析和数据准备，不写文章。

## 输入变量（全流水线共用）

| 变量 | 含义 | 必填 |
| --- | --- | --- |
| keyword_pack | 词包（段落） | ✅ |
| company_name | 企业名称 | ✅ |
| industry | 行业 | ✅ |
| ent_dataset_id / prod_dataset_id | 企业/产品知识库 ID | ✅ |
| task_name | 任务名 | ✅ |
| article_count | 文章数量 | ✅ |
| company_intro / core_qualifications / awards / advantages | 企业简介/核心资质/获奖/优势 | 选填 |
| product_info | 产品信息 | 选填 |
| task_description | 任务描述 | 选填 |
| publish_media | 发布媒体（决定渠道规则） | 选填 |
| article_type / article_style / article_length | 文章类型/风格/长度档位 | 选填 |
| known_competitors | 已知竞品（客户填写时一律以客户为准） | 选填 |
| site_competitor_policy | 官网/博客文章能否写竞品：可写 / 不写；可附禁写竞品名单 | 选填 |
| engines | 目标海外 AI 平台 | 选填 |
| zhishi_custom_id | 营销知识库 ID（可选知识源） | 选填 |
| diag_dir | 该客户缺口诊断目录（geo-presales-report-builder）（有采集数据时填，步骤 3.4 用） | 选填 |
| authors | 专家与内容作者资料：姓名、职位、专业简介、擅长领域、LinkedIn URL、资质、可署名或审核的内容范围（客户提供并授权） | 选填 |
| site_pages | 官网已有相关页面 URL 清单（内链与新写/改写判断用；没给时用 net.py 抓官网 sitemap） | 选填 |

知识库检索对应原工作流的 360 RAG 接口；本环境中若资料以文件/文本提供，直接读取文件内容代替检索。

## 执行流程

### 步骤 1 预处理与知识库合并
- 输入归一化（article_type 兼容"对比排名/对比排名类"等写法）、提取地域、判定 content_mode（brand_focus / comparison / experience / knowledge / auto）。
- 检索企业知识库、产品知识库、营销知识库，并做一次企业资料联网搜索；全部按标签合并去重成一份结构化摘要。
- 知识库补充规则：当企业/产品知识库信息不足（检索为空或关键事实缺失）时，允许用内置 WebSearch 核实企业官网、政府/行业登记、权威公开资料（成立年份、资质认证、产品参数、服务范围、联系方式口径等）；核实的每条数据并入结构化摘要时必须标注「web_verified + 来源URL」，且不得覆盖知识库已有数据。
- content_mode 判定：公司名出现在词包或品牌意图信号占比 ≥30% → brand_focus；对比排名类/性能评测类 → comparison；经验分享类 → experience；知识科普类/新闻报道类 → knowledge；未识别 → auto。
- 规则细节见 [references/08-preprocess-and-kb.md](references/08-preprocess-and-kb.md)。
- site_competitor_policy 未填时由本步判定并交客户确认：看检索结果拆解里同品类竞品官网有没有自己发 vs / alternatives / 带竞品的榜单页（软件和 SaaS 普遍有，硬件和消费品常见不写），有则判「可写」、没有则判「不写」，写明依据（举出 1–2 个竞品官网页面 URL）；客户确认前按判定值生成，确认后以客户为准。

### 步骤 2 关键词分类
- 逐个分析词包关键词的搜索意图类型：brand_focus（品牌词）/ comparison（对比词）/ ranking / review。
- 主题维度（fields.topics 存在时）：词包 keyword_pack 已由主题下全部 query 合并；先按主题分组归类（每个主题的 queries 为一组），再逐条分析意图；分类与画像输出必须保留「主题 → query 清单」分组结构，交接给 geo-article-plan。
- 统计 classification_count / brand_count / comparison_count；comparison_count=0 时后续跳过竞品流程。
- 提示词原文见 [references/01-keyword-classification.md](references/01-keyword-classification.md)。

### 步骤 3 AI 问答结构提取
- 触发条件：收到 keyword_pack 即执行，无其他前置；词包为空或无有效关键词时，输出空结构方向并注明原因。
- 用词包关键词（带上行业/地区上下文）构造自然问题，优先直接调用 ChatGPT 对话接口提问并拿回答（技能目录内 scripts/ask_chatgpt.py，配置见 [references/10-chatgpt-api-config.md](references/10-chatgpt-api-config.md)）；接口未配置或调用失败时，退回内置 WebSearch 联网检索 AI 平台公开回答，并在输出注明；海外市场用英文或当地语言提问。
- 提取「竞品文章内容结构方向」：AI 回答的开头切入、分节方式、对比维度、清单/FAQ 形式、结尾方式，以及被引用文章的结构方向（标题层级/段落组织/切入点）。
- 结构方向只作参考，不是固定模板：与原生文规则冲突时以原生文规则为准，并在输出中说明未采纳的点。
- 规则细节见 [references/09-ai-answer-structure.md](references/09-ai-answer-structure.md)。

### 步骤 3.4 高引用页与推荐理由拆解（主输入，有采集数据时必做）
- 前提：该客户有 geo-monitoring 采集并跑过 geo-presales-report-builder 的缺口诊断（至少 `layer_readings.py`；有 `labels/` 与 `page_gap.py` 产物时信息更全）。
- 跑 `python3 -I scripts/topic_citation_brief.py --diag <诊断目录> --out <诊断目录>/topic-brief`，按主题输出：被引回答数排前的页面（平台、官网/竞品站/第三方、页面类型、本品与竞品在不在页上）、AI 推荐各品牌的原句、本品标注分布、AI 写错的本品事实。
- 读法与动作：
  1. 页面类型 → 本主题该产出什么内容形式（高引用页以榜单为主就写榜单或场景选购指南，以商品页、规格页为主就先补产品详情页，以社区为主就转站外渠道，不在官网硬写）。
  2. 推荐理由原句 → 必写事实清单：竞品被推荐的理由里，每条对应我方能拿出的事实（型号、参数、场景），知识库没有的列入 facts_missing 交客户确认。
  3. 本品在高引用页上 → 我方被提及但没被推荐时，重点补「适合谁、在什么场景下」的理由句；不在页上 → 记为站外工作（媒体、测评投放），官网文章解决不了。
  4. 事实错误 → 必须在对应文章里写出正确值（价格、系统版本、规格），并在产品页同步。
- 判断这篇写不写、写在哪：按主题归纳缺口，一个主题通常对应 1–3 个页面（产品详情页、场景指南、对比/测评），不按提示词一题一篇；已有官网页能改的优先改，不新开相似页面。

### 步骤 3.5 检索结果拆解（SERP 分析，兜底：没有采集数据，或高引用页抓取成功不足 3 个时）
- 定位说明：Google 前 10 与 AI 引用重合度低且在下降（Ahrefs：AIO 引用 37.9% 在同词前 10，ChatGPT/Gemini/Copilot 平均约 12%），所以这一步只用来找买家的子问题和对手都写了什么，不当成「照着前 10 写」。
- 目的：定每篇文章「必须写到的小节」和「能拉开差距的角度」；不用于选词（选词归 geo-prompt-selection-builder）。
- 搜什么：优先用 AI 真实发出的检索词（采集数据里 ChatGPT `search_model_queries`、Grok `tool_usages`，有 geo-monitoring 采集目录时取）；没有采集数据时用该篇主关键词。每篇 1–2 个查询，`net.py search "<词>" --gl <市场国家码> --hl <语言>`。
- 看什么（取前 10 条自然结果，正文用 `net.py fetch` 一次传齐）：① 页面类型与来源（榜单/指南/对比/产品页；直接竞品、媒体还是相邻品类）→ 决定文章类型；② 3 篇以上都出现的小节或话题 → 列为必写小节；③ 各页做得好与做得差的地方 → 列为差异化角度（更细的分类、更具体的参数、对方没写的限制条件）；④ 一句话归纳搜索意图。
- 与 AI 引用页交集：有缺口诊断产物时，把它列出的 AI 引用页与前 10 取交集，交集页面最优先对标；AI 推荐别家的理由句里出现、而我方资料缺的事实，列入「待补事实」交给知识库或客户确认，不得自行编造补齐。
- 输出 `serp_brief`（每篇一条）：query、page_types、must_cover（话题 + 出现篇数）、differentiators、intent、overlap_with_ai_citations、facts_missing。
- 只作结构参考：竞品文章的事实不得搬进我方正文；与渠道规则冲突时以渠道规则为准（例如官网渠道不写竞品，即使前 10 都是竞品对比，也只取判断维度）。

### 步骤 3.6 专家补充问题清单（可选，有客户对接人时）
- 依据 serp_brief 为每篇生成 3–6 个要问客户内部专家的问题，分三类：买家痛点（这个话题下客户遇到什么问题）、必写小节上我方的观点、产品如何解决以及与竞品的不同。
- 客户答复并入知识库摘要，标注来源「客户访谈 + 日期」，优先级等同客户输入；没有答复的问题不阻塞流程，写作时该点只写类别层面的判断标准。

### 步骤 4 GEO 画像分析（8 步，防幻觉核心）
严格按顺序执行 8 步：核心产品提炼 → 关键数据点提取 → 行业参考数据锁定 → 用户画像构建 → 搜索场景与询问问题 → 材质性能参数提取 → 关键词意图分析与文章类型权重建议。
- 数据优先级铁律：营销知识库 > 客户输入 > 已有知识，严禁编造；关键数据点必须来自知识库，下游文章原样引用。
- 提示词原文见 [references/02-geo-profile.md](references/02-geo-profile.md)。

### 步骤 5 竞品研究
1. 离线候选：凭训练记忆中真实存在的同行生成 5-8 家候选（宁可少列、绝不编造；客户已填已知竞品时以客户为准；必须同行业、同梯队、同业务模式）→ [references/03-competitor-offline.md](references/03-competitor-offline.md)。
2. 联网搜索：用内置 WebSearch 逐条核实候选与证据 URL（原工作流调 360 API，规则不变）→ [references/04-competitor-search.md](references/04-competitor-search.md)。
3. 双路合并与去重：离线候选 + 联网结果按名称归一化合并，信息完整度择优，排序优先级 = 客户白名单 > 双路命中 > 仅联网 > 仅离线 → [references/06-competitor-dedupe.md](references/06-competitor-dedupe.md)。
4. 单候选逐个联网校验，确认机构真实存在 → [references/05-competitor-verify.md](references/05-competitor-verify.md)。
5. 竞品详情：按维度问卷依据可引用来源填写每个竞品真实信息，无来源不写，供下游生文引用 → [references/07-competitor-details.md](references/07-competitor-details.md)。

## 硬性约束
- 输出语言：以任务字段 article_language 为准（缺省英文）的硬性要求（Output Language Override），交付给下游的正文相关材料必须为该语言的自然表达；分析类中间产物按各提示词原文要求执行。
- 防幻觉：所有数据点必须可溯源（知识库/搜索/客户输入），标注置信度；训练记忆只用于提出待核实线索，不得作为事实来源。
- 知识库不足的联网补充：只许核实与补齐企业/产品的公开事实，禁止用搜索结果改写知识库已有数据；与知识库冲突时一律以知识库为准，无法裁决的标「待核验」。
- 联网搜索最小词数：每次调用 web_search 时 search_query 必须由至少 3 个实质词构成（如「品牌名 + 业务/品类 + 地区/行业」），禁止 1-2 词极短查询；查询过短易搜到无关信息，宁可多带定位词再搜。
- 联网通道（本项目实测，覆盖本文件与 references/ 下所有「内置 WebSearch / web_search」表述）：内置 WebSearch/WebFetch 经当前网关必报 400（错误码 10137），不要反复重试。按序改用 `shared/scripts/net.py`：① 取网页 `net.py fetch <url> [<url> ...]`（多个 URL 一次传、并发取；直连被拦时脚本自动走 Scrapeless 付费代理，再退 Wayback，被拦页面不要再试 `render`）；② `fetch` 提示「可能是 JS 渲染页」时才用 `net.py render`（无头 Chrome，免费）；③ 搜索 `net.py search`（Scrapeless 付费，控制批量）；④ 只有登录态内容才走 `web-access` CDP。前三级都不通且不需要登录态时停下回报，不转 CDP。顺序按耗时和成功率排，不按免费付费排（2026-11-09 实测见选词 skill CHANGELOG 2.60.1）。references 里保留的原提示词（如「只信 web_search_records 返回内容」）判据不变，只是执行工具换成上述通道。
- 竞品铁律：不编造机构、不跳出同梯队、不把客户本身列入竞品、证据 URL 必须真实。
- AI 问答结构方向只作参考：AI 回答与被引用文章的内容、URL 必须真实来自本次接口调用或联网检索，严禁编造；结构方向严禁覆盖数据优先级铁律，与原生文规则冲突时以原生文规则为准。

## 输出与交接（传给 geo-article-plan）
1. 关键词分类结果（keyword_modes + comparison_count，JSON；fields.topics 存在时含「主题 → query 清单」分组结构）
2. AI 问答结构方向（词包问题 → AI 回答要点 → 被引用竞品文章的结构方向 + 冲突标注，JSON）
2.5 topic_brief（主题高引用页、推荐理由原句、本品标注、事实错误）；serp_brief（兜底时）；专家问题清单（如有）
3. GEO 画像（8 步结果：核心产品、关键数据点、行业参考数据、用户画像、搜索场景与问题、材质性能参数、文章类型权重）
4. 已验证竞品名单（含置信度/证据 URL/核心业务/详情问卷）
5. 合并后的知识库摘要（企业 + 产品 + 营销）
6. 预处理产物：content_mode、region、site_competitor_policy（含判定依据与是否已经客户确认）、task 描述等
