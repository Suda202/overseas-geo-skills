---
name: geo-presales-report-builder
description: This skill should be used when running the full overseas GEO presales flow end to end (evaluation Case → Prompt generation → Scrapeless collection → crawl integrity → sentiment → HTML report, or resuming it from any intermediate stage; it owns the stage order and tells you which skill to invoke at each pause point — 售前全流程、跑售前报告、从采集目录续跑) and when generating a customer-facing overseas GEO HTML report — the presales diagnosis report or the after-sales trial / formal baseline report, which since 2026-11-20 are one template (single-file HTML, the Botslab G980H template; baseline inputs are prepared by scripts/prepare_baseline.py from multi-round collection directories) — directly from Scrapeless crawler collection data plus a Case record, covering visibility (with the comparison-prompt win rate), shopping product cards, citations, sentiment and per-question detail with multi-select language / region / platform / intent type / topic / tag filtering; Query Fan-outs show a Chinese translation when `meta.fanout_zh` is present; the shopping and sentiment modules are hidden automatically when the data has none. Also owns GEO gap diagnosis (merged from geo-gap-diagnosis 2026-12-14): reads a collection into seven layers, labels recommendation status and brand fact errors, finds page gaps, produces the optimisation-opportunity table, rates competition / optimisation difficulty per Prompt and Topic, and prepares and checks the report's 诊断与行动 module — use for 「为什么提及率低」「该优化什么」「缺口诊断」「竞争难度」「优化难度」「哪个主题好做」, also after-sales without a report. Do not use it to define metric calibers or brand recognition (geo-metrics), to collect answers or check crawl integrity (geo-monitoring), to pick or write Prompts, or to write content itself.
metadata:
  author: Overseas GEO Project
  version: "3.5.1"
---

# 海外 GEO 售前诊断报告生成

本文件只写现行规则。规则的来历和被取代的旧规定见 [CHANGELOG.md](CHANGELOG.md)，案例细节见 [案例备注](references/case-notes.md)。

## 负责什么／不负责什么

负责：售前全链路编排（Case → 生词 → 采集 → 报告，从任一中间阶段续跑，每个暂停点请哪个 skill 出场，见 [presales-flow.md](references/presales-flow.md)；2026-12-11 并入原 `geo-presales-pipeline`）；把「采集目录 + Case 记录」变成一份可直接给客户看的单文件 HTML 报告。读取 Scrapeless 采集 JSON、按国家/平台/主题切分、复用后端指标管线算全部指标、渲染 HTML；缺口诊断——七层读数、推荐与事实标注、页面缺口、优化机会表、竞争与优化难度、报告的「诊断与行动」（流程见 [gap-diagnosis.md](references/gap-diagnosis.md)；2026-12-14 并入原 `geo-gap-diagnosis`，售后不出报告时也从这里进）。

不负责：采集和采集数据的可信度校验（走 `geo-monitoring`，本 skill 的前置步骤）、情感判读的规则（走 `geo-metrics`）。

**所有报告用同一个模板。** 售前诊断报告（每题每平台 3 次，售后试跑也是这份报告）和售后正式基线报告（7 次）是同一套渲染，只差 Case 里的「报告类型」「报告标题」和每题次数。基线报告的输入准备与流程见 [baseline-report.md](references/baseline-report.md)。

- 模板文件：`assets/report.js`、`assets/report-engine.js`、`assets/report-extra.css` 与 `scripts/render_report.py`。样板是 Botslab G980H 的售前报告预览（项目内评测数据目录）。不为某个客户另做一版模板。
- 模块顺序：数据筛选 → 核心洞察 → 可见度 → 购物商品卡 → 引用 → 情感 → 附录 问题明细。没有商品卡或情感数据时，对应模块和散在各处的数据一起不出，后面的模块顺延编号（规则见 render-spec「模块显隐」）。

各模块的默认显隐：

- **购物商品卡**：开关先看命令行 `--shopping-cards`；没传时读题库 `config.shopping_cards`（`--case` 给 v8 题库时由 run_pipeline 带入 Case「商品卡」，任一产品线为「开」就开，「试跑后定」按关并警告）；都没有默认关。开了还要本次采集至少有一张带目录的商品卡。
- **基线报告**：情感必出；默认不出购物商品卡、竞争与优化难度、诊断与行动三块，要出在 config 的 `extra_modules` 里写明。要出诊断，`extra_modules` 写 `diagnosis`。
- **诊断素材**：数据统计（阶段 2）完，流水线自动跑读数、只改官网的障碍、竞争与优化难度和素材包，写到 `<out-dir>/diagnosis-prep/`（阶段 2d）；售前诊断报告总是跑，正式基线写了 `extra_modules: diagnosis` 才跑。
- **竞争与优化难度**：给了 `--difficulty`（`scripts/difficulty.py` 的输出）时多出这个模块。`scripts/attach_difficulty.py` 只把档位写成品牌方看得懂的话，不重新判（render-spec「竞争与优化难度」）。
- **诊断与行动**：售前诊断报告必带诊断。`--diagnosis` 是分析师按 [diagnosis-writing.md](references/diagnosis-writing.md) 写的 `diagnosis.json`，缺了流水线在阶段 5d 暂停，并给出 2d 素材包的位置；确实不出加 `--allow-missing-diagnosis "<理由>"`。有诊断时出「诊断与行动」模块，核心洞察、可见度、购物商品卡、引用、情感五个模块末尾各加一张「诊断」卡（商品卡模块不出时这张也不出），作为该模块唯一的结论，模板里没有别的结论卡。

## 开始前读取

0. [售前全链路](references/presales-flow.md)——**从 Case、题库或采集目录开始跑售前报告时先读**：从哪一段进、采集参数、暂停点指挥表、完成标准。
1. [多市场实施的坑清单](references/multi-market-pitfalls.md)——**一条报告覆盖多个国家或两条以上产品线时先读**。题库按市场写的重复提示词、采集文件命名、配置竞品按产品线挂、问题明细的地区过滤、单平台结论、域名判读与商品卡字段完整度，都在这份里。
2. [数据接口契约](references/report-data-contract.md)——数据层与渲染层之间唯一的接口，改动任何一侧前必须先读。
3. [渲染规范](references/render-spec.md)——正文/pill/表格/商品卡的渲染规则、部署体积陷阱与验证方式,改 `report.js`、`report-extra.css` 或 markdown 转换前必读。
4. [重跑与产物卫生](references/rerun-and-artifact-hygiene.md)——修复抽取器/清洗器/渲染器或替换已交付报告时必读；规定隔离重跑、labels 安全迁移、残留扫描、旧新对账与快照验收。
5. [客户中途换竞品](references/competitor-swap.md)——换展示竞品时聚合板块与逐回答的两条规则,客户中途提出换品牌时先读。
6. [跨 skill 规范映射](../shared/canonical-intent-mapping.md)——诊断意图与客户标签的唯一权威词表。
7. `geo-monitoring` 采集完整性检查的产出（前置步骤，见执行流程第 0 步）。
8. [缺口诊断](references/gap-diagnosis.md)——**写「诊断与行动」、判竞争与优化难度、做售后优化机会表时先读**；规则 [diagnosis-rules.md](references/diagnosis-rules.md)，写法 [diagnosis-writing.md](references/diagnosis-writing.md)。

## 输入

| 输入 | 必需 | 说明 |
|---|---|---|
| 采集目录 | 是 | `<collect>/scraper.<platform>/<REGION>/<NNNN>.json`。区域目录名不限，按实际存在的读。新采集用 `geo-monitoring/scripts/collect_answers.py`（项目唯一采集实现，直连 Scrapeless API，`--dry-run` 先报调用量；平台网关地址用 `SCRAPELESS_BASE_URL` 配置），用法见 [presales-flow.md](references/presales-flow.md)「第 3 步：采集」 |
| 题库 CSV | 是 | 至少含 `query / question_zh / topic / diagnosis_intent / tags / question_types`，行序即题号 |
| Case 记录 | 是 | 品牌、官网域名、配置竞品及其域名（数量不限，可用「竞品 N 主题」按产品线各挂）、品类、商品卡（`"开"` / `"关"`，或选词题库的 `[{product_line, status, basis}]`；判法照选词：消费类实体商品开，软件/SaaS/服务/房地产关，工业工程类售前关。手写 Case 也要写，不写按关并警告） |
| 品牌词表 | 建议 | 开放品牌集，决定声量份额分母的覆盖度 |
| 域名类别缓存 | 建议 | 引用来源分类，缺省时未登记域名会落到「其他」 |

**Case 记录必须以客户确认后的最新版本为准。** 同一品牌的磁盘上可能同时存在多份 Case（初版与客户核对版），竞品集可能不同——取错会让整份报告的竞品对比失去意义，用之前先确认哪份是当前版本（实例见 [案例备注](references/case-notes.md)）。

**采集目录的文件名必须是题库全局题号**（`0001.json`、`0001-r2.json`）。`details` 的键由文件名决定（`<地区>|<平台>|<题号>`），抽屉按题号回查；用原始批次名（如 `KECHG005_1.json`）会让抽屉显示「没有这道题的原始回答」。

**题库可按市场写同一句提示词**（同一决策在 KE/NG 各挂一次）。此时 CSV 必须有 `region` 列（`KE`/`NG`），`build_report_data` 会按它限定题面匹配范围；缺列时后一道覆盖前一道，被覆盖的题在报告里显示无答案。

## 执行流程

整条链可用驾驶脚本一条命令跑到下一个暂停点(词表冻结、情感判读、观点归纳、翻译是语义/人工环节,脚本会停下并打印缺什么、按什么格式补,补齐后重跑同一命令续跑):

```bash
python3 scripts/run_pipeline.py --collect <采集目录> --questions <题库.csv> \
  --case <Case.json 或 v8 题库.json> --lexicon ../geo-metrics/assets/brand_lexicon.<品类>.json --out-dir <输出> \
  --brands "目标,配置1,配置2,配置3,开放1" --target <目标品牌> --brand-name <品牌> \
  [--regions US] [--platforms chatgpt,gemini,aimode,overview] [--dry-run]
```

`--platforms` 默认售前四平台；`all` 采平台登记表里的全部平台（另含 perplexity、copilot、grok、alexa、bingaimode），下游报告与校验都读同一张表。平台登记表在 `geo-metrics/scripts/geo_presales_core/platforms.py`，各平台字段与已知数据缺口见 `geo-monitoring/references/layer-contract.md`。新增平台要改的地方见下表，改完跑 `python3 ../geo-monitoring/evals/e2e_monitoring.py`（F1/F2 会拦住登记表与字段合同不一致）：

   | 改哪里 | 什么时候要改 |
   |---|---|
   | `geo-metrics/scripts/geo_presales_core/platforms.py` 加一行 | 每次 |
   | `geo-monitoring/references/platform-contract.json` 登记字段合同 | 每次，否则采集报 integrity D7 |
   | `geo-monitoring/scripts/collect_answers.py` 的 `build_payload` | 该平台请求参数和别家不同（不发 web_search/shopping、支持 should_fetch_html） |
   | `geo-metrics/scripts/geo_presales_core/shopping.py` 的 `PLATFORM_PRODUCT_FIELDS`，同时改本 skill `verify_report_data.py` 的 `SHOPPING_PLATFORMS` | 该平台返回商品卡 |
   | `geo-metrics/scripts/geo_presales_core/citations.py` 的 `CITATION_URL_COLLAPSE_PLATFORMS`，同时改 `verify_report_data.py` 的同名集合 | 该平台把同一页面拆成多条引用 |

   `verify_report_data.py` 里的两个平台集合是独立复算，刻意不 import，两侧都改才算一致。

采集目录还不存在时，脚本停在阶段 -1，并打印 `collect_answers.py` 的采集命令；付费采集不由驾驶脚本代跑。

退出码:`0` 跑完到渲染、`3` 停在暂停点、其余为某步失败。它只调度不实现,各步口径以下列分步定义为准;单独重跑某一步时直接用该步命令。

0. **先校验采集数据可信度**：用 `geo-monitoring/scripts/audit_crawl_integrity.py` 检查采集目录（规则见 `geo-monitoring/references/crawl-integrity.md`），它会逐平台报出字段层混用、参考定义丢失、引用字段为空、答案失败等问题，并指名具体文件。**跳过这一步会把采集缺陷当成品牌表现**：单个任务可能出现数十到上百条空答案、空 URL 占位与题面缺失（规模实例见 [案例备注](references/case-notes.md)）。校验结论要写进报告的可用性说明。

1. **确认口径与输入**：目标品牌、配置竞品（按产品线各挂，数量不限）、官网域名、市场列表、平台列表。平台与市场从采集目录结构推断，不要写死。

2. **确认或生成开放品牌词表**：

   ```bash
   python3 ../geo-metrics/scripts/mine_brand_lexicon.py --collect-dir <采集目录> --out build/brand-candidates.csv
   ```

   词表落 `../geo-metrics/assets/brand_lexicon.<品类>.json`，正式结构为 `brands[].name/aliases/type`；也兼容「标准名 → 别名 list」的 dict 词表（别名会保留，`_` 开头的键按元数据跳过）。跨 skill 复用同一份词表时优先 `brands[]` 结构。新品类首次运行时，挖掘出的候选需要人工过一遍再冻结——机器无法可靠区分品牌名与品类词/技术缩写。词表已有时也要加 `--lexicon <词表> --check` 查漏：A 档候选（推荐位或商品卡上出现过、词表没收）逐个过完再进第 4 步，规则见 `geo-metrics` SKILL「品牌词表」。**同时清点引用域名**：报告数据里判成「其他」的企业站，如果是同品类厂商官网，把域名补进对应品牌条目（词表没有就新建），否则这些引用进不了「竞品网站」；`domain-brand-sites.json` 只参考 `known_categories` 与本品类一致的条目，不同品类的不判竞品。驾驶脚本在查漏不通过（有 A 档没收，或词表里有疑似同一品牌拆成两条）时停在这一步；确实不处理加 `--allow-lexicon-gaps "<理由>"`。

   **开放品牌官网域名推断**与**引用域名补判**都归 geo-metrics，流程见 [geo-metrics/references/domain-judging-workflow.md](../geo-metrics/references/domain-judging-workflow.md)：先推开放品牌官网域名（`infer_brand_domains.py`），再收待判域名（`collect_domain_candidates.py`，带 `--lexicon`）、补证据、判读写回 `geo-metrics/assets/domain-categories.json`，最后跑 `check_domain_judgments.py` 自检，退出码非 0 不许进第 4 步。

3. **引用来源门禁**：第 4 步 `build_report_data.py` 发现未判读引用超过 5%（长尾域名不计）会以退出码 3 停下，并写出 `<输出名>.domain-candidates.json`，按上面的流程判完再重跑。确实不判时加 `--allow-unjudged-domains "<理由>"`。

4. **生成数据**：

   ```bash
   python3 scripts/build_report_data.py --collect <采集目录> --questions <题库.csv> \
     --case <Case.json> --lexicon ../geo-metrics/assets/brand_lexicon.<品类>.json \
     --domain-cache ../geo-metrics/assets/domain-categories.json --out <输出>/report-data.json
   ```

5. **情感判读（Claim 层；必出，缺 `--brands`/`--target` 时驾驶脚本开跑前暂停）**：

   走 `geo-metrics` 情感的四层结构 `answer → evidence_text → Claim → Attribute → Theme`（契约见 [Claim 层契约](../geo-metrics/references/claim-layer-contract.md)）。

   ```bash
   J=../geo-metrics/scripts/sentiment_sentences.py
   # 1) 抽取单元（evidence_text 候选，确定性）
   python3 $J extract --bank <题库.csv> --crawl-dir <采集目录> \
     --lexicon ../geo-metrics/assets/brand_lexicon.<品类>.json --output <输出>/sentiment-units.json
   # 2) 语义暂停：读 sentiment-units.json，只拆出原子 claim → claims-raw.json（unit_index/brand/claim/sentiment）
   # 3) 聚类 1 的输入清单（确定性）：去重后的 claim 列表
   python3 $J claims-cluster-list --input <输出>/claims-raw.json --key claim \
     --output <输出>/cluster-claims.json
   # 4) 语义暂停：读 cluster-claims.json，把相近 claim 归到同一 attribute → claim-attributes.json
   # 5) 聚类 2 的输入清单（确定性）：去重后的 attribute 列表
   python3 $J claims-cluster-list --input <输出>/claim-attributes.json --key attribute \
     --output <输出>/cluster-attributes.json
   # 6) 语义暂停：读 cluster-attributes.json，把 attribute 聚成中性 theme → attribute-themes.json
   # 7) 回装校验 + 统计（确定性）
   python3 $J claims-assemble --units <输出>/sentiment-units.json --claims <输出>/claims-raw.json \
     --claim-attributes <输出>/claim-attributes.json --attribute-themes <输出>/attribute-themes.json \
     --output <输出>/claims.json
   python3 $J claims-metrics --claims <输出>/claims.json \
     --brands "目标,配置1,配置2,配置3,开放1" --out-metrics <输出>/claims-metrics.json
   ```

   三层各由一趟工序产出,定义与字段只在 [Claim 层契约](../geo-metrics/references/claim-layer-contract.md) 写一次;驾驶脚本的暂停提示按它给出。

   接入（按 Claim 信号口径装进每个切片；正负计数、正向占比、主题矩阵、逐题计数都调 geo-metrics `geo_presales_core/sentiment.py`，和 `claims-metrics` 是同一份实现，本 skill 不自己数）：

   ```bash
   python3 scripts/attach_sentiment.py --report <输出>/report-data.json \
     --brands "目标,配置1,配置2,配置3,开放1" --target <目标品牌> \
     --claims <输出>/claims.json \
     --out <输出>/report-data.json
   ```

   - 只有 Claim 层一条路（句级降级路径 2026-12-14 删除）：统计单位是 Claim 信号（同回答同品牌同 semantic claim 只计 1 次，同 Attribute 下不同 Claim 各计一次，跨回答分别计数），跨平台对有信号的平台等权平均。输出 `sentiment.metric_basis = "claim_signals"`；前端读字段前先看它。
   - 主题来自 claims 自带的 `theme` 字段，不需要关键词表。

   **对比题胜率**（题库有对比题时；2026-12-14 起）：驾驶脚本在情感之后出判读批次并暂停，由模型按 geo-metrics [win-rate.md](../geo-metrics/references/win-rate.md) 逐条判 AI 最终推荐了谁，交回后脚本校验、计数并接入。手动跑：

   ```bash
   C=<skills>/geo-metrics/scripts/comparison_verdicts.py
   python3 $C prepare --bank <题库> --crawl-dir <采集目录> --lexicon <词表> --target <目标品牌> --out <输出>/comparison
   # 判读写到 <输出>/comparison/comparison-verdicts/batch-NNN.jsonl
   python3 $C merge --out <输出>/comparison
   python3 scripts/attach_comparison.py --report <输出>/report-data.json \
     --verdicts <输出>/comparison/comparison-verdicts.json --out <输出>/report-data.json
   ```

   可见度模块出「对比题胜率」面板（去掉平局的胜率为主，含平局一起列，按对手分行），抽屉出「对比结论」；没有对比题时都不出。

6. **中文译文（必做；跳过等于交英文原文给中文客户）**：

   采集数据不含译文，需要外翻一轮。驾驶脚本会在 `translation-batches` 不存在时自动导出待翻译回答，然后暂停等你翻：

   ```bash
   python3 scripts/export_translations.py --collect <采集目录> --batch-size 40 --out-dir <输出>/translation-batches
   ```

   分批翻译成 `<批次>-zh.json`，格式 `{"<key>": "<中文 markdown>"}`。翻译要求：保留 markdown 结构、品牌名与型号保留英文、URL 与数值原样、商品清单表格照原样不填空单元格、不增删信息。派翻译子代理时让它**每翻完一条立即落盘**（一次性写大 JSON 容易失败）。回填：

   ```bash
   python3 scripts/attach_translations.py --report <输出>/report-data.json      --batches <输出>/translation-batches --out <输出>/report-data.json
   ```

   缺条目会直接报错，确需部分交付加 `--allow-partial`。回填时会做**截断门禁**：长回答的译文/原文长度比显著低于全批中位时列出疑似截断条目（翻译代理可能把长回答截短而键仍齐全，静默入库；实例见 [案例备注](references/case-notes.md)），默认警告并写入 `meta.translation_length_suspects`，加 `--strict-length` 升级为阻断；疑似条目重翻后重跑本命令覆盖。**译文体积大致翻倍**，加入后单文件 HTML 会明显变大。

   抽屉里的 Query Fan-outs 检索词是 AI 自己生成的搜索词，多为英文，另导出一轮中文：

   ```bash
   python3 scripts/export_fanout_translations.py --report <输出>/report-data.json --batch-size 60 --out-dir <输出>/fanout-translations
   ```

   按批翻译成 `fanout-batch-NN-zh.json`，格式 `{"<编号>": "<中文>"}`（编号即导出文件里的键，不要改成原检索词）。回填：

   ```bash
   python3 scripts/attach_fanout_translations.py --report <输出>/report-data.json --batches <输出>/fanout-translations --out <输出>/report-data.json
   ```

   译文写进 `meta.fanout_zh`，抽屉在检索词下面显示一行中文；缺译文的检索词照常显示原文，不阻断交付，`--strict` 可要求全覆盖。

7. **校验**：

   ```bash
   python3 scripts/verify_report_data.py --report <输出>/report-data.json --collect <采集目录>
   ```

   退出码非 0 不得交付。校验会独立复算每个切片并与产物对账，同时跑突变测试确认能发现错误。

   情感、译文回填之后，再对账页面计算引擎（数据筛选多选时由它现算，见「切片与交互」）：

   ```bash
   node scripts/check_engine_parity.js <输出>/report-data.json
   ```

   退出码非 0 不得交付：说明 `assets/report-engine.js` 与 Python 侧某处口径分叉了，两侧对齐后重跑。

   再查回答正文的卡片渲染：

   ```bash
   python3 scripts/check_inline_cards.py <输出>/report-data.json
   ```

   退出码非 0 不得交付。它扫每条回答的中英文正文：卡里吞进了脚注、勾选框、追问句、加粗引导段，卡没有标题，`[文字](<url>)` 坏链接，以及没转成卡的 markdown 图（页面上显示成「!链接」）。改 `_render_inline_card` 或清洗规则后，另找一份不同品牌的 report-data 一起跑（规则写在 `references/render-spec.md`「卡片的组成」）。

   门禁的输出要看全，不要 `| tail -1`：`verify_report_data.py` 失败时最后一行是切片统计，不是失败原因，只看最后一行会漏掉具体的失败项（实例见 [案例备注](references/case-notes.md)）。

8. **渲染**：

   ```bash
   python3 scripts/render_report.py --data <输出>/report-data.json --out <品牌>-售前诊断报告.html
   ```

   渲染前会做 JavaScript 语法检查；语法错误会直接中断，不产出白页。

9. **浏览器验证**：打开产物，逐个切国家 / 平台 / 主题，确认各模块有数、无空白、无变形。改了 JS 或 CSS 后必须重做这一步。脚本化遍历的已知坑：tab 按钮每次切换都被 `buildTabs()` 用 innerHTML 重建，**开头缓存的按钮引用第一次点击后即失效、后续点击静默无效**，会让「全部切片通过」实际只测了一个切片——每次点击前必须重新 querySelector（实例见 [案例备注](references/case-notes.md)）。

## 指标口径

口径全部复用 `geo-metrics/scripts/geo_presales_core` 的 `prepare_answers` 与 `compute_metrics`，本 skill 不另写指标。

**该目录归 `geo-metrics` 所有，本 skill 只读。** 发现口径不对时改在 owner 那边，不在本 skill 复制一份实现；本 skill 的 `verify_report_data.py` 是对它的独立复算，两者口径必须一致——不一致时以 owner 的定义为准，并把差异报出来，不要单方面对齐（生产侧口径可能被静默改动而复算侧没跟，门禁报出的差异要先查是不是生产侧的问题；出处见 [案例备注](references/case-notes.md)）。

按 [统计口径契约](../geo-metrics/references/metric-scope-and-copy-contract.md) 先在平台内计算，再等权平均；官网引用率、带官网的提及率、对比题胜率和商品卡维持各自口径。

| 指标 | 单平台口径 |
|---|---|
| 提及率 | 提到目标品牌的有效回答数 ÷ 提到至少一个纳入品牌的有效回答数。售前 HTML 的提及类样本是**全部意图类型**；题面点名品牌的题提及率接近 100%，由看报告的人按主题、意图类型筛选排除；core 缺省（上传 CSV）仍只看 Discovery |
| 提及率排名 | 按提及率在全部纳入品牌中的位置 |
| 声量份额 | 提到目标品牌的有效回答数 ÷ 全部纳入品牌的提及次数；每答每品牌最多计一次 |
| 平均提及位置 | 被提及时在全部纳入品牌中的首次出现次序均值 |
| 引用次数 | **只计正文 pill（`([来源名][N])`）的出现次数**，同一编号出现 N 次计 N 次，不做回答内去重；正文没有 pill 即 0 次，不拿供应商字段的来源清单充数 |
| 引用份额 | 指向官网的引用次数 ÷ 全部引用次数。**四个层级都保留**：单条回答（抽屉）、单题（明细表）、单平台（平台切片）、多回答多平台（全量切片）。官网、来源类别、域名、页面四处份额同一口径：分子、分母都是**未去重引用次数**；去重（到回答 / 到 URL）只用于 `citation_units.unique_sources` 这类「有多少个不同来源」的计数，不进任何份额的分子分母，也不参与榜单挑选和排序 |
| 引用率（官网引用率） | 正文至少引用一次目标品牌官网的回答数 ÷ 有效回答数；按回答计票，一条回答引用多次也只算一次。与引用份额（按次数计票）、带官网的提及率（分母是被提及的回答）是三个数，不互相换算。**样本随模块走**：核心洞察的引用份额、引用率和可见度矩阵的品牌引用份额与提及率同一批回答（全部意图类型）；03 引用模块、问题明细统计全部意图类型，按筛选收窄 |
| 带官网的提及率 | 目标品牌被提及的 Discovery 回答中，正文至少引用一次其官网的回答数 ÷ 目标品牌被提及的 Discovery 回答数；分子分母随值给出（`linked_mention_counts`）。偏低 = 被提到了但 AI 没拿官网作依据。与引用份额分母不同，不互相换算；跨平台看平台切片。**只进 report-data.json 供统计与下游读取，不在售前 HTML 展示**（render 时剥掉） |
| 购物层（Shopping GEO） | 商品卡触发率、商品卡提及率、商品卡平均位置三项，按平台分开算，全部平台切片也不合池；全部意图类型的题都统计。口径与实现都在 core（`shopping.py`，契约见 `geo-metrics` 统计范围契约「购物层指标」），本 skill 在 `load_samples` 用 `extract_product_cards` 挂卡、记 `product_field_returned`，把 `metrics["shopping"]` 放进切片。HTML 有独立的「购物商品卡」模块，规则见 render-spec.md |
| 正负向情感占比 | 对应方向的 Claim 信号数 ÷（正向 + 负向 Claim 信号数），**排除中性** |

**空答案**：正文为空（strip 后为空串）的答案不进入任何分母，也不计为「未提及」。各平台的分母因此可能不等（实例见 [案例备注](references/case-notes.md)）。

**回答正文里的商品卡**在原文位置渲染：ChatGPT 每张卡以带 title 的商品图开头，清洗时转占位符留在原位，`markdown_to_html` 还原成卡片（图、徽标、标题、价格、评分、卖点、Shop 链接）；带 title 但缺价格/评分/编号标题的图按文章配图处理，不渲染成卡。AI Mode、Gemini 正文没有卡片位置，AIO 全是 base64 内嵌图，这三个平台的卡片仍按平台顺序排在正文上方（`details[].product_cards`）。

**引用伪拆分折叠只针对旧格式采集**：gemini/overview 平台按 `_citation_keep_mask` 折叠伪拆分（每个 canonical 保留出现次数最多的编号，同编号真重复保留）。新格式批次的来源列表已去重并带 `cited_count`（代数判别见 `geo-monitoring` 的数据分层契约与缺陷目录 D8），对新格式数据折叠应为无操作——若折叠改变数字,先查是否判错了代数。

## 品牌集合与展示

**品牌名一律用买家或行业常用的代表性品牌名**：目标品牌（Case「品牌」）、配置竞品（Case「竞品 N」）和开放品牌词表的 `name` 都只写品牌本身——`Braun`、`Philips`、`SmoothSkin`、`Nood`；产品线、系列名（`Silk·expert`、`Skin i·expert`、`Lumea`）不进品牌名；不是机械取最短，`HTC VIVE`、`BCD Travel` 这类官方复合名照用。别名先用官网和搜索推理补齐常见写法；产品线、系列名要不要计入提及，等采集结果出来再定：AI 首次提到通常连品牌名一起写（`Braun Silk·expert Pro 5`、`Philips Lumea 9000`），容易被单独提起的（如 ThinkPad）先配进该品牌的别名（有些表里叫「项目内辅助识别词」），不预先穷举型号。报告所有展示位置（榜单、矩阵、情感条、图例、抽屉品牌对比）直接显示这个名字，不另做展示层改名。`--brand-suffixes` + `displayBrand()` 只给存量数据兜底：新报告发现品牌名带产品线，回 Case 和词表改名字，不要靠剥后缀掩盖。

参与计算的品牌 = 目标品牌 + 全部配置竞品 + 开放品牌词表命中的品牌（单品类通常在几十到上百个）。提及率与声量份额都按这一整集统计，平均提及位置也在这一整集内排位；展示品牌的筛选不缩小统计范围。

前端每个榜单**只展示本主题所属产品线的品牌**：本品和配置竞品（1–3 个）必留，按提及率补开放品牌到合计 7 个。用 Case 的「竞品 N 主题」限定配置竞品只在哪些主题的切片里出现；未限定则所有主题都展示。全部主题切片与「类型:X」意图切片展示全部配置竞品。其余品牌仍进声量分母。**情感模块（正负向占比、竞品情感矩阵）与可见度共用同一品牌集**（`slice.brand_display`），没判读的品牌显示「—」；情感总览条的品牌顺序与 `sentiment.matrix.rows` 一样按正向占比从大到小。

## 切片与交互

数据筛选在页面顶部、吸顶，四个**多选**下拉：地区、平台、意图类型、主题。不选 = 全部；主题选项按选中的意图类型收窄；整份报告只有一个取值的维度不出。筛选对全页生效，问题明细不再单独设筛选。

**两层数据**：
- `slices`：预算切片，键 `<region>|<platform>|<topic>`（topic 位写主题名，或「类型:发现」这类意图类型切片），只覆盖单选组合。供 `verify_report_data.py` 独立复算、上传 CSV 与下游读取。
- `facts`：逐条有效回答的原始事实（提到哪些品牌、第几位、每条引用的官网归属 / 域名 / 来源类型 / 页面、商品卡）＋ `attach_sentiment.py` 补进的 Claim ＋ `attach_comparison.py` 补进的对比题判读。页面用 `assets/report-engine.js` 按多选筛选把回答挑出来，用与 Python 同一套公式现算出与切片同结构的数据，各模块的渲染代码不分两套。

有 `facts` 时 HTML 不嵌预算切片，以控制单文件体积。`scripts/check_engine_parity.js` 用每个预算切片对应的单选组合跑引擎，KPI、可见度榜与矩阵、引用模块、情感、商品卡、问题明细逐项比对，必须全部一致；改任何一侧的口径都要两侧一起改。售前报告和售后基线报告都走这条链路，带 `facts`、多选现算，没有单选读预算切片的路径。

## 交付门槛

- **源码真相在本 skill,客户 HTML 只是产物**:任何修订都改 `scripts/` 与 `assets/` 后完整重跑数据层链路(build → attach_sentiment → attach_comparison → attach_translations → verify → render),不得手改已渲染的单页 HTML——手改产物会在下次重渲染时被静默覆盖,且让产物与 `report-data.json` 脱钩。若修改了抽取器/清洗器或替换已交付报告,必须先在隔离输出目录重跑并按 [重跑与产物卫生](references/rerun-and-artifact-hygiene.md) 迁移 labels、对账旧新指标,通过后才替换正式文件。
- `verify_report_data.py` 退出码为 0，且突变测试全部检出。
- 在浏览器里切过筛选（含多选组合），确认没有空白模块或错位。
- **域名判读自检通过**：`../geo-metrics/scripts/check_domain_judgments.py` 退出码 0（前 20 无未判读、判「其他」都有理由、其他占比不超 15%）。
- **正文不得带平台残留文案**:逐条扫 `Go to product viewer dialog for this item.`(明细与情感证据两处都要,详见 [渲染规范](references/render-spec.md))。
- **商品卡逐条核查**:客户会直接问「所有涉及商品卡的回答详情渲染都正常了吗」,交付前把含商品表的回答全部过一遍(中英文两版),不只抽查一条。
- 报告里出现的每个数字都能在 `report-data.json` 里定位到：单选组合对应预算切片；多选组合由 `report-engine.js` 从 `facts` 现算，公式与切片同一套，`check_engine_parity.js` 退出码为 0 才算定位得到。前端不得另造指标。
- `meta.questions` 每题必须带 `intent`(从题库 `diagnostic_intent` 映射的中文标签):明细表的情感列、切片过滤都靠它,缺失时明细正向情感占比列会整列显示「—」(实例见 [案例备注](references/case-notes.md))。
- 情感没判读（`meta.sentiment_claims_status` 不是 complete）或判读完一条正负信号都没有：报告不出情感模块、问题明细的正向情感占比列和抽屉里的情感，不许用占位数字冒充。**情感必出**（售前诊断与售后基线都是，Suda 2026-12-11），流水线开跑前就会拦缺 `--brands`/`--target` 的情况；上面两种「不出」是数据真没有时的兜底。商品卡开关为关（命令行与题库都没给开），或本次采集一张带目录的商品卡都没有时同样不出。
- 产物归档到 `10-售前诊断报告/评测数据/<品牌名>/` 对应任务目录，与可见度统计并列。
- 改诊断脚本或规则后跑 `python3 evals/e2e_gap_diagnosis.py`（85 条）和 `python3 evals/e2e_diagnosis_materials.py`（26 条），报告写到 `reports/gap-diagnosis-e2e.md`。

## 已知边界

- **引用来源的展示类别固定 7 类**：自有网站 / 竞品网站 / 社交平台 / 媒体网站 / 新闻稿平台 / 机构网站 / 其他。以《引用来源分类》定义为准，不得增删。两条最容易搞错的边界：**目标品牌与全部竞品（配置竞品 + 开放竞品）的官网都进「自有网站」/「竞品网站」，不限于本批配置的那几个**——开放竞品的官网域名靠 `infer_brand_domains.py` 从引用来源推断、推不出的联网搜索补全；**未命中默认类别的企业网站（含其他厂商官网、母公司站）归「其他」**——注意母公司站不算产品官网（如 tencent.com 不是 WeTV 的官网，WeTV 是 wetv.vip）。`corporate_site`（企业网站）类别已取消，遇到历史值按「其他」处理。
- 引用来源类别依赖 `geo-metrics/assets/domain-categories.json` 的判读覆盖度。未判读的引用超过 5% 时数据层停下（门禁），不会再悄悄落进「其他」；放行时理由记在 `meta.source_classification`。
- 开放品牌集是词表驱动的，词表没收录的品牌不会进入声量分母。补充词表要重新跑数据层。
- 前端每个榜单只展示本主题所属产品线的品牌（目标 + 该线配置竞品 + 按提及率补的开放品牌，合计 7 个，`build_report_data.py` 的 `DISPLAY_BRAND_TOTAL`），是为了可读性；其余品牌仍进声量分母。需要完整分布时看 `report-data.json` 的 `competition` 与 `matrix`。
- **只有一个平台时平台 × 品牌矩阵整块不出**：判据是 `meta.platforms`，见 render-spec「模块显隐」。
- 域名判读的 `geo-metrics/assets/domain-categories.json` 只接受 `media_review` / `ugc` / `institutional` / `press_release` / `other`；品牌官网由 Case + 词表的 `official_domains` 判定，不要往缓存里写 `competitor`。
