# geo-metrics 更新记录

## 1.11.1（2026-12-14）

- 词表调研的部分退回不再打 `researched` 标记，补交退回项时不会被当成已调研品牌拒收。
- 修正声量份额：分母是提及至少一个纳入品牌的有效回答数，每条回答只计一次；没有符合条件的回答时显示为缺失。

## 1.11.0（2026-12-14）

- 新增词表调研 `research_lexicon.py`（prepare / merge / check）与 [lexicon-research.md](references/lexicon-research.md)：竞品和开放品牌的别名、官网各查一次，校验后写回词表，打 `researched` 标记，后续采集复用。目标品牌和别的品类品牌不查。

## 1.10.1（2026-12-14）

- 删除无调用方的题库与配置校验旧实现（`questions.py`、`crawler.import_crawl`、`config.normalize_config` 及其辅助函数）。core 的配置模块只保留 `all_objects`。

## 1.10.0（2026-12-14）

- 词表默认用品牌名做别名。可显式关闭，避免把普通词当成品牌。
- 试跑与诊断按题号关联多轮采集文件；推断官网时只读取实际引用，保留多个别名推得的域名。
