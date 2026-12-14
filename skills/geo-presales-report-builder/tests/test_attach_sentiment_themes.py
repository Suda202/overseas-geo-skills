"""attach_sentiment 的 Claim 层接入测试（计数在 geo-metrics core sentiment.py）。"""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "attach_sentiment.py"
spec = importlib.util.spec_from_file_location("attach_sentiment", SCRIPT)
MODULE = importlib.util.module_from_spec(spec)
sys.modules["attach_sentiment"] = MODULE
spec.loader.exec_module(MODULE)


class TestEmptySliceTarget(unittest.TestCase):
    def test_target_flag_follows_argument_not_hardcoded_brand(self):
        block = MODULE.empty_sentiment(["YOUKU", "iQIYI", "WeTV"], "YOUKU")
        flags = {row["brand"]: row["target"] for row in block["matrix"]["rows"]}
        self.assertEqual({"YOUKU": True, "iQIYI": False, "WeTV": False}, flags)


class ClaimLayerAggregationTests(unittest.TestCase):
    """Claim 层接入：Claim 信号口径、回答内按 semantic claim 去重（计算在 geo-metrics core sentiment.py）。"""

    def claims(self):
        # 同回答同品牌同 semantic claim（文本重复）→ 只计 1 次；
        # 同回答同 attribute 下的不同 claim → 各计一次；跨回答另计
        base = {"region": "MY", "platform": "chatgpt", "idx": 1, "brand": "A",
                "question_id": "0001", "intent": "Discovery"}
        return [
            dict(base, claim="免安装", attribute="安装便捷", theme="安装与部署", sentiment="positive"),
            dict(base, claim="免安装 ", attribute="安装便捷", theme="安装与部署", sentiment="positive"),
            dict(base, claim="零管线", attribute="安装便捷", theme="安装与部署", sentiment="positive"),
            dict(base, claim="价格不透明", attribute="价格透明度低", theme="成本与价格", sentiment="negative"),
            dict(base, idx=2, claim="免安装", attribute="安装便捷", theme="安装与部署", sentiment="positive"),
        ]

    def test_dedupe_and_claim_basis(self):
        block = MODULE.build_claims_sentiment(self.claims(), ["A"], "A")
        self.assertEqual("claim_signals", block["metric_basis"])
        # 4 个信号：免安装(正, 回答1，文本重复只计 1) + 零管线(正, 回答1)
        #          + 价格不透明(负) + 免安装(正, 回答2)
        self.assertEqual(4, block["summary"]["total"])
        self.assertEqual(3, block["summary"]["pos"])
        self.assertEqual(1, block["summary"]["neg"])

    def test_dedupe_keeps_same_claim_across_repeats(self):
        claims = [
            dict(self.claims()[0], repeat=1),
            dict(self.claims()[0], repeat=1, claim="免安装 "),
            dict(self.claims()[0], repeat=2),
        ]
        block = MODULE.build_claims_sentiment(claims, ["A"], "A")
        self.assertEqual(2, block["summary"]["total"])
        self.assertEqual(2, block["summary"]["pos"])

    def test_theme_matrix_cell_is_attribute_description(self):
        block = MODULE.build_claims_sentiment(self.claims(), ["A"], "A")
        cell = block["theme_matrix"]["matrix"]["安装与部署"]["A"]
        self.assertEqual("安装便捷", cell["top_attribute"])
        self.assertEqual("pos", cell["top_dir"])


if __name__ == "__main__":
    unittest.main()
