# 社区与评价站：每个站用什么通道抓

收需求信号里的评价、社区原话时，先在这里查目标站走哪个通道，再派活。站点该不该收由 [signal-sources.md](signal-sources.md) 的行业表、市场表决定；本文件只回答「能不能抓、怎么抓」。表里没有的站，先按文末「怎么测一个新站」测过再派。实测日期 2026-10-27，测试记录在项目 `references/community-scrape-probe/`。

## 先查这几条

1. **评价平台优先走 `collect_reviews.py`**：Trustpilot、Google Play、App Store、Google Shopping、Google 地图都走它，用法和单价见 signal-sources.md。
2. **其余站先 `net.py fetch`**：直连（免费，15 秒超时）被拦时脚本自动改走 Scrapeless 不带 JS（付费，每页 1 次），再退 Wayback，`--country` 填目标市场。`net.py render` 无头 Chrome（免费）只用在直连 200 但正文是 JS 空壳的页面（Pantip 帖子改用 `net.py pantip`，见第 4 条），被拦的页面上它基本超时（2026-11-09 实测 3/3、每次 68 秒）。不需要登录的页面不进 Suda 已登录的浏览器。
3. **Scrapeless 开 JS 渲染反而更差**：Reddit 弹人机验证，Facebook 报 `Navigating frame was detached`，X 报隧道连接失败，topuniversities 同样报 frame detached（2026-11-09）。`net.py fetch` 已不再开 JS 重试。
4. **列表页能读不等于帖子能读**：下表多数站只测了版块页或列表页，真要收原话先拿一个帖子页再测。Pantip 静态 HTML 里的评论是模板占位符，评论是页面加载后另请求评论接口取的：用 `net.py pantip <帖子 URL> --country TH`，本机能直连时调评论接口（免费），境内模式或直连失败时经 Scrapeless 网页代理 v2 的 JS 渲染、在页面里请求同一接口（每帖 1 次付费，约 17–48 秒，2026-11-11 实测一帖 30 条评论全拿到），不需要本机 Chrome。单纯开 JS 渲染取页面拿不到评论，给代理加请求头也不转发。
5. **本机连不上的站只能走代理**：Facebook、X、Instagram、Threads、HardwareZone 直连都超时（本机没有系统代理）。`net.py fetch` 对这几个站和 7 天内直连被拦过的域名自动跳过直连；多个页面一次传给 `fetch` 并发取。
6. **找不到入口就先搜帖子**：Facebook 群首页翻不了页，用 `net.py search '站名 关键词'` 先拿帖子固定链接，再逐帖取。
7. **`net.py search` 不认 `site:`**：Scrapeless 的 Google 搜索把 `site:` 当普通词，返回的大多是别的站（2026-11-11 实测 `site:rtings.com dash cam`、`site:capterra.com <竞品名>` 都没有本站结果）。要搜某个站的页面，把站名当关键词写进去（`capterra <竞品名> reviews`、`pantip ดูซีรีส์จีน`），再按结果里的「链接：」行筛本站域名。
8. **境内服务器设 `GEO_NET_DOMESTIC=1`**：所有网页走 Scrapeless 代理；Reddit 只剩帖子网页版（`--proxy`）可取，Pantip 帖子走 `net.py pantip`（Scrapeless 渲染）照常可取，`net.py render` 改经代理不开 JS 取（RTINGS 能取到，GlobalSources 被 AWS WAF 拦），见 runner-ops.md「境内服务器」。下表「直连」一列在境内模式下都改走代理。

## 通用平台

| 站点 | 通道 | 能拿到什么 | 备注 |
|---|---|---|---|
| Reddit | `net.py reddit <搜索词> [--sub 版块] [--gl 市场]` 找帖；`net.py reddit <帖子 URL>` 读帖 | 找帖：Google 搜到的 reddit.com 帖子（标题、版块、评论数、摘要）；读帖：主帖标题与正文、点赞、评论数、日期，约 20–25 条顶层评论（作者、点赞、日期、单条链接、正文） | **Reddit 2026-11-13 停了 RSS**（官方公告，公共 API 2027-03 关闭），本机实测全部 404。现在两步都付费：找帖经 Scrapeless 的 Google 搜索（每次 1 调用），读帖经 Scrapeless 代理取网页版（每帖 1 次）。Reddit 自己的搜索页、`.json`、old.reddit、无头 Chrome、PullPush 都不通。**找帖换 3–4 种说法各搜一次**：2026-12-01 行车记录仪 3 个主题实测，每主题 1 次 Google 搜到 24 帖，再各加 3 种说法到 85 帖、全部切题；同一主题让 Gemini、Google AI Mode、Perplexity（联网）各答一次，可读的 39 帖和 Google 的 85 帖只重合 1 帖，单价贵约 100 倍，所以不用 AI 平台找帖。挑最相关的 3–5 帖逐帖读（只搜不读拿不到评论层）。少数帖子网页版只回空壳或人机验证页，脚本对缓存的空页重取一次，仍读不到的记进未覆盖来源。热度：找帖结果的评论数、读帖的点赞和评论数写进需求信号「出处」，只作主题优先级依据的参考，不排序 |
| Hacker News | `https://hn.algolia.com/api/v1/search?query=<词>&tags=comment` 与 `/api/v1/items/<id>`（直连 JSON，免费） | 评论全文、作者、时间；按 id 可逐条核对原话 | 开发者、AI 基础设施类品类的买家讨论多在这里（2026-11-10 一个 GPU 云客户拿到约 30 条相关评论，含具体卡型的租价）。出处写 `https://news.ycombinator.com/item?id=<id>` |
| Facebook 公开群 | `net.py fetch <帖子URL> --country SG --proxy --raw` | 帖子正文和大部分评论（8 条拿到 6 条） | 直连返回 400 登录页，必须加 `--proxy`。正文在内嵌 JSON 的 `message.text`，评论在 `body.text`，要去重。群首页只显示 2 帖、品牌主页 1 帖，翻不了页。不经过 Suda 的账号 |
| Google 地图评价 | `collect_reviews.py google-maps "<店名 分店 城市>" --country sg --lang en --match <品牌>`，或给 `place_id:<ID>` | 评价原文、星级、日期、单条评价链接；每 10 条计一次费（单价见 signal-sources.md） | 搜索词可能落到别的分店，脚本打印匹配到的商家名，`--match` 不符就记失败（这一次照样计费）；`--sort lowest` 先取差评找决策摩擦；只打星没写字的评价不收（新加坡一家店 20 条里有 8 条）；外语评价取原文不取机翻。Scrapeless 的地图采集器已下线（15002），无头 Chrome 只看到受限版页面，都不能用 |
| Trustpilot、Google Play、App Store | `collect_reviews.py` | 评价正文 | Trustpilot 用 `collect_reviews.py trustpilot <域名>`，原文完整、每条可在 `raw/` 核对；直接抓 trustpilot.com 网页会被 WAF 挡或被截断（2026-11-10 WebFetch 把引文截到 125 字以内），不要用网页通道代替。无头 Chrome 也能读 Trustpilot；App Store 另有苹果公开 RSS（`itunes.apple.com/<区>/rss/customerreviews/page=1/id=<id>/sortby=mostrecent/json`，每页 50 条），YOUKU 美区 50 条、泰区和新加坡区 0 条，原因未确认 |
| YouTube | 直连 | 视频页、搜索页 | 评论正文没测 |
| TikTok | 直连 | 只有页面外壳 | 正文没拿到 |
| Threads | 有通道拿到主页 | 简介、粉丝数 | 帖子和回复没测 |
| LinkedIn 公开内容页 | 直连 | 页面可读 | — |
| Instagram、Quora、X | 不通 | — | Quora 被 Cloudflare 拦，三个通道都试过 |

## 按行业的评价站（对应 signal-sources.md「按行业收评价和社区」）

| 行业 | 直连 | 无头 Chrome | 只有 Scrapeless | 不通 |
|---|---|---|---|---|
| B2B 软件 | LinkedIn 公开页 | — | TrustRadius、Capterra（`net.py fetch` 直连 403、自动走代理后拿到完整评价，前提是产品在站上有档案，先用站内搜索确认） | G2（DataDome：代理、Scrapeless unlocker 开 JS、无头 Chrome 都挡；2026-11-30 至 12-01 实测有界面的真 Chrome 用临时 profile 时好时坏：一次能读 10 条完整评价、换排序和星级筛选能取到不同的 10 条，同日再跑全部被挡；`?page=N` 被重定向回第 1 页。G2 使用条款限制未授权的自动化采集和绕过反爬，自建通道不作正式来源；要批量取 G2 评价先评估 Bright Data、Apify 等专用服务或 G2 官方 API，接入前确认数据授权）、Gartner Peer Insights |
| B2B 服务与代理 | Sortlist | — | Clutch、DesignRush | — |
| 工业品 | Alibaba | Global Sources | Made-in-China | ThomasNet |
| 医疗器械 | FDA MAUDE、COPD360social | — | — | — |
| 消费电子 | Amazon 商品页（.sg/.co.jp） | RTINGS | Best Buy、Wirecutter | Amazon 评价列表页（要登录；改用 `collect_reviews.py google-shopping`） |
| 美妆保健 | iHerb | — | — | Sephora 新加坡站 |
| 内容与流媒体 | MyDramaList 单篇评论 | — | — | — |
| 本地生活 | — | — | — | TripAdvisor、Yelp |

## 按市场的本地社区（对应 signal-sources.md「按目标市场换成当地平台」）

| 市场 | 直连 | 无头 Chrome | 只有 Scrapeless | 不通 |
|---|---|---|---|---|
| 新加坡 | RenoTalk、Qanvast | — | HardwareZone（版块和帖子页都能读）、Carousell | KiasuParents（403）、Seedly（只有前端外壳）、Shopee、Lazada |
| 马来西亚 | Lowyat（版块和帖子页都能读） | — | 佳礼 Cari | — |
| 泰国 | Wongnai、Jeban、Pantip 版块页 | Pantip 帖子页（实测 118 层评论全拿到） | Dek-D | — |
| 韩国 | Naver 搜索（블로그/VIEW）、지식iN、Clien、DCinside、Danawa、코인판 | — | 뽐뿌、FMKorea | 더쿠、쿠팡 |
| 台湾 | PTT 版块列表 | Mobile01、momo 购物网 | — | Dcard（Cloudflare） |
| 香港 | 香港討論區、OpenRice | LIHKG | — | — |
| 日本 | Amazon JP、价格.com 列表页 | — | — | — |

Naver Cafe 列表框架直连能读，帖子正文多数要先加入 Cafe，没测。韩国老站是 EUC-KR 编码，按 UTF-8 解码会乱码（Naver Cafe、뽐뿌）。

## 怎么测一个新站

1. 拿一个真实的帖子或评价页 URL，用 `net.py search '站名 关键词'` 搜出来，不要凭印象拼：价格.com、MyDramaList、App Store 第一轮都因为 URL 是猜的被误判成不通。
2. 按第 2 条的顺序试三个通道。
3. 判断「能读」看正文：里面要有那条帖子或评价原文，而且不是验证页、登录页、404 页。只看 HTTP 200 或关键词会误判：ThomasNet 的 404 曾被判成能读，PTT、Lowyat、DCinside、Danawa、Coinpan 曾被判成不通，直连复核都能读。
4. 测完把结果补进上面的表，写明日期。
