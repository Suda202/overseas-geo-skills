"""对比题胜率的唯一实现（2026-12-14，Suda：「对比还是要统计下胜率的」）。

判读（每条对比题回答里 AI 最终推荐了谁）是语义活，由模型按 geo-metrics references/win-rate.md 判，
写成 comparison-verdicts.json；这里只做确定性的事：认哪些题是对比题、按对手分组计数、算两个胜率。

  * 一条有效回答一个结果：本品胜（winner = 本品）、本品负（winner = 题面里的另一个品牌）、平局（tie）；
  * 胜率 = 胜 ÷（胜 + 负），平局不进分母（type-branches.md：「看去掉平局的」）；
  * 含平局胜率 = 胜 ÷ 全部对比回答，一起报；
  * 按对手分组：对手 = 题面里认出的、除本品外的品牌（多个时用「 / 」连成一组）；
  * 跨平台、跨市场直接按回答合计，不做等权。

报告页面多选筛选在浏览器里现算（report-engine.js 的 winRate），同一套规则，由 check_engine_parity.js 对账。
"""
from __future__ import annotations

from .sentiment import _intent_code

# 统计胜率的意图类型（后端 diagnostic_intent 值）。来源：shared/canonical-intent-mapping.md 只有对比算胜率。
COMPARISON_INTENTS = frozenset({"competitor"})
TIE = "tie"
OUTCOMES = ("win", "loss", "tie")


def is_comparison_intent(intent) -> bool:
    return _intent_code(intent) in COMPARISON_INTENTS


def outcome_of(winner: str, target: str) -> str:
    """单条判读 → win / loss / tie。winner 不是本品也不是 tie 时算负（推荐了题面里的竞品）。"""
    if winner == target:
        return "win"
    if not winner or winner == TIE:
        return "tie"
    return "loss"


def _pct(num: int, den: int) -> str:
    return f"{num / den * 100:.1f}%" if den else "—"


def _row(wins: int, losses: int, ties: int) -> dict:
    n = wins + losses + ties
    return {"wins": wins, "losses": losses, "ties": ties, "n": n,
            "rate": _pct(wins, wins + losses), "rate_with_ties": _pct(wins, n)}


def tally(verdicts: list[dict], target: str) -> dict:
    """verdicts：[{opponent, winner}, ...]，一条有效对比回答一条。

    返回 {"overall": row, "by_opponent": [dict(row, name=对手), ...]}；by_opponent 按回答数降序、同数按名字。
    """
    total = {k: 0 for k in OUTCOMES}
    groups: dict[str, dict] = {}
    for v in verdicts:
        result = outcome_of(str(v.get("winner") or ""), target)
        total[result] += 1
        name = str(v.get("opponent") or "")
        groups.setdefault(name, {k: 0 for k in OUTCOMES})[result] += 1
    by_opponent = [dict(_row(c["win"], c["loss"], c["tie"]), name=name) for name, c in groups.items()]
    by_opponent.sort(key=lambda r: (-r["n"], r["name"]))
    return {"overall": _row(total["win"], total["loss"], total["tie"]), "by_opponent": by_opponent}
