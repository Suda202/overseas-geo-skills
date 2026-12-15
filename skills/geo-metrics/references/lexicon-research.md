# 品牌词表调研

词表里每个竞品和开放品牌只调研一次：查标准名、别名、官网，写回词表并打 `researched` 标记。之后换一批采集、跑基线、续跑报告都复用这份结果，只有新收进词表的品牌要补查。

## 什么时候做

- 第一次冻结词表后，用它算指标之前。
- `mine_brand_lexicon.py --check` 或引用域名补判给词表加了新品牌之后。只查新加的，已调研的不再列出。
- 流水线阶段 1b 在词表还有待查品牌时暂停，打印要跑的命令。

## 谁不查

- 目标品牌：名称、别名、官网只用品牌方给的（geo-metrics SKILL「品牌词表」）。
- `same_category: false` 的别的品类品牌：不进竞品网站，也不进竞品对比，查了不改任何读数。

## 怎么查

```bash
python3 scripts/research_lexicon.py prepare --lexicon <词表.json> --out <目录>
# 读 <目录>/lexicon-research-todo.jsonl，联网逐个查，结果写 <目录>/lexicon-research/batch-NNN.jsonl
python3 scripts/research_lexicon.py merge --lexicon <词表.json> --out <目录>
```

每个品牌至少看两处：品牌官网的「关于我们」或页脚（正式名、公司名、各市场站），再加一个独立来源（维基百科、应用商店开发者页、行业目录、当地主流媒体）。联网按 `shared/scripts/net.py`。

每行一个品牌：

```json
{"name": "词表里的 name，一字不改",
 "aliases": ["全称", "缩写", "旧名", "本地语言名", "AI 常单独提起的子品牌或产品名"],
 "case_sensitive_aliases": ["别名里是常用英文词的，按要认的大小写写在这里"],
 "official_domains": ["brand.com", "brand.co.uk"],
 "same_category": true,
 "evidence": ["https://brand.com/about", "https://en.wikipedia.org/wiki/Brand"],
 "note": "需要人看的情况写这里，例如同名公司、被收购后单独经营"}
```

- **标准名**不在这里改。查到 `name` 写错了（带了产品线、用了不常见的写法），在 `note` 里写出建议的名字，由人改词表和 Case 后再并。
- **别名**按 geo-metrics SKILL「别名收什么」：只收现有规则认不出的有效写法。不穷举型号，不收通用品类词。同集团其他品牌、同名公司不收，写进 `note`。
- **官网**收品牌自己运营的站：主站、各国家或地区站、旧域名（还在跳转的）。经销商、应用商店页、社媒主页不收。
- **same_category**只在查到的业务和本品类明显不同时改成 `false`，拿不准不写。
- 查不到官网的照样交一行，`official_domains` 留空、`evidence` 写查过的页面，避免下次重复列出。

## merge 怎么处理别名

重复别名，以及按词表现有规则已能认出本品牌的写法，直接跳过，不写入词表，也不阻塞标记「已调研」。例如已有 `Zen Leaf`，再交 `Zen Leaf Ceremonial` 会跳过。现有规则认不出该写法时，仍照常校验。跨品牌归属冲突仍会退回。

### 会退回的情况

| 退回原因 | 怎么改 |
|---|---|
| 不在待查清单 | `name` 和词表逐字一致；目标品牌、别的品类品牌、已调研的不要交 |
| 没有依据网址 | 至少一条 `http(s)://` 网址 |
| 别名或域名已归别的品牌 | 确是同一家就先在词表里合并两条；不是就删掉这项 |
| 别名是常用英文词 | 确要收就同时写进 `case_sensitive_aliases`，原文写法逐字相同才算提及 |

合格的部分照常写回，退回项写 `lexicon-research-rejected.jsonl`。有退回的品牌暂不打 `researched` 标记，仍留在待查清单；改完只交退回的那几项再跑 `merge`。有退回或漏查时退出码 1。

## 写回后

词表条目多一个字段：

```json
"researched": {"date": "2026-12-14", "evidence": ["https://…"], "note": "…"}
```

识别和指标不读这个字段，只有 `research_lexicon.py` 和流水线用它判断还要不要查。要重查某个品牌，删掉它的 `researched` 再跑 `prepare`。
