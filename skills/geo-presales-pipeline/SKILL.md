---
name: geo-presales-pipeline
description: This skill should be used when running the full overseas GEO presales flow end to end — from an evaluation Case through Prompt generation, Scrapeless answer collection, crawl integrity, sentiment and rendering, to the customer-facing single-file HTML diagnosis report — or when resuming that flow from any intermediate stage (question bank ready, collection directory ready). It orchestrates stage order and, at each pause point, invokes the dedicated skill (geo-prompt-selection-builder, geo-monitoring for collection and crawl integrity, geo-metrics for metrics and sentiment, geo-presales-report-builder) whose contract governs that stage. Do not use it to define or re-derive any metric caliber or collection rule.
metadata:
  author: 海外 GEO 项目
  version: "2.6.1"
---

# 售前全链路编排：Case → 生词 → 采集 → HTML 报告

## 目标与边界

把一条评测 Case 一路带到可交客户的单文件 HTML 报告。**本 skill 只编排、零新逻辑**：口径、校验、计算、渲染都在被调 skill 及其脚本里。这里只回答两个问题：下一步跑什么；停下来时请哪个 skill 出场。

- 负责：阶段顺序、断点续跑、每个暂停点的分派。
- 不负责：任何指标口径与品牌识别（`geo-metrics`）、采集与采集缺陷的判定规则（`geo-monitoring`）、Claim 判读规则（`geo-metrics` 的 sentiment.md）、写题规则（geo-prompt-selection-builder）。
- 只要指标数字、不出报告时，直接用 `geo-presales-report-builder` 的 `build_report_data.py`（同样要先过采集完整性检查，见 `geo-monitoring`）；只判情感用 `geo-metrics` 的 `sentiment_sentences.py`（做法见 references/sentiment.md）。

## 从哪一段进

| 手里有什么 | 从哪步开始 |
| --- | --- |
| 只有品牌信息，没有 Case | 按 `geo-prompt-selection-builder/references/input-contract.md` 整理成 Case 文件（线上表单数据或本地 JSON 都行），再回到第 1 步 |
| Case（`presales-case-input/v2` payload） | 第 1 步 |
| 已导出的 5 字段题（上传 CSV） | 第 3 步 |
| 采集目录 `<collect>/scraper.<平台>/<REGION>/*.json` | 第 4 步（旧采集目录没有 manifest 时，阶段 -1 按题库逐格清点，缺格暂停） |

## 第 1–2 步：生词

1. 用 Skill 工具 invoke `geo-prompt-selection-builder`，读它的 SKILL.md 和 `references/online-runner.md`。
2. 先归一化 Case：`python3 <skills>/geo-prompt-selection-builder/scripts/normalize_case.py <payload.json> -o normalized.json`。`ok=false` 时把 `errors` 原样交回 Case 上游，不替上游补字段。
3. 按 online-runner.md 和 selection-rules.md 第 1–8 步生词，产出 `bank.json` 和每个市场一份 5 字段上传 CSV（`query,question_zh,topic,diagnosis_intent,tags`）。无人值守时改用 `scripts/run_selection_mode.py` 一条命令跑完。
4. 选词 validator `validate_after_sales_set.py` 与导出脚本 `export_upload_csv.py` 都要退出码 0，然后做一遍语义 review。检查通过只代表确定性门槛通过，不等于客户已批准。
5. 报告要从题库取竞品：`run_selection_mode.py` 的 finalize 会把品牌资料的 `case_fields`、`competitor_selection`、`official_domains`、`locale` 机械并进 `bank.json` 的 `config`。本地手写的题库要自己写 `config.case_fields`，或在 `config.competitors` 写 `{name, domain}`；只写竞品名、没有域名的进不了报告的配置竞品（第 4 步会打警告）。

## 第 3 步：采集（付费）

采集只有一套实现：`<skills>/geo-monitoring/scripts/collect_answers.py`。它直接调 Scrapeless AI Scraper API，按题库行号落盘 `<collect>/scraper.<平台>/<REGION>/<NNNN>.json`，格式和 report-builder、采集完整性检查对齐。

```bash
cd <skills>/geo-monitoring
python3 scripts/collect_answers.py --questions <上传.csv> --out <采集目录> --regions US --dry-run
export SCRAPELESS_API_KEY=...          # 服务器用环境变量；本机没设时自动读 macOS 钥匙串同名项。不写进文件或命令参数
python3 scripts/collect_answers.py --questions <上传.csv> --out <采集目录> --regions US
```

- 售前默认参数：平台为 ChatGPT、Gemini、Google AI Mode、AIO（`chatgpt,gemini,aimode,overview`，AI Mode 和 AIO 是两个平台），每题每平台 1 次，联网搜索和购物卡都开。区域按 Case 的目标市场传，多个市场写 `SG,MY`。
- **先 `--dry-run` 报调用量**，再真实调用。题量、平台或区域超出用户已确认的范围时，先确认再跑。
- 每格独立重试（默认最多 6 次）。失败页、空回答、题面对不上都按 core 的 `answer_validity` 判无效；重试耗尽仍无效的格会移到 `_collector/unrecoverable/`，登记在 `collect-manifest.json`，不进任何分母（integrity D5），各平台分母因此可能不相等。
- AIO 例外：Google 不是每次都出 AI 概览，AIO 接口返回 success 就算采到，空正文记为「本次未触发」，不重试、不阻断，也不进提及分母。
- 中断或部分失败后重跑同一命令即可续采，已经有效的格不会重复付费；要重采已移出的格，加 `--retry-unrecoverable`。
- 鉴权、权限或余额错误（401/402/403）会让整批立即停下，退出码 2。
- 采集写入数据输出目录，不写进 skill 目录。

## 第 4 步起：驾驶脚本跑到报告

```bash
cd <skills>/geo-presales-report-builder
python3 scripts/run_pipeline.py \
  --collect <采集目录> --questions <上传.csv> --case <v8 题库.json 或 Case.json> \
  --lexicon <品牌词表.json> --out-dir <输出目录> \
  --brands "目标,配置1,配置2,配置3" --target <目标品牌> --brand-name <品牌> \
  --regions US [--theme-keywords <主题关键词.json>] [--brand-suffixes "Dash Cam"] [--dry-run]
```

- `--case` 可以直接传 v8 题库 JSON，脚本会取其中的 `config.case_fields` 写成 `<输出目录>/case.json`。
- 阶段 -1 会验收采集目录：没采齐时以退出码 3 暂停，并打印 `collect_answers.py` 的采集命令。驾驶脚本只检查、不代跑付费采集。
- **退出码 3 = 暂停点**，会打印缺什么文件。按下表补齐后**重跑同一命令**续跑。暂停点产物（词表、claims、聚类映射、译文）重跑时不会被覆盖；要重做，先删掉对应文件。其他非 0 退出码是某步脚本失败，看打印的命令和报错排查。
- 阶段 0 采集校验：阻断缺陷（审计退出码 2）是暂停点，修完采集重跑会重新检查（只有通过时才写 `crawl-integrity.passed`，有它才跳过）；警告（审计退出码 1）**不暂停**，逐条看过 `crawl-integrity.json`，需要降级口径的写进报告可用性说明。没传 `--target` 时审计用 Case 的「品牌」做目标品牌。
- 题库主题是当地语言（泰语、阿拉伯语等）时，必须在 Case 写「主题映射」`{题库主题: 中文展示名}`，或传 `--topic-labels "题库主题=展示名,…"`，否则数据生成会报主题对不上。
- **售前诊断报告的情感必做**：不带 `--brands`/`--target` 时，售前 case 在开跑前就暂停（`--allow-missing-sentiment "<理由>"` 才放行）；放行或售后基线缺省跳过情感，报告不出情感模块（问题明细与抽屉也不出情感）。商品卡默认不出，要出传 `--shopping-cards 开`，且采集里至少有一张带目录的商品卡；没有卡时写了开也不出。所有报告是同一个模板（Botslab G980H 预览），缺哪块数据就隐藏哪块，规则见 report-builder render-spec「模块显隐」。
- `--lexicon` 必填：声量份额与提及率排名的分母必须是全部纳入品牌（目标品牌 + 3 个配置竞品 + 开放词表命中），否则算出来的数不成立。换品类时还要传 `--theme-keywords` 与 `--brand-suffixes`，否则主题矩阵落空，品牌名会带品类后缀。

## 暂停点指挥表

**铁律：每到语义暂停点，先用 Skill 工具 invoke 对应子 skill，让它的契约进入上下文后再产出文件。禁止凭记忆写口径，禁止用关键词自动打标。**

| 停在哪 | 请谁出场 | 干什么 |
| --- | --- | --- |
| 第 2 步选词 validator 或导出检查不通过 | `geo-prompt-selection-builder` | 按 errors 改题；新增事实交回 Case 提供方（线上表单或 Case 文件），不在题面扩张 |
| 开跑缺 `--brands`/`--target`（售前诊断报告必做情感） | 用户补参数 | 按展示品牌传 `--brands "目标,配置1,配置2,配置3" --target <目标品牌标准名>` 后重跑；确实不出加 `--allow-missing-sentiment "<理由>"` |
| 阶段 -1 采集未齐 | 用户确认调用量 | `--dry-run` 报数，确认后跑 `collect_answers.py` |
| 阶段 -1 旧目录（无 manifest）清点缺格 | 用户 | 先确认题库和采集目录是同一批（题号取题库 `id` 列，空时按行序）；补采，或确实按现有数据出报告时加 `--allow-incomplete-collect "<理由>"` |
| 阶段 0 采集校验阻断（审计退出码 2） | `geo-monitoring`（references/crawl-integrity.md） | 按缺陷目录逐条定位到平台和文件，修采集后重跑；确实降级口径出报告时加 `--allow-crawl-defects "<理由>"`，理由写进报告可用性说明。警告（退出码 1）不暂停，但同样要逐条看 |
| 阶段 1 词表不存在 | 人工（Suda 或授权人） | 脚本已挖出候选 CSV，由人工冻结成 `brands[].name/aliases/type`。机器分不清品牌名和品类词，**这步不能自动化**；已有同品类冻结词表可直接复用。同时清点引用域名里的同品类厂商站补进词表（见 `geo-metrics` SKILL「品牌词表」），否则这些引用落「其他」 |
| 阶段 2 引用来源未判读超过 5% | 模型或人工判读 | 打开 `report-data.domain-candidates.json`，逐条读域名和页面标题，判成 media_review / ugc / institutional / press_release / other，写回 `geo-metrics/assets/domain-categories.json`；品牌官网改 Case 或词表。不能按关键词自动打标 |
| 阶段 2 数据生成失败 | `geo-presales-report-builder` | 读数据接口契约排障；不要绕过 build_report_data 手写数据 |
| 阶段 3b Claim 抽取 | `geo-metrics`（references/sentiment.md） | 按 Claim 层契约逐单元拆原子 Claim；拿不准的进 review-queue 交 Suda 裁决 |
| 阶段 3d / 3f 两趟聚类 | `geo-metrics`（references/sentiment.md） | claim→attribute、attribute→theme；维度优先于极性，theme 必须中性；输入是去重清单，同一 claim 只判一次 |
| 阶段 4 译文未齐 | 翻译（语义工作，派 haiku 子代理即可） | 按批次翻成 `<批次>-zh.json`：保留 markdown 结构、品牌名与型号留英文、URL 与数值原样、不增删内容、每翻完一条立即落盘。译文必做，报告是给中文读者看的 |
| 阶段 2d 诊断素材（自动） | `geo-gap-diagnosis`、`geo-monitoring` 的既有脚本 | 统计完自动跑，不暂停：`layer_readings.py` → `changeability_domains.py` → `difficulty.py` → `diagnosis_materials.py`（带 report-data，素材包含商品卡一节），输出在 `<out-dir>/diagnosis-prep/`（`materials/materials.md`、`difficulty/`）。售前诊断报告总是跑（Case 写「试跑」也是售前诊断）；正式基线加 `--diagnosis-prep` 才跑。重跑请先删该目录 |
| 阶段 5c 竞争与优化难度模块（可选） | `geo-gap-diagnosis`（`scripts/difficulty.py`） | 要在报告里出这个模块，重跑时加 `--difficulty <outdir>/diagnosis-prep/difficulty`；不加时难度只给诊断写作和 5d 的障碍检查用 |
| 阶段 5d 缺诊断（售前诊断报告必做） | `geo-gap-diagnosis`（references/diagnosis-writing.md） | 读 2d 的素材包；抓官网（`facts_draft.py crawl`）核对一手来源、需要时跑页面缺口（`page_gap.py`）；有客户官网 SEO 诊断报告的先读一遍；按写法规范写 `diagnosis.json`，重跑时加 `--diagnosis`（接入时自动用 2d 的难度做障碍检查）。缺了流水线暂停，不出报告；确实不出加 `--allow-missing-diagnosis "<理由>"` |
| 阶段 6 渲染完成 | 浏览器验证 | 逐个切换国家、平台、主题，确认各模块有数、无空白、无变形；判据见 report-builder 的渲染规范 |

阶段 3 的机器工序（3a 抽取、3c/3e 去重清单、3g 回装、3h 统计、3i 接入）由脚本自动跑，不需要分派。3h 和 3i 的正向占比都调 `geo-metrics` 的 `geo_presales_core/sentiment.py`，只有这一份计算。

## 完成与出口

- 完成标准：HTML 渲染成功，`verify_report_data.py` 与 `check_engine_parity.js`（阶段 5b，页面多选计算引擎与预算切片对账）都通过，浏览器检查筛选（含多选组合）无空白、无变形。命令跑完不算完成。
- 售前诊断报告必须有「情感」模块：缺 `--brands`/`--target` 时流水线在开跑前暂停，不算完成；确实不出要显式 `--allow-missing-sentiment "<理由>"`。
- 售前诊断报告必须有「诊断与行动」模块：缺 `diagnosis.json` 时流水线停在阶段 5d，不算完成；确实不出要显式 `--allow-missing-diagnosis "<理由>"`。
- 替换已交付报告，或修复抽取器后重跑 → 先读 report-builder 的《重跑与产物卫生》，隔离重跑，不许原地覆盖。
