from __future__ import annotations


def all_objects(config: dict) -> list[dict]:
    """参与品牌识别与声量计算的全部对象：配置竞品 + 开放发现品牌。"""
    return [*config["objects"], *config.get("discovered_objects", [])]
