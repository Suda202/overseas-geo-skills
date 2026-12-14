# geo-metrics 更新记录

## 1.10.1（2026-12-14）

- 删除无调用方的题库与配置校验旧实现（`questions.py`、`crawler.import_crawl`、`config.normalize_config` 及其辅助函数）。core 的配置模块只保留 `all_objects`。

## 1.10.0（2026-12-14）

- 词表默认用品牌名做别名。可显式关闭，避免把普通词当成品牌。
- 试跑与诊断按题号关联多轮采集文件；推断官网时只读取实际引用，保留多个别名推得的域名。
