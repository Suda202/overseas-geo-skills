# Claim 层契约(evidence_text → Claim → Attribute → Theme)

情感分析的正式结构。2026-09-20 由 Suda 定稿;**2026-09-21 明确为三层各由一趟独立工序产出——抽取只出 Claim,Attribute 与 Theme 各做一趟聚类**。此前只有「整句判方向 + 标签归纳」两档降级形态,没有 Claim/Attribute 层。本文件是四层结构的唯一定义点。

## 为什么要拆层

一段回答常同时包含多个意思,不拆就无法判断 AI 到底在评价哪一面,同类信号也无法稳定汇总。示例:

> "Profound is powerful and easy to use once configured, but setup can be complicated and pricing isn't publicly available."

拆解后:

| AI 原文片段(evidence_text) | Claim(标准化语义判断) | Attribute(相近 Claim 的聚类) | Theme(Attribute 的聚类) | 情感 |
|---|---|---|---|---|
| "Profound is powerful" | 产品能力强 | 功能强大 | 产品能力 | 正向 |
| "easy to use once configured" | 易用性好 | 上手容易 | 易用性 | 正向 |
| "setup can be complicated" | 上手难度高 | 配置复杂 | 易用性 | 负向 |
| "pricing isn't publicly available" | 未公开定价页 | 定价不透明 | 价格 | 负向 |

三种不同说法归一到同一 Attribute 是必要的:「未公开定价页」「要联系销售报价」「没有自助定价页」业务上是同一类问题,不归一就会把同类信号打散成零碎结论。

**Theme 是什么(2026-11-09 定,三条同时满足才成立)**:

1. **买家比较选项时的一个维度**——买家会拿它比「A 比 B 好在哪」,能说出哪家强哪家弱。矩阵的价值是在同一把尺子上看各家被 AI 说成什么,反推不出强弱的说法不成维度。
2. **能和品类选购标准对齐**——品类认知题里 AI 列出的选购标准、或业务范围的买方约束里能对应上一条。Theme 层就是和品类认知对齐的那一层,对不上就回答不了「AI 重视这条、品牌有没有形成认知」。
3. **正负两种说法都落在同一行**——「价格低」与「价格偏高」都在「价格」,「夜拍好」与「夜间模糊」都在「夜间与低光」。带了方向就只能放一种说法,没法横向比。
4. **语义独立,主题之间不重复、不重叠**(Suda 2026-11-09)——一个主题只回答一个买家会横向比较的问题。具体要求:
   - 两个主题不能是同一个维度换名字,也不能一个是另一个的子集(「售后」与「客服与售后」只能留一个);
   - 同一个 attribute 只能挂一个主题,不能同时出现在两行;
   - 主题名之间不要共享关键片段来指同一件事(「智能与安全功能」和「数据隐私与安全」共享「安全」,但一个说功能、一个说隐私,是两件事,保留并各自写清);
   - 限定词(夜间、高温、强光、小户型)放在 attribute 里当修饰,不单独成主题,除非这个限定本身就是买家的选购约束。
   判据是「这句话回答的是哪个选购问题」:答「夜里拍得清不清」归夜间与低光,答「画面整体清晰度」归画质,答「能不能拍到侧后方」归多路与车外覆盖。
   聚类写完跑 `sentiment_sentences.py claims-theme-audit --claims claims.json` 自检:一对一、重名、子集关系报错;共享片段、attribute 里串入别的主题名、整行都是「整体/综合」说法给提示。

**Theme 必须中性**:「定价不透明」与「价格有竞争力」方向相反,但都归入 Theme「价格」——只有这样才能在同一高层维度上比较本品与竞品各获得哪些正负认知。

**不是 Theme 的两类(2026-11-09)**:

- **推荐结果**:被推荐、上榜、「整体口碑与推荐度高」这类。这是可见度层已经算过的提及率和排名,再进情感是重复计量,还会把推荐多的品牌正向情感占比抬高。Botslab 实测 158 条「整体口碑与推荐度高」几乎全是「我会先看 VIOFO 和 Vantrue」这类句子。
- **评价行为**:说得好、好评、专业点评。这是「怎么说」,不是「说什么」。

这两类若仍有信息,收进已经存在的维度下做 attribute(例如品牌可信度),不单开行。聚类时遇到这两种说法,回到 Claim 层先按 judgment-rules.md「不提取的句子」查一遍,能去掉的去掉,剩下的归进具体维度。

**Attribute 不重复 Theme(Suda 2026-10-21)**:Attribute 写成独立的描述短语(「房源多、覆盖广」「房源少」「中文沟通方便」),不写「房源供给 > 充足」这种「主题 > 形容词」——Theme 已是矩阵的行和下钻分组,Attribute 再带一遍主题是重复;而且通用形容词(充足 / 好用 / 可信)会把不同品牌被夸的具体点抹平。粒度以「同义说法归一、不同卖点分开」为准:「房源数量多」「房源覆盖全面」是一个 attribute,「中介资质可查」与「中文沟通方便」是两个,这样同一主题下各品牌的代表描述才会因聚类结果而不同(Housebell 实测:中介服务一行 PropertyGuru 是「中介资质可查」、Housebell 是「中文沟通方便」、SRX 是「中介信息透明」)。

## 四层与字段

| 字段 | 作用 | 示例 |
|---|---|---|
| `evidence_text` | 支撑该 Claim 的 AI 回答原文片段(来自 units 的 `unit`),用于溯源 | "Pricing isn't publicly available." |
| `claim` | **标准化后的语义判断**,同义说法应写成同一短语;不是原文摘抄 | 未公开定价页 |
| `attribute` | **多个相近 Claim 的聚类**,独立描述短语、自带极性、不带主题前缀,跨品牌通用 | 定价不透明 |
| `theme` | **Attribute 的再聚类**,高层中性主题(三条判据见上「Theme 是什么」) | 价格 |
| `sentiment` | 正向 / 负向(不设中性层,不单独存储) | 负向 |

命名语言随报告语言。**Attribute 带极性、Theme 中性**,这是两者的分工。

最小结构化单位:**Prompt × 平台 × 回答 × Brand × Claim**。

## 处理链路

```
AI 回答 → evidence_text →[抽取]→ Claim →[聚类 1]→ Attribute →[聚类 2]→ Theme → 聚合统计
```

三层各由一趟独立工序产出,**抽取不产 Attribute / Theme**:

- `extract`(确定性):按品牌切出单元 → 即 evidence_text 候选。
- **抽取环节**(语义,可并行分片):逐单元读,只产出 `claim` + `sentiment` + 指回单元的 `unit_index`。不判事实真假;品牌未提及或无明确倾向的不生成 Claim,不记中性、不补值;只说使用前提、配件要求、安装条件而不带评价的句子同样不生成(见 judgment-rules.md「不提取的句子」)。
- `claims-cluster-list`(确定性):把 claim 收敛成**去重清单**(distinct 值 + 计数),作为聚类的输入。
- **聚类 1 · claim → attribute**(语义,全局一次):在去重后的 claim 清单上做,把相近 claim 归到同一 attribute。
- **聚类 2 · attribute → theme**(语义,全局一次):在去重后的 attribute 清单上做,把 attribute 归到高层中性主题;主题要过「Theme 是什么」的三条判据,推荐结果和评价行为不单开主题。
- `claims-assemble`(确定性):用两张映射表回装——`unit_index` 必须指向真实单元、品牌必须与单元一致、方向只允许正/负、**每个 claim 必须有 attribute、每个 attribute 必须有 theme**。产出 `claims.json`。
- `claims-metrics`(确定性):按下方口径出指标。

**为什么聚类要在去重清单上做、且与抽取分开**:聚类的判断对象是「这个说法属于哪一类」,与它出现在哪条回答、哪个品牌无关。若在抽取时逐条顺带赋值,同一条 claim 会被重复判几十次、同一个 attribute 会被各回答各起一个名字——实测同一份报告里「服务与售后」与「服务与覆盖」并存、同一 attribute 挂到两个 theme。分开做还有两个好处:聚类结果是一张**可逐行人复核的映射表**(claim→attribute、attribute→theme),且同一 attribute 结构上只可能有一个 theme,漂移无从发生。

## 统计口径(不得自行变通)

**统计基础是 Claim occurrence(claim 的出现次数)**——不是 attribute、也不是句子。

- **回答内去重**:同一回答内,同一品牌 × 同一 **semantic claim 只计 1 次**;同一 Attribute 下的**不同 Claim 各计一次**;**跨回答分别计数**。`claims-metrics` 按 claim 文本(压空白 + 忽略大小写)做确定性兜底去重。
- **正向占比** = 正向 Claim 信号数 ÷ 正负向 Claim 信号数合计。
- **跨平台**:先算各平台正向占比,再对**有有效信号的平台等权平均**;**无有效信号的平台不补 0**。
- **Attribute / Theme 是分组维度,不进分子分母**:矩阵按 Theme × 品牌展示正向情感占比;计数最高的 attribute 留作下钻证据,但分组求和恒等于 claim 信号总数。

## 状态语义

| 状态 | 处理 |
|---|---|
| 回答未提及品牌 | 标「未提及品牌」，不进入情感分母 |
| 提及品牌但无明确情感 | 标「未识别到明确情感」，不记中性、不进入分母 |
| 同一 Attribute 下有多个 Claim | 属正常：Attribute 是聚类层，本来就会收多个 claim；统计上**各计一次**，明细全部保留 |
| 回答命中多个品牌 | 本品与竞品各自保留自己的 Claim / Attribute / Theme / 方向 |

## 边界

- **不判断客观事实真假**。FactCheck 结构预留在 Claim 层(可独立验证的事实判断落在 Claim,不以 Attribute/Theme 作真假对象),售前诊断本期不启用。
- 只有回答明确涉及品牌、包含具体评价、且带明确正负倾向时才生成 Claim;品牌事实、功能描述、简单列举、无好坏倾向的描述都不是情感信息。
- 开放竞品只在提问明细层做同样识别,用于回查与补充展示,**不进入统一基线矩阵**。

## 与旧句级形态的关系

旧的 `<品牌>-labels.json`(整句正/负)与 `compute` 子命令是**降级形态**:它答不了「AI 在评价哪个方面」。2026-12-14 起报告接入(`attach_sentiment.py`)只认 Claim 层,句级 labels 不能再进报告;`compute` 只留作单独核对句级判读。

**重跑与迁移**:跑过之后需要修复抽取器或替换已交付报告时,按 `geo-presales-report-builder/references/rerun-and-artifact-hygiene.md` 执行——Claim 路径的索引基座是 `claims.json` 的 `unit_index`,重抽 units 后旧 claims 整体失效,**不能改索引硬套**;按该文档的内容键规则迁移。共同底线是确定性清洗不得改变任何人的语义判断。

**Claim 路径的产物清单**(缺一不可,重跑时按内容键迁移而非按数组位置):
`claims-raw.json`(抽取,claim 级)、`claim-attributes.json`(聚类 1)、`attribute-themes.json`(聚类 2)、`claims.json`(回装)。改聚类只需重跑 `claims-assemble` 之后的步骤,不必重抽 claim。
