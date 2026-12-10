# 已验证案例备注(数据快照,随任务时间点固定)

本文件收录 SKILL.md 中引用的历史案例细节。这些是特定任务时点的数据快照,用于理解规则的来历;数字不随采集更新,不要当作当前口径或预期值。

## Bewinch(2026-09,东南亚净水器)

- **双 Case 版本教训**:磁盘上同时存在两份 Case——`2026-09-14-case/case-fields.json`(初版)与 `2026-09-14-client-crosscheck/case-fields-updated.json`(客户核对版),竞品集不同。取错会让整份报告的竞品对比失去意义。这是 SKILL「Case 记录必须以客户确认后的最新版本为准」规则的出处。
- **采集缺陷规模**(跳过采集完整性检查就会把这些当成品牌表现):AIO 21 条空答案、Perplexity 103 条空 URL 占位、ChatGPT 73 条题面缺失。
- **开放品牌词表规模**:词表命中 96 个品牌;前端榜单只展示 5 行,其余 91 个在环形图合并为「其他品牌」。
- **空答案导致分母不等**:AIO 因 8 条空答案,Discovery 分母为 60,其余平台为 68。

## Botslab(2026-09,行车记录仪)

- `mentioned_<brand>` 字段层混用的实测后果:报告口径写 4.44% 提及率,按正文口径实际是 0/89(细节见 `../../geo-monitoring/references/crawl-integrity.md` 与缺陷目录 D1)。

## 2026-09-16 口径静默漂移事故(变更纪律出处)

见归档的 `90-历史归档/旧版与过程稿/退役skill/geo-presales-report-editor/SKILL.md`「底层的归属与变更纪律」一节;该事故同时推动了 prompt-builder v4.8.0 对 CSV `question_types` 契约的修正(Verification / Accuracy / Category Awareness 不再带 `sentiment`)。

## 从 SKILL.md 正文移入的案例(2026-12-10)

- **Bewinch 翻译截断**:8 条 5-7.5K 字符的回答被翻译代理截到约六成,键齐全,静默入库。由此在 `attach_translations.py` 回填时加了截断门禁(`meta.translation_length_suspects`,`--strict-length` 可阻断)。
- **Bewinch 浏览器遍历**:两轮「45 切片全通过」实际只反复测了一个切片,原因是脚本开头缓存的 tab 按钮引用在第一次点击后即失效(`buildTabs()` 用 innerHTML 重建)。
- **Bewinch 缺 `meta.questions[].intent`**:明细表正向情感占比列整列显示「—」。
- **Botslab/Bewinch 体积**:有 `facts` 时 HTML 不嵌预算切片,Botslab 报告从 12.9MB 降到 3.9MB。
- **Oraimo(2026-11-11)**:`verify_report_data.py` 失败时只看了 `| tail -1`,最后一行是切片统计而非失败原因,漏看了 14 项问题明细条数不一致。
- **采集文件名(2026-11-11 实测)**:用原始批次名 `KECHG005_1.json` 时,抽屉显示「没有这道题的原始回答」,因为 `details` 的键由文件名决定。
- **2026-09-16 口径静默漂移**:生产侧口径被静默改动,复算侧没跟;`verify_report_data.py` 报出的差异最终证明是生产侧的问题。同一事故的完整记录见上一节。
