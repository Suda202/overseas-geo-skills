# geo-presales-report-builder 决策记录

2026-12-10 以前的条目是从 SKILL 正文里拆出来的决策记录，不是逐版发布记录。SKILL.md 只写现行规则；某条规则是谁在哪天定的、取代了什么，查这里。

## 3.5.1 暂停点单点化与文档口径修正

- 情感链的暂停提示改为指向 `geo-metrics/references/claim-layer-contract.md`「处理链路」，本层只保留各步产物名，不再复述拆分与聚类规则；翻译暂停指向 SKILL 第 6 步。
- 文档口径修正：诊断卡覆盖五个模块（商品卡不出时也不出）；展示品牌合计 7 个；抽屉对比最多 8 个；诊断规则按每题 3 次回答判；baseline 与售前的差异为四处。`diagnosis_materials.py` 的 `alias_regex` 补注只用于 fan-out 子查询计数，不是回答提及口径。
- 引用诊断卡新增一句主题级域名集中度（引用 ≥ 30 次才写），取 `citation_sources.py` 的新字段；回扣非机构席位，不单独下结论。

## 2026-12-15 指标对齐 Profound（3.5.0）

- 售前与售后基线报告使用同一套公式。报告总览、筛选切片和逐题明细按平台计算后等权平均，旧报告需重跑数据层才能更新读数。

## 2026-12-14 情感矩阵显示正向情感占比（3.4.3，Suda）

- 竞品情感矩阵的每个格子改为显示该品牌在该主题下的正向情感占比，不显示正负评价次数。代表描述保留在数据层，供下钻和诊断取证。

## 2026-12-14 引用区去掉空白（3.4.2）

- 引用卡片高度随内容变化，宽屏两列各自排列；热门引用域名没有子域可展开时不再预留左侧空列。窄屏热门引用页面的网址单独成行，避免被压没。

## 2026-12-14 修正声量份额（3.4.1）

- 多品牌回答在声量份额分母里只计一次，报告改用独立条形展示各品牌比例，合计可超过 100%。提及率和竞争格局的判法不变。

## 2026-12-14 词表调研进流水线（3.4.0，Suda：「词表调研只做一次，后续复用」）

- 流水线加阶段 1b：词表还有没调研的品牌时暂停，列出待查清单；`research_lexicon.py merge` 写回后续跑。已调研的品牌不再列出。确实不查加 `--allow-lexicon-unresearched "<理由>"`。

## 2026-12-14 清理无调用方的旧文件（3.3.1）

- 删除只适用于单一客户目录的 `audit_independent.py`、空目录 `scripts/geo_report/` 和已停用的净水器主题词表。报告复算继续使用 `verify_report_data.py`。

## 2026-12-14 采集校验与诊断读数修复（3.3.0）

- 采集文件改动后重新审计；没有采集清单时，按题核对采集次数。基线传入多轮数据时按实际轮数检查。
- 诊断按平台正文取证，官网检索和引用用同一批样本比较；同一回答的官网候选页去重，小样本品类错位只标观察。
- 多官网完整传入读数和可改变性脚本；词表查漏异常时停止出报告。
- 报告字段说明同步为全部意图、词表全集识别与 Claim 统计。新增离线回归，覆盖采集检查、指标计算、译文回填和 HTML 生成。

## 2026-12-14 对比题胜率进报告、第一档审查问题修复（3.2.0，Suda）

- 对比题胜率（Suda：「对比还是要统计下胜率的，html 报告里没有地方展示」）：谁胜由模型按 geo-metrics `references/win-rate.md` 逐条判，出批次、校验、计数在 geo-metrics（`comparison_verdicts.py`、core `comparison.tally`，geo-metrics 1.9.0）；本 skill 新增 `attach_comparison.py` 只装字段，`run_pipeline.py` 在情感之后加阶段 3j–3l（暂停点判读）。展示：可见度模块「对比题胜率」面板（去掉平局的胜率为主，含平局一起列，按对手分行），抽屉「对比结论」；`report-engine.js` 新增 `winRate` 多选现算，`check_engine_parity.js` 对账。没有对比题时不出。回归 `tests/test_win_rate_e2e.py`。一份 AI 训练数据售前试跑实测 24 条对比回答，胜 16 负 8，胜率 66.7%。
- 胜率不复用诊断的推荐标注（D-TOP）：标注只在缺口诊断里跑、按品牌各标一次，对比题要的是「这条回答最终推荐了谁」一个结论；两边各判各的，`diagnose.py` 的「7 对比输」仍读标注。
- 外部审查第一档 6 条修复：基线 `prepare_baseline.py` 不再把每道题都写成要做情感（`question_types` 留空按意图补）；`run_pipeline.prep_bank` 主题按题号查，不再按行号；`layer_readings.py` 意图类型大小写和前缀归一（`canonical_prompt_type`）；core `find_alias_spans` 区分大小写名单不再被别的大小写写法绕过；`build_details` 抽屉品牌列表做跨品牌消解、跳过无效回答；`export_translations.py --regions` 默认取采集目录里全部市场（原来默认 MY,SG，别的市场导出 0 条）。
- 做情感的意图类型收成一份：geo-metrics core `sentiment.SENTIMENT_INTENTS`（发现、替代、对比、评估、信任）与 `default_question_types`，`build_report_data.py`、`attach_sentiment.py`、`sentiment_sentences.py` 都调它。验证题不再进情感样本（同一份试跑判读单元 6180→6065，少的 115 个全是 4 道验证题）。

## 2026-12-14 情感计数挪进 geo-metrics、删句级路径（3.1.0，Suda）

- 现行规则：情感的所有计数和占比（Claim 信号去重、正向占比、跨平台等权、主题 × 品牌矩阵、明细列与品牌对比的逐题正负数）都在 geo-metrics `geo_presales_core/sentiment.py`（新增 `theme_brand_matrix`、`question_signal_counts`，geo-metrics 1.8.0）。`attach_sentiment.py` 只把结果装进切片、明细、抽屉和 facts，不自己数。
- 删除句级降级路径：`prep_sentiment_handoff.py`、它的测试、`references/sentiment-handoff-contract.md`，以及 `attach_sentiment.py` 的 `--units`、`--labels-dir`、`--theme-keywords` 参数和净水器主题词表；`--claims` 改必填。`run_pipeline.py` 去掉 `--theme-keywords`。最后一份句级产物是 Bewinch 2026-09-20，之后的报告都走 Claim 层。
- 验证：Zhiqinghe、IOTCOMM、FuninVR、DataOceanAI 四份已有报告改前改后各跑一次 `attach_sentiment.py`，`report-data.json` 逐字节一致；`check_engine_parity.js` 输出改前改后相同。

## 2026-12-14 并入 geo-gap-diagnosis（3.0.0，Suda）

- 现行规则：缺口诊断（七层读数、推荐状态与品牌事实错误标注、页面缺口、优化机会表、竞争难度与优化难度、报告「诊断与行动」材料与核对）归本 skill。入口 `references/gap-diagnosis.md`；脚本并进 `scripts/`；自检并进 `evals/`（`e2e_gap_diagnosis.py`、`e2e_diagnosis_materials.py`）。两份 reference 改了名，避免重名：`output-contract.md`→`diagnosis-output-contract.md`，`gap-cause-action-table.md`→`diagnosis-gap-cause-action-table.md`。不出报告、只要售后优化机会表时也从本 skill 进。
- 取代：`geo-gap-diagnosis` 1.14.0。诊断本身是报告的一部分，`run_pipeline.py`、`prepare_baseline.py` 原本就跨目录调用它的脚本。原 skill 目录与软链已删，删前留了快照。
- 外部引用：geo-monitoring（优化难度、断点表指针）、geo-prompt-selection-builder（验证题归属）、geo-article-research（读诊断产物）、geo-metrics（调用方清单）都已改指本 skill。

## 2026-12-11 并入 geo-presales-pipeline（2.29.0，Suda）

- 现行规则：售前全链路编排（从哪一段进、采集参数、暂停点指挥表、完成标准）写在 `references/presales-flow.md`，SKILL.md description 加了全流程触发词。原 skill 目录与软链已删，删前留了快照。
- 取代：`geo-presales-pipeline` 2.6.1（只有 SKILL.md、没有脚本，驾驶脚本一直在本 skill）。两份文档描述同一条流程，改规则要两边同步，2026-12-11 出过「1 次还是 3 次」的矛盾。

## 2026-12-11 情感模块必出（2.28.0，Suda）

- 现行规则：所有报告（售前诊断、售后基线）情感必出；`run_pipeline.py` 缺 `--brands`/`--target` 时开跑前暂停，不再只拦售前诊断；`prepare_baseline.py` 总是传 `--brands`，config 可写 `allow_missing_sentiment` 放行。`extra_modules` 写 `sentiment` 仍认、不报错。
- 取代：2026-11-27 起「基线默认不出情感，写进 extra_modules 才出」。
- 不变：判读没完成或判读完没有正负信号时，模块照旧隐藏，不用占位数字。

## 2026-12-11 诊断与行动去重、限篇幅（2.27.0，Suda）

- 现行规则：主题诊断只写「差在哪」，2–4 条短句列表；「做什么」并进行动清单（新字段 `topic` 对应主题、`content` 写什么）；核对过程写 `check_note`、内部判断写 `internal_note`，都不显示。`attach_diagnosis.py` 按字数上限（gap 每条 60、page 30、content 100、evidence 100、诊断卡 headline 60 / 每条 120）和写法（gap 是段落、还写 next、高中优先级主题没有对应行动）给警告，不阻断。旧诊断照常渲染。
- 取代：主题诊断「做什么」和行动清单各写一遍同一件事，核对过程写进正文（Ulike 模块正文 3748 字）。
- 不加展开按钮（Suda 2026-12-11）：全部内容直接显示，靠结构去重压篇幅。
- 验证：Ulike final35 诊断按新规则改写为 `diagnosis.v2-20261211.json`（原文件未动），模块正文 3748 → 1924 字，诊断卡 2271 → 1323 字，新检查 0 警告；浏览器里主题诊断表高度 1737 → 809px，行动清单显示主题列和「写什么」，核对记录没有出现在页面上。

## 2026-12-11 售前诊断每题每平台跑 3 次（Suda）

- 现行规则：`collect_answers.py` 加 `--repeats`，默认 3；第 1 次仍是 `NNNN.json`，第 K 次 `NNNN-rK.json`，旧的 1 次目录续采只补 r2、r3。`run_pipeline.py` 加 `--repeats`（默认 3）透传给采集检查。售前与试跑不再分类型，都 3 次；选词研究预跑显式 `--repeats 1`。
- 取代：pipeline「每题每平台 1 次」与 report-builder「3 次试跑就是售前诊断」两种说法并存。
- 验证：geo-monitoring e2e 11/11（新增 F10 旧目录只补第 2、3 次、F10b `--repeats 1`）。

## 2026-12-11 可见度展示品牌合计 7 个（2.26.0，Suda）

- 现行规则：本品 + 配置竞品（线上填 1–3 个）必留，按提及率补开放品牌到合计 7 个；情感模块共用同一品牌集。Python（`DISPLAY_BRAND_TOTAL`）与 JS 引擎同改，`check_engine_parity.js` 对账通过。
- 名次仍按全部可识别品牌排，没展示的品牌也占名次，所以展示的 7 个里名次可能跳号。提及率为 0 的品牌显示并列最后一名，不改成「—」（Suda 2026-12-11 定）。
- 取代：2026-12-04 的「配置竞品之外固定加前 4 个开放品牌」，配置竞品多少会让展示行数在 5–8 之间浮动。
- 验证：思特森便携 NAS，3 个配置竞品，20 个切片全是 7 个品牌。

## 2026-12-11 商品卡开关默认读题库判断（2.25.0，Suda）

- 现行规则：`build_report_data.py` 没收到 `--shopping-cards` 时读 Case「商品卡」；`run_pipeline.py` 从 v8 题库取 Case 时把 `config.shopping_cards` 带进这一项。多条产品线任一为「开」就开；「试跑后定」或没写状态的按关并警告。取值来源写进 `meta.shopping_cards_source`，`shopping_switch` 的 basis 也写明来源。命令行仍可覆盖。
- 取代：2026-11-27 起的「只认命令行，没传默认关」——选词已按品类判了开关，报告层不读，漏传时消费品报告也没有商品卡模块。
- 手写 Case.json 加「商品卡」字段（`"开"` / `"关"`，也收题库的产品线列表），没写时打警告按关。`prepare_baseline.py` 按 `extra_modules` 把「开」/「关」写进生成的 Case，不再只在关时传命令行——此前写了 shopping 也没传开，基线报告的商品卡模块其实出不来。
- 验证：思特森便携 NAS 题库（开）不传参数 → 模块出；同题库传 `关` → 不出；「试跑后定」→ 关并警告；无此项 → 默认关。

## 2026-12-11 抽屉品牌提及按正文顺序排，目标不再置顶（2.24.0，Suda）

- 现行规则：单次回答的「品牌提及」按正文首次出现位置 1..N 排序，目标品牌排在它的真实位置，用 ★ 和底色标出；标题写「N 个品牌 · 数字为正文出现顺序」。
- 取代：2026-12-02 起的「目标品牌置顶」——置顶后列表顺序和数字对不上（用友香港零售题：置顶的 Yonyou 显示 7，下面依次 1–6），Suda 2026-12-11 指出。

## 2026-12-11 诊断加商品卡诊断卡（2.23.0，Suda）

- 现行规则：购物商品卡模块末尾加一张「诊断」卡，读 `module_insights.shopping`；商品卡模块不出时这张也不出，旧 diagnosis.json 没写这个键时整张卡隐藏。`attach_diagnosis.py` 在商品卡模块会出（与 `render_report.shopping_switch` 同一判据）而诊断没写 shopping 时给警告，不阻断。
- 阶段 2d 调 `diagnosis_materials.py` 时传 `--report-data`，素材包多出「商品卡」一节：各平台出卡率、本品与同场品牌的商品卡提及率、卡位、官网购买链接覆盖，分主题读数，出了卡、卡里没有本品的题。数字原样取 geo-metrics 的 `shopping` 切片，不重算。
- 取代：此前诊断只有核心洞察、可见度、引用、情感四张卡，商品卡模块有数无诊断（Ulike：ChatGPT 本品商品卡提及率 72.2%，Braun 92.4%，诊断里没有入口）。

## 2026-12-10 试跑并进售前诊断；统计完自动备诊断素材（2.22.0，Suda）

- 现行规则：报告类型只剩「售前诊断」「正式基线」两种。Case 写「试跑」「售前」按售前诊断处理（`build_report_data`、`run_pipeline`、`render_report`、`report.js` 都认），旧 report-data 渲染出来的抬头也是售前诊断。Suda：「售前诊断和试跑是一个东西，不要搞那么多概念」。
- 现行规则：`run_pipeline.py` 在阶段 2 统计完新增阶段 2d，自动跑 `layer_readings.py` → `changeability_domains.py` → `difficulty.py` → `diagnosis_materials.py`，输出 `<out-dir>/diagnosis-prep/`；题库按 report-data 的题号和主题名现拼（`diagnosis-prep/bank.json`），品牌、官网、竞品取 meta.objects。售前诊断总是跑；正式基线 `extra_modules` 含 diagnosis 时由 `prepare_baseline.py` 传 `--diagnosis-prep`。Suda：「数据统计完就出诊断」。diagnosis.json 仍由分析师按素材包核对一手来源后写，5d 暂停信息给出素材包路径。
- `attach_diagnosis.py` 新增 `--difficulty`：报告不出难度模块时，障碍过半检查从 difficulty.json 读；流水线 5d 自动传 2d 的难度。
- 取代：此前 Ulike 等售前案子的读数、障碍、难度、素材包要手工逐条跑，且 Case 写「试跑」时不拦缺诊断、缺情感。
- 不变：难度模块仍要显式 `--difficulty` 才进报告（已交付售前报告都没有这个模块）。

## 2026-12-10 引用域名榜加子域展开，应用商店页不再单列（2.21.0，Suda）

- 现行规则：域名榜按可注册域名聚合，每行可展开查看该域名下的子域（每域名最多 5 个，份额分母与域名榜相同）；`play.google.com`、`apps.apple.com` 作为 `google.com`、`apple.com` 的子域出现，不再单列成域名。数据层 `sources` 新增 `subdomains`（`[host, 所属域名, 份额, 类别]`）与 `rates.subdomains`，只收非根域 host；`facts` 新增 `hosts`（全部 host 表），`answers[].c` 第 6 项为 host 下标。
- 取代：2026-12-04 在 `display_domain` 里把两个商店 host 当域名的特例。
- 口径影响：同一批采集，domain 层份额会把商店页并进 `google.com` / `apple.com`，与 2026-12-10 之前生成的报告不可比。Fishing Big Shot 新加坡案子实测：`play.google.com` 从域名榜 70.5% 变为 `google.com` 的子域行，`apps.apple.com` 的 4.2% 同上。
- `check_engine_parity.js` 新增 `sources.hosts` 对账（旧数据没有 `hosts` 时跳过）。

## 2026-12-10 诊断接入检查加两项（2.20.0）

- `attach_diagnosis.py` 判「有提及却写没出现」只数发现、替代题的回答；主题没有这两类题时才数点名题。改前全部题型一起数，点名题里品牌必被提到，会把「从未出现」的矛盾盖住。「被提及」只看正文里有没有品牌名，不判是不是推荐（Suda：推荐是主观判断，容易错）。
- 曾加过「发现、替代题提及不到一半却写『多数回答』→ 警告」，当天撤回：依据是把 Zhiqinghe 改前版 HTML（report-r2-x3）当成了交付版，交付版（report-r2）里「多数回答」限定在点名中国工厂的两道题，是对的，这项检查会误报。
- 新增：报告已接难度（5c）时，主题过半的题有障碍（品类错位、硬规格劣势、第三方主导），「只改官网的效果」行却以「好」开头 → 警告。
- `changeability` 字段停写：各客户档位方向不一致，页面本来也不显示。写法见 geo-gap-diagnosis `references/diagnosis-writing.md`。

## 2026-12-10 SKILL 正文改为只写现行规则（2.19.1）

正文去掉日期、定规矩的人和「推翻 X」之类沿革，全部移到本文件；案例故事移到 `references/case-notes.md`。没有改任何现行规则。「已知边界」里榜单写「1 个开放竞品」是 2026-12-04 前的旧说法，已按代码（`TOP_OPEN_BRANDS = 4`）改成前 4 个。

## 2026-12-04 品牌名用代表性名；榜单开放品牌取前 4（Suda）

- 现行规则：目标品牌、配置竞品和开放品牌词表的 `name` 只写买家或行业常用的代表性品牌名，产品线和系列名不进品牌名；展示位置直接显示该名字，不另做展示层改名。前端每个榜单展示本品和配置竞品，另按提及率取前 4 个开放品牌。
- 取代：2026-11-27 的「榜单品牌合计不超过 5 个」。

## 2026-11-27 默认模块显隐、诊断卡、情感条顺序（Suda）

- 现行规则：基线报告默认不出购物商品卡、情感、竞争与优化难度、诊断与行动四块，要出在 config 的 `extra_modules` 里写明；售前诊断报告默认不出购物商品卡，要出传 `--shopping-cards 开` 且本次采集至少有一张带目录的商品卡；诊断卡作为各模块唯一结论；情感总览条品牌顺序按正向占比从大到小。
- 取代：模板自带的结论卡（同日删除）。

## 2026-11-23 可见度和购物层统计全部意图类型；Fan-out 中文（Suda）

- 现行规则：售前 HTML 的提及类样本、购物层、核心洞察与可见度矩阵的引用样本都用全部意图类型；题面点名品牌的题提及率接近 100%，由看报告的人按主题、意图类型筛选排除。抽屉里的 Query Fan-outs 另导出一轮中文，写进 `meta.fanout_zh`。
- 取代：此前「提及类样本只算发现＋替代」的口径。core 缺省（上传 CSV）仍只看 Discovery，没有变。

## 2026-11-20 售前诊断报告与售后基线报告合为一套模板

- 现行规则：两类报告用同一套渲染，差别只在 Case 的「报告类型」「报告标题」和每题次数；基线报告也带 `facts`、多选现算。
- 取代：基线报告单选读预算切片的旧路径。

## 2026-11-11 门禁输出要看全；采集文件名要用题库题号

- 现行规则：`verify_report_data.py` 的输出不要 `| tail -1`；采集目录文件名必须是题库全局题号。
- 出处：Oraimo 任务里只看最后一行，漏看了 14 项问题明细条数不一致；用原始批次名 `KECHG005_1.json` 时抽屉显示「没有这道题的原始回答」。

## 2026-11-09 回答正文里的商品卡在原文位置渲染

- 现行规则：ChatGPT 商品卡在正文原位渲染；带 title 但缺价格/评分/编号标题的图按文章配图处理。AI Mode、Gemini、AIO 三个平台卡片仍排在正文上方。
- 取代：商品卡一律排在正文上方的做法。

## 2026-11-08 模板样板定为 Botslab G980H 预览（Suda）

- 现行规则：所有报告用同一个模板，样板是 Botslab G980H 预览，不为某个客户另做一版。

## 2026-11-07 数据筛选改为四个多选；引用率样本随模块走（Suda）

- 现行规则：页面顶部吸顶四个多选下拉（地区、平台、意图类型、主题），对全页生效，问题明细不再单独设筛选；引用率的样本随模块走。
- 取代：各模块各自筛选、问题明细单独设筛选的做法。

## 2026-09-22 开放竞品官网进「竞品网站」

- 现行规则：目标品牌与全部竞品（配置竞品 + 开放竞品）的官网都进「自有网站」/「竞品网站」。
- 取代：此前「开放竞品官网不进这一类」。

## 2026-09-18 来源列表新格式

- 现行规则：供应商 2026-09-18 起的批次来源列表已去重并带 `cited_count`，对新格式数据 `_citation_keep_mask` 折叠应为无操作；折叠只针对旧格式采集。

## 2026-09-16 口径静默漂移事故

- 现行规则：口径归 `geo-metrics`，本 skill 的 `verify_report_data.py` 是独立复算；两侧不一致时以 owner 的定义为准并把差异报出来，不单方面对齐。
- 出处：生产侧口径被静默改动，复算侧没跟，门禁报出的差异最终证明是生产侧的问题。详见 `references/case-notes.md`。
