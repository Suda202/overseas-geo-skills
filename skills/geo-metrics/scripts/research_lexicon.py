#!/usr/bin/env python3
"""品牌词表调研：每个品牌查一次标准名、别名、官网，写回词表后复用（2026-12-14）。

查什么、怎么判是语义活，由模型或人按 references/lexicon-research.md 联网查；本脚本只做确定性的事：
列出还没调研的品牌、校验调研结果、写回词表、标记已调研。词表里带 `researched` 的品牌不再列出，
同一份词表换一批采集、跑基线、续跑报告都直接复用，只有新收进词表的品牌要补查。

目标品牌不查：名称、别名、官网只用品牌方给的（geo-metrics SKILL「品牌词表」）。
`same_category: false` 的别的品类品牌不查：它们不进竞品网站，也不进竞品对比。

prepare
    词表 → <out>/lexicon-research-todo.jsonl，每行一个待查品牌：name、type、aliases、domains、same_category。
    配置竞品排在前面。
merge
    读 <out>/lexicon-research/*.jsonl（每行一个品牌，格式见 references/lexicon-research.md），逐项校验：
    品牌在待查清单里、至少一条依据网址、域名能规范化且不归别的品牌、别名不归别的品牌、
    常用英文词别名要写进 case_sensitive_aliases。现有写法已能识别的别名自动跳过。
    合格的部分写回词表；没有退回项才打 `researched` 标记。不合格的写 lexicon-research-rejected.jsonl，退出码 1。
check
    词表里还有待查品牌时退出码 1（流水线据此暂停）。

用法：
    python3 research_lexicon.py prepare --lexicon <词表.json> --out <目录>
    python3 research_lexicon.py merge   --lexicon <词表.json> --out <目录>
    python3 research_lexicon.py check   --lexicon <词表.json>
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from geo_presales_core.util import (  # noqa: E402
    case_sensitive_for, find_alias_spans, is_common_word, normalize_alias, normalize_host, resolve_alias_spans,
)

TODO = "lexicon-research-todo.jsonl"
REJECTED = "lexicon-research-rejected.jsonl"
CONFIGURED = {"competitor", "competitor_configured"}


def read_lexicon(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("brands"), list):
        raise SystemExit(f"{path} 不是 {{\"brands\": [...]}} 结构；先转成正式结构再调研")
    return raw


def needs_research(brand: dict) -> bool:
    return (isinstance(brand, dict) and brand.get("name") and brand.get("type") != "target"
            and brand.get("same_category") is not False and not brand.get("researched"))


def pending(lexicon: dict) -> list[dict]:
    todo = [b for b in lexicon["brands"] if needs_research(b)]
    return sorted(todo, key=lambda b: (b.get("type") not in CONFIGURED,))


def domains_of(brand: dict) -> list[str]:
    value = brand.get("official_domains") or brand.get("domains") or []
    return [normalize_host(str(d)) for d in (value if isinstance(value, list) else [value]) if d]


def prepare(args) -> int:
    lexicon = read_lexicon(args.lexicon)
    todo = pending(lexicon)
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / TODO).open("w", encoding="utf-8") as fh:
        for b in todo:
            fh.write(json.dumps({"name": b["name"], "type": b.get("type"), "aliases": b.get("aliases") or [],
                                 "domains": domains_of(b), "same_category": b.get("same_category")},
                                ensure_ascii=False) + "\n")
    done = sum(1 for b in lexicon["brands"] if isinstance(b, dict) and b.get("researched"))
    print(f"待调研 {len(todo)} 个品牌（已调研 {done} 个，复用不再查）→ {args.out / TODO}")
    print(f"按 geo-metrics/references/lexicon-research.md 联网查，结果写到 {args.out / 'lexicon-research'}/*.jsonl")
    return 0


def owners(lexicon: dict) -> tuple[dict, dict]:
    alias_owner, domain_owner = {}, {}
    for b in lexicon["brands"]:
        if not isinstance(b, dict) or not b.get("name"):
            continue
        for a in [b["name"], *(b.get("aliases") or [])]:
            alias_owner.setdefault(normalize_alias(a), b["name"])
        for d in domains_of(b):
            domain_owner.setdefault(d, b["name"])
    return alias_owner, domain_owner


def recognized_aliases(brand: dict, alias_owner: dict) -> list[str]:
    name = brand["name"]
    aliases = list(brand.get("aliases") or [])
    if not brand.get("exclude_canonical_alias"):
        aliases.insert(0, name)
    return [alias for alias in aliases if alias_owner.get(normalize_alias(alias)) == name]


def already_recognized(alias: str, name: str, known_aliases: dict,
                       case_sensitive: list, cs_new: list) -> bool:
    # 按写回后的大小写规则判断，不能用即将被收紧的匹配跳过别名。
    own_aliases = known_aliases[name]
    own_case_sensitive = case_sensitive + case_sensitive_for(own_aliases, cs_new)
    own_spans = find_alias_spans(alias, own_aliases, own_case_sensitive)
    if not own_spans:
        return False
    spans = [{**span, "object_id": name} for span in own_spans]
    spans.extend(
        {**span, "object_id": other}
        for other, aliases in known_aliases.items() if other != name
        for span in find_alias_spans(alias, aliases, case_sensitive)
    )
    return any(span["object_id"] == name for span in resolve_alias_spans(spans))


def merge(args) -> int:
    lexicon = read_lexicon(args.lexicon)
    todo = {b["name"]: b for b in pending(lexicon)}
    alias_owner, domain_owner = owners(lexicon)
    known_aliases = {b["name"]: recognized_aliases(b, alias_owner)
                     for b in lexicon["brands"] if isinstance(b, dict) and b.get("name")}
    case_sensitive = list(lexicon.get("case_sensitive_aliases") or [])
    rejected, merged = [], set()
    today = dt.date.today().isoformat()

    def reject(name, field, value, reason):
        rejected.append({"name": name, "field": field, "value": value, "reason": reason})

    for path in sorted((args.out / "lexicon-research").glob("*.jsonl")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                reject(f"{path.name}:{n}", "line", line[:80], f"不是 JSON：{exc}")
                continue
            name = str(rec.get("name") or "")
            brand = todo.get(name)
            if brand is None:
                reject(name, "name", name, "不在待查清单（拼写要和词表 name 一致；目标品牌、别的品类品牌、已调研的不查）")
                continue
            urls = [str(e.get("url") if isinstance(e, dict) else e or "").strip() for e in rec.get("evidence") or []]
            urls = [u for u in urls if re.match(r"^https?://", u)]
            if not urls:
                reject(name, "evidence", rec.get("evidence"), "至少给一条依据网址（官网、维基、权威目录）")
                continue
            cs_new = [str(a).strip() for a in rec.get("case_sensitive_aliases") or [] if str(a).strip()]
            aliases = brand.setdefault("aliases", [])
            for alias in [str(a).strip() for a in rec.get("aliases") or [] if str(a).strip()]:
                key = normalize_alias(alias)
                owner = alias_owner.get(key)
                if owner == name:
                    continue
                if owner:
                    reject(name, "aliases", alias, f"这个写法已归 {owner}")
                elif already_recognized(alias, name, known_aliases, case_sensitive, cs_new):
                    continue
                elif is_common_word(alias) and alias not in cs_new:
                    reject(name, "aliases", alias, "是常用英文词，要收就同时写进 case_sensitive_aliases")
                else:
                    aliases.append(alias)
                    alias_owner[key] = name
                    known_aliases[name].append(alias)
            for alias in cs_new:
                if normalize_alias(alias) in {normalize_alias(a) for a in [name, *aliases]} and alias not in case_sensitive:
                    case_sensitive.append(alias)
            field = "official_domains" if "official_domains" in brand else "domains"
            current = brand.setdefault(field, [])
            for raw in rec.get("official_domains") or []:
                domain = normalize_host(str(raw))
                owner = domain_owner.get(domain)
                if not domain or "." not in domain:
                    reject(name, "official_domains", raw, "不是域名")
                elif owner and owner != name:
                    reject(name, "official_domains", raw, f"这个域名已归 {owner}")
                elif domain not in domains_of(brand):
                    current.append(domain)
                    domain_owner[domain] = name
            if isinstance(rec.get("same_category"), bool):
                brand["same_category"] = rec["same_category"]
            if any(r["name"] == name for r in rejected):
                continue
            brand["researched"] = {"date": today, "evidence": urls[:5], **({"note": rec["note"]} if rec.get("note") else {})}
            merged.add(name)

    if case_sensitive:
        lexicon["case_sensitive_aliases"] = case_sensitive
    args.lexicon.write_text(json.dumps(lexicon, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    with (args.out / REJECTED).open("w", encoding="utf-8") as fh:
        for r in rejected:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    missing = [n for n in todo if n not in merged]
    print(f"写回 {len(merged)} 个品牌，退回 {len(rejected)} 项，还有 {len(missing)} 个没查 → {args.lexicon}")
    for r in rejected[:20]:
        print(f"  退回 {r['name']} {r['field']}={r['value']!r}：{r['reason']}")
    if missing:
        print("  没查：" + "、".join(missing[:20]) + (" …" if len(missing) > 20 else ""))
    return 1 if rejected or missing else 0


def check(args) -> int:
    todo = pending(read_lexicon(args.lexicon))
    if todo:
        print(f"词表还有 {len(todo)} 个品牌没调研：" + "、".join(b["name"] for b in todo[:15])
              + (" …" if len(todo) > 15 else ""))
        return 1
    print("词表品牌都已调研")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("prepare", "merge", "check"):
        p = sub.add_parser(name)
        p.add_argument("--lexicon", type=Path, required=True)
        if name != "check":
            p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    return {"prepare": prepare, "merge": merge, "check": check}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
