from __future__ import annotations

import re


# 失败页判定。签名必须**指向助手自身出错**，不能是给用户的建议。
#
# 刻意不写裸 `try again`：正常回答里会出现「滤芯堵了就再冲一次」这类建议，
# 全句匹配会把它们误判成失败页。要匹配的是自我指涉的措辞
# （"Could you try again?" / "I encountered an error" / "unable to generate a response"）。
#
# 2026-09-16 补：实测 `I encountered an error doing what you asked. Could you try again?`
# 与 `I am unable to generate a response at this time.` 在旧表下判为有效，
# 会让失败页静默进入可见度分母（botslab topic_2 实测分母 90 应为 89）。
#
# **已知边界**：这是纯词法匹配，没有长度或位置约束，因此含这些词写的**短**正常回答
# 会被判成失败页、静默剔出分母（例如用户评价「我的第一台出过问题但售后很快换新」）。
# 曾试过加长度约束，但失败页实测 60–200 字符、误报例 101 字符，落在同一区间，
# 词法 + 长度分不开；Suda 2026-09-16 裁定不做长度约束，只补签名。
# 实测暴露面：三个数据集 240 条回答里只有 1 条含签名词且判定正确——属机制隐患，非现行错误。
# 后续若发现某批数据有效回答数偏低，先查这里。
#
# 2026-09-18 补：签名**只在剔除引用定义行后**匹配。引用定义行（`[1]: url "标题"`）是采集交付的引用数据，
# 不是助手正文；URL 和标题里的词会和签名拼出跨词匹配（Trip.Biz scraper.chatgpt/SG/0025、0026 实测）。
#
# 2026-11-13 只留三类实测拦对过的（Suda「删这三条」）：空回答、页面污染、报错页。登录页、拒答、占位符三条
# 删掉：全库（评测数据、交付、历史归档）一次真命中都没有，登录页那条还把 6 条正常回答（讲怎么在 App、
# 政府网站、云平台上登录账号）误判成无效、反复付费重采。拒答也是 AI 的真实表现，算「没提到」说得通，不该重采。
# 原 REFUSAL 里的平台故障说法「unable to generate a response」并进报错页。
INVALID_SIGNATURES = [
    # 页面污染：采集把 Google 页面框架（复制/分享面板、反馈按钮）连同侧栏来源卡片摘要一起抓进了正文。
    # 2026-10-10 实测 Botslab 端到端 scraper.overview/US/0005 首次尝试：免责声明之后 35% 的正文
    # 是界面文字和 Reddit/Facebook 网友原话（「I like my Thinkware X1000」），会凭空制造品牌提及。
    # 不能只剥掉按钮文字当作有效——污染段边界不可靠，整条重采。放在 ERROR_PAGE 前，原因才报得准。
    ("PAGE_CHROME", re.compile(
        r"Share public link|Good response\s*Bad response|Copied to clipboard\s*Failed to copy", re.I)),
    ("ERROR_PAGE", re.compile(
        r"\b(something went wrong|internal server error|bad gateway|service unavailable"
        r"|try again later|could you try again|i encountered an error|an error occurred"
        r"|error (?:doing|while doing) what you asked"
        r"|unable to generate (?:a |an )?(?:response|answer|reply))\b", re.I)),
]

# 引用定义行：`[编号]: url "标题"`（chatgpt / gemini 交付格式）。
REFERENCE_LINE = re.compile(r"^[ \t]*\[\d+\][ \t]*:.*$", re.M)


# 各平台回答正文所在字段（task_result 下），所有统计与清洗脚本只读这一张表。overview 用 content；
# AI Mode 用 result_text（result_md 混有 base64 图片与 HTML 块）；Grok 用 full_response（raw_response 带
# <grok:render> 标签）；Alexa 用 md_text（raw_text 带 {ref cite_…} 标记）。未登记平台读 result_text。
from .platforms import ANSWER_FIELDS  # noqa: E402

ANSWER_FIELD = dict(ANSWER_FIELDS)  # 平台登记表 platforms.py 是唯一来源
DEFAULT_ANSWER_FIELD = "result_text"


def answer_field(platform: str) -> str:
    return ANSWER_FIELD.get(platform, DEFAULT_ANSWER_FIELD)


def answer_body(task_result: dict, platform: str) -> str:
    """回答正文原文（未清洗）。"""
    return str((task_result or {}).get(answer_field(platform)) or "")


def answer_validity(text: str) -> tuple[bool, str | None]:
    value = str(text or "").strip()
    if not value:
        return False, "EMPTY_ANSWER"
    body = REFERENCE_LINE.sub("", value).strip()
    for code, pattern in INVALID_SIGNATURES:
        if pattern.search(body):
            return False, code
    return True, None
