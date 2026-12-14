"""售前报告流水线驾驶脚本:一条命令跑到下一个暂停点。

把「题库 → 采集目录 → HTML」的确定性步骤按序串起来;遇到需要语义工作或人工
决定的环节(付费采集、词表冻结、情感判读、翻译)时停下,打印该暂停点
缺什么文件、按什么格式补,补齐后重跑本命令自动续跑。译文是必做环节,
不跑等于把英文原文交给中文客户。

本脚本只调度、不实现:每一步都 subprocess 调用各 skill 既有脚本,口径
和校验完全以被调脚本为准。步骤定义的权威说明仍是 SKILL.md 执行流程。

用法(最少参数):
    python3 scripts/run_pipeline.py --collect <采集目录> --questions <题库.csv> \
        --case <Case.json 或 v8 题库.json> --lexicon <词表.json> --out-dir <输出目录> \
        [--brands "目标,配置1,配置2,配置3,开放1" --target <目标品牌>] \
        [--regions US] [--platforms chatgpt,gemini,aimode,overview] [--dry-run]

采集目录不存在时停在阶段 -1,打印 collect_answers.py 的采集命令(付费,不代跑)。
情感模块必出(Suda 2026-12-11,售前诊断与售后基线都是):缺 --brands/--target 时开跑前暂停
(确实不出加 --allow-missing-sentiment "<理由>")。
商品卡开关:--shopping-cards 优先;没传时读题库 config.shopping_cards(--case 给 v8 题库时带入,任一产品线为开就开),
都没有默认关。关时不出购物商品卡模块、核心洞察的商品卡提及率和回答详情里的商品卡;本次采集一张带目录的商品卡都没有时,写了开也不出(见 render-spec「模块显隐」)。
翻译环节按 translation-batches 目录是否就绪自动接入,缺席不阻塞主链。
题库有对比题时,情感之后判对比题谁胜(阶段 3j–3l,暂停点让模型按 geo-metrics references/win-rate.md 判),
可见度模块出「对比题胜率」面板;没有对比题时跳过。
数据统计(阶段 2)完就备诊断素材(阶段 2d):读数 → 只改官网的障碍 → 竞争与优化难度 → 素材包,
都在 <out-dir>/diagnosis-prep/;售前诊断报告缺 --diagnosis 时停在阶段 5d,按素材包写 diagnosis.json。
「试跑」和「售前诊断」是同一种报告(2026-12-10 Suda),Case 写试跑按售前诊断处理。
售后基线要出「诊断与行动」时在 config 的 extra_modules 写 diagnosis(prepare_baseline 会传 --diagnosis-prep)。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent.parent
MONITORING = SKILLS / "geo-monitoring" / "scripts"
CRAWL_INTEGRITY = MONITORING / "audit_crawl_integrity.py"
COLLECTOR = MONITORING / "collect_answers.py"
JUDGE = SKILLS / "geo-metrics" / "scripts" / "sentiment_sentences.py"
RESEARCH = SKILLS / "geo-metrics" / "scripts" / "research_lexicon.py"
COMPARE = SKILLS / "geo-metrics" / "scripts" / "comparison_verdicts.py"
GAP = HERE  # 缺口诊断脚本 2026-12-14 并入本 skill（原 geo-gap-diagnosis）

# 「试跑」「售前」是售前诊断的旧叫法（2026-12-10 Suda：售前诊断和试跑是一个东西）
KIND_ALIASES = {"试跑": "售前诊断", "售前": "售前诊断"}
# 题库意图 → 难度与障碍脚本认的提示词类型（changeability_domains 按首字母大写的英文名判点名题）
PROMPT_TYPE = {"discovery": "Discovery", "alternatives": "Alternatives", "information": "Information",
               "sentiment": "Evaluation", "competitor": "Competitor", "validation": "Trust", "trust": "Trust",
               "accuracy": "Trust", "transactional": "Transactional", "support": "Support",
               "market_perception": "Information"}


class Pause(Exception):
    """流水线在暂停点停下:message 告诉使用者补什么。"""


def run(cmd: list, dry: bool, label: str) -> None:
    printable = " ".join(str(c) for c in cmd)
    print(f"→ [{label}] {printable}")
    if dry:
        return
    result = subprocess.run([str(c) for c in cmd])
    if result.returncode != 0:
        raise SystemExit(f"[{label}] 失败(退出码 {result.returncode}),流水线停止:{printable}")


def missing_cells_without_manifest(collect: Path, questions: Path, repeats: int = 1) -> list[str]:
    """没有 collect-manifest.json 的采集目录：按题库逐格清点（2026-12-10）。

    只看采集目录里实际存在的「平台 × 地区」目录（香港 ChatGPT 这类本来就不采的组合不算缺）；
    题库有 region 列时只核对属于该地区的题，空 region 表示所有地区都要有。
    题号取 id 列，空时按行序（与 build_report_data 一致）；一道题的文件数（NNNN.json、NNNN-rK.json 合计）
    少于 repeats 次就算缺，缺几次写在格子后面；文件是否有效归阶段 0 查。"""
    from collections import Counter
    import csv
    with questions.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    missing: list[str] = []
    for platform_dir in sorted(collect.glob("scraper.*")):
        for region_dir in sorted(p for p in platform_dir.iterdir() if p.is_dir()):
            region = region_dir.name.upper()
            have = Counter(f.name.split(".")[0].split("-r")[0] for f in region_dir.glob("*.json"))
            for index, row in enumerate(rows, 1):
                row_region = str(row.get("region") or "").strip().upper()
                if row_region and row_region != region:
                    continue
                qid = str(row.get("id") or "").strip() or f"{index:04d}"  # 与 build_report_data 同一取法
                if have[qid] < max(1, repeats):
                    gap = f"（{have[qid]}/{repeats} 次）" if have[qid] else ""
                    missing.append(f"{platform_dir.name}/{region_dir.name}/{qid}{gap}")
    return missing


def stage_collect(args) -> None:
    """阶段 -1：采集目录是否齐全。采集要付费，驾驶脚本只检查、不代跑。"""
    manifest = args.collect / "collect-manifest.json"
    if args.collect.exists() and not manifest.exists():
        missing = missing_cells_without_manifest(args.collect, args.questions, args.repeats)
        if not missing:
            print(f"✓ [-1 采集] {args.collect} 没有 manifest,按题库逐格清点:齐全")
            return
        message = (f"[-1 采集] {args.collect} 没有 manifest,按题库逐格清点缺 {len(missing)} 格:"
                   f"{', '.join(missing[:12])}{' …' if len(missing) > 12 else ''}。"
                   "缺的格不会进分母,报告会少题。用 collect_answers.py 补采,或确认题库与采集目录是同一批")
        if args.allow_incomplete_collect:
            print(f"⚠ {message}。已按 --allow-incomplete-collect 放行:{args.allow_incomplete_collect}")
            return
        raise Pause(message + ";确实按现有数据出报告时加 --allow-incomplete-collect \"<理由>\"。")
    if not args.regions:
        raise SystemExit("[-1 采集] 采集目录还没建好，必须传 --regions(如 US 或 SG,MY)")
    base = [sys.executable, COLLECTOR, "--questions", args.questions,
            "--out", args.collect, "--regions", args.regions, "--platforms", args.platforms,
            "--repeats", str(args.repeats)]
    printable = " ".join(str(c) for c in base)
    print(f"→ [-1 采集检查] {printable} --check-only")
    if args.dry_run and not args.collect.exists():
        return
    result = subprocess.run([str(c) for c in base + ["--check-only"]])
    if result.returncode == 3:
        raise Pause(
            f"采集目录未齐(Scrapeless 付费调用,驾驶脚本不代跑)。先看调用量:\n    {printable} --dry-run\n"
            f"确认后 export SCRAPELESS_API_KEY 再执行:\n    {printable}\n"
            f"补采后仍无效的格会移出分母并登记在 {manifest}。")
    if result.returncode != 0:
        raise SystemExit(f"[-1 采集检查] 失败(退出码 {result.returncode})")


def case_from_bank_config(config: dict) -> dict:
    """本地手写的 v8 题库常常没有 config.case_fields（只有线上 normalize_case 会写）：
    这时按 config 顶层的品牌、官网、别名、竞品、主题拼一份报告用 Case，
    免得 load_case 报「缺少品牌或官方域名」（Zhiqinghe 2026-11-26）。"""
    fields = {"品牌": config["brand_name"], "官方域名": config["official_domain"]}
    if config.get("brand_aliases"):
        fields["品牌别名"] = config["brand_aliases"]
    category = config.get("category_label") or config.get("product_line")
    if category:
        fields["品类"] = category
    topics = [t.get("topic") for t in config.get("topics") or [] if isinstance(t, dict) and t.get("topic")]
    if topics:
        fields["主题"] = ",".join(topics)
    for index, (name, domain) in enumerate(bank_competitors(config), 1):
        fields[f"竞品 {index}"] = name
        fields[f"竞品 {index} 官网域名"] = domain
    return fields


def bank_competitors(config: dict) -> list[tuple[str, str]]:
    """题库里竞品有三种写法：config.competitors 的 {name, domain}、纯字符串，
    以及 normalize_case 写的 competitor_selection.formal_competitors 的 {name, official_domain}。
    报告的配置竞品必须带官网域名（load_case 跳过没域名的），没域名的打警告，不静默丢。"""
    raw = list(config.get("competitors") or [])
    raw += list(((config.get("competitor_selection") or {}).get("formal_competitors")) or [])
    seen, out, missing = set(), [], []
    for comp in raw:
        if isinstance(comp, str):
            name, domain = comp.strip(), ""
        elif isinstance(comp, dict):
            name = str(comp.get("name") or "").strip()
            domain = str(comp.get("domain") or comp.get("official_domain") or "").strip()
        else:
            continue
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        if domain:
            out.append((name, domain))
        else:
            missing.append(name)
    if missing:
        print(f"⚠ [Case] 题库竞品没有官网域名，进不了配置竞品：{', '.join(missing)}。"
              "在 Case 里补「竞品 N」「竞品 N 官网域名」后用 --case <Case.json> 重跑")
    return out


def resolve_case(args) -> None:
    """--case 可以直接给 v8 题库 JSON：取其中 config.case_fields 作为报告用 Case。"""
    raw = json.loads(args.case.read_text(encoding="utf-8"))
    config = (raw.get("config") or {}) if isinstance(raw, dict) else {}
    fields = config.get("case_fields")
    if not fields and config.get("brand_name") and config.get("official_domain"):
        fields = case_from_bank_config(config)
    if not fields:
        return
    # Case 输入合同 v2 不收品类，选词把推出来的品类名写在 config.category_label
    if config.get("category_label") and not fields.get("品类"):
        fields = {**fields, "category_label": config["category_label"]}
    # 选词对每条产品线判的商品卡开关一并带给报告（2026-12-11 Suda）：命令行没传 --shopping-cards 时按它出不出
    if config.get("shopping_cards") and not fields.get("商品卡"):
        fields = {**fields, "商品卡": config["shopping_cards"]}
    derived = args.out_dir / "case.json"
    derived.write_text(json.dumps(fields, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"✓ [Case] 从 v8 题库取 Case 字段（config.case_fields，缺时用 config 顶层字段）→ {derived}")
    args.case = derived


def collect_fingerprint(collect: Path) -> str:
    """采集目录指纹：文件相对路径、大小、修改时间。重建或补采后指纹变，旧的通过标记失效。"""
    import hashlib
    h = hashlib.sha256()
    for f in sorted(collect.glob("scraper.*/**/*.json")):
        st = f.stat()
        h.update(f"{f.relative_to(collect)}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def stage_crawl_integrity(args, out: Path) -> None:
    audit = out / "crawl-integrity.json"
    passed = out / "crawl-integrity.passed"
    fingerprint = collect_fingerprint(args.collect) if args.collect.exists() else ""
    previous = set(passed.read_text(encoding="utf-8").splitlines()) if passed.exists() else set()
    if (audit.exists() and f"collect={fingerprint}" in previous
            and previous.intersection({"exit=0", "exit=1"})):
        print(f"✓ [0 采集校验] 已通过 {audit}(采集目录没变；重跑请先删除)")
        return
    if passed.exists() and not args.dry_run:
        # 通过标记记的是上一版采集目录：基线重建或补采后必须重新审计（2026-12-14 外部审查）
        print("○ [0 采集校验] 采集目录和上次审计时不一样，重新审计")
        passed.unlink()
    # 审计在阻断时也会写出 crawl-integrity.json：只认通过标记，修完采集重跑一定会重新检查（2026-12-10）
    target = args.target or case_brand(args.case) or "-"
    cmd = [sys.executable, CRAWL_INTEGRITY, "--collect-dir", args.collect,
           "--target", target, "--out", audit]
    printable = " ".join(str(c) for c in cmd)
    print(f"→ [0 采集校验] {printable}")
    if args.dry_run:
        return
    result = subprocess.run([str(c) for c in cmd])
    if result.returncode == 2:
        message = (f"[0 采集校验] 有阻断缺陷(审计退出码 2),按 geo-monitoring/references/crawl-integrity.md 的缺陷分派"
                   f"修采集。报告:{audit}")
        if not args.allow_crawl_defects:
            raise Pause(message + "。修完重跑同一命令会重新检查;确实带着缺陷出报告(降级口径)时加 "
                        "--allow-crawl-defects \"<理由>\",理由要写进报告可用性说明")
        print(f"⚠ {message}。已按 --allow-crawl-defects 放行:{args.allow_crawl_defects}")
    if result.returncode not in (0, 1, 2):
        raise SystemExit(f"[0 采集校验] 审计脚本失败(退出码 {result.returncode})")
    if result.returncode == 1:
        print(f"⚠ [0 采集校验] 有警告(退出码 1),不暂停;逐条看过 {audit},需要降级口径的写进报告可用性说明")
    passed.write_text(f"exit={result.returncode}\ncollect={fingerprint}\n", encoding="utf-8")


def case_brand(case: Path) -> str:
    """Case 里的目标品牌：基线不传 --target 时给采集审计用，免得提及分层检查拿占位符当品牌。"""
    try:
        raw = json.loads(case.read_text(encoding="utf-8"))
        config = raw.get("config") if isinstance(raw.get("config"), dict) else None
        if config:
            return str((config.get("case_fields") or {}).get("品牌") or config.get("brand_name") or "").strip()
        return str(raw.get("品牌") or raw.get("品牌名称") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""


def stage_lexicon(args) -> None:
    candidates = args.out_dir / "brand-candidates.csv"
    if args.lexicon.exists():
        print(f"✓ [1 品牌词表] {args.lexicon}")
        # 词表已有也要查漏：品类词表跨客户复用时，新采集里的长尾同类厂商常不在表里（2026-11-20）。
        cmd = [sys.executable, SKILLS / "geo-metrics" / "scripts" / "mine_brand_lexicon.py",
               "--collect-dir", args.collect, "--lexicon", args.lexicon, "--case", args.case,
               "--out", candidates, "--check", "--show-unknown", "0"]
        print(f"→ [1 词表查漏] {' '.join(str(c) for c in cmd)}")
        rc = 0 if args.dry_run else subprocess.run([str(c) for c in cmd]).returncode
        if rc not in (0, 1):
            raise SystemExit(f"[1 词表查漏] mine_brand_lexicon 失败(退出码 {rc}),查漏没有跑成")
        if rc == 1:
            message = (f"[1 词表查漏] 有 A 档候选没进词表，或有疑似同一品牌拆成两条(见上方清单与 {candidates} 的 tier 列):"
                       f"同类厂商收进 brands 并写 same_category,不是品牌的写进 stopwords;同一家合并成一条,"
                       f"确是两家写进 distinct_brands,再重跑。不处理会让声量份额分母偏小、竞品漏判或被拆低。")
            if args.allow_lexicon_gaps:
                print(f"⚠ {message} 已按 --allow-lexicon-gaps 放行:{args.allow_lexicon_gaps}")
            else:
                raise Pause(message + "确实不处理时加 --allow-lexicon-gaps \"<理由>\"。")
        stage_lexicon_research(args)
        return
    run([sys.executable, SKILLS / "geo-metrics" / "scripts" / "mine_brand_lexicon.py",
         "--collect-dir", args.collect, "--out", candidates], args.dry_run, "1 词表挖掘")
    raise Pause(
        f"词表 {args.lexicon} 不存在。已挖掘候选到 {candidates},"
        f"请人工过一遍冻结成 brands[].name/aliases/type 结构后重跑。"
        f"机器无法可靠区分品牌名与品类词,这一步不能自动化。")


def stage_lexicon_research(args) -> None:
    """阶段 1b：词表调研（2026-12-14）。每个竞品、开放品牌查一次标准名、别名、官网，写回词表打 researched 标记；
    已调研的复用，只有新收进词表的品牌要查。查法见 geo-metrics references/lexicon-research.md。"""
    cmd = [sys.executable, RESEARCH, "check", "--lexicon", args.lexicon]
    print(f"→ [1b 词表调研] {' '.join(str(c) for c in cmd)}")
    if args.dry_run:
        return
    rc = subprocess.run([str(c) for c in cmd]).returncode
    if rc not in (0, 1):
        raise SystemExit(f"[1b 词表调研] research_lexicon 失败(退出码 {rc})")
    if rc == 0:
        return
    if args.allow_lexicon_unresearched:
        print(f"⚠ [1b 词表调研] 有品牌没调研，已按 --allow-lexicon-unresearched 放行:{args.allow_lexicon_unresearched}")
        return
    work = args.out_dir / "lexicon-research"
    run([sys.executable, RESEARCH, "prepare", "--lexicon", args.lexicon, "--out", work], False, "1b 待查清单")
    raise Pause(
        f"词表有品牌没调研别名和官网。按 geo-metrics/references/lexicon-research.md 联网查 {work / 'lexicon-research-todo.jsonl'}，"
        f"结果写 {work / 'lexicon-research'}/batch-NNN.jsonl，再跑\n    {sys.executable} {RESEARCH} merge --lexicon {args.lexicon} --out {work}\n"
        "merge 通过后重跑本命令；确实不查时加 --allow-lexicon-unresearched \"<理由>\"。")


def stage_build(args, out: Path) -> None:
    report = out / "report-data.json"
    cmd = [sys.executable, HERE / "build_report_data.py",
           "--collect", args.collect, "--questions", args.questions,
           "--case", args.case, "--lexicon", args.lexicon,
           "--domain-cache", SKILLS / "geo-metrics" / "assets" / "domain-categories.json",
           "--out", report]
    if args.regions:
        cmd += ["--regions", args.regions]
    if args.brand_suffixes:
        cmd += ["--brand-suffixes", args.brand_suffixes]
    if args.shopping_cards:
        cmd += ["--shopping-cards", args.shopping_cards]
    if args.sku_map:
        cmd += ["--sku-map", args.sku_map]
    if args.source_limit is not None:
        cmd += ["--source-limit", str(args.source_limit)]
    if args.allow_unjudged_domains:
        cmd += ["--allow-unjudged-domains", args.allow_unjudged_domains]
    if args.topic_labels:
        cmd += ["--topic-labels", args.topic_labels]
    printable = " ".join(str(c) for c in cmd)
    print(f"→ [2 数据生成] {printable}")
    if args.dry_run:
        return
    result = subprocess.run([str(c) for c in cmd])
    if result.returncode == 3:
        # 引用来源门禁（geo-metrics core sources.enforce_judged）：域名判读是语义活，不能自动化。
        raise Pause(
            f"引用来源有超过 5% 的引用来自没判读过的域名，待判清单已写到 "
            f"{report.with_name(report.stem + '.domain-candidates.json')}。逐条读域名和页面标题，"
            f"判成 media_review/ugc/institutional/press_release/other，写回 "
            f"{SKILLS / 'geo-metrics' / 'assets' / 'domain-categories.json'} 后重跑；品牌官网改 Case 或词表，不写缓存。"
            f"确实不判时加 --allow-unjudged-domains \"<理由>\"。")
    if result.returncode != 0:
        raise SystemExit(f"[2 数据生成] 失败(退出码 {result.returncode}),流水线停止:{printable}")


def stage_sentiment(args, out: Path) -> None:
    if not (args.brands and args.target):
        print("○ [3 情感] 未提供 --brands/--target,跳过(报告不出情感模块)")
        return
    units = out / "sentiment-units.json"

    if not units.exists():
        run([sys.executable, JUDGE, "extract", "--bank", args.questions,
             "--crawl-dir", args.collect, "--lexicon", args.lexicon,
             "--output", units], args.dry_run, "3a 情感抽取")
    else:
        print(f"✓ [3a 情感抽取] {units}")

    # 3b 抽取只出 claim；3d/3f 是两趟聚类（语义暂停点）；3c/3e 生成待聚类的去重清单（确定性）；
    # 3g 回装（确定性）。三层各由一趟工序产出——聚类的输入是去重后的清单，因此同一
    # claim 只判一次、同一 attribute 只有一个 theme，不会各片各拍。
    claims_raw = out / "claims-raw.json"
    unique_claims = out / "cluster-claims.json"
    claim_attr = out / "claim-attributes.json"
    unique_attrs = out / "cluster-attributes.json"
    attr_theme = out / "attribute-themes.json"
    claims_file = out / "claims.json"

    if not claims_raw.exists():
        raise Pause(
            f"请抽取 Claim：读 {units}，按 geo-metrics/references/claim-layer-contract.md 逐单元拆出**原子 Claim**，"
            f"每条只给 unit_index / brand / claim / sentiment。"
            f"claim 是**标准化后的语义判断**（例：价格高、未公开定价页），不是原文摘抄；"
            f"一句话含多个观点就拆多条；品牌未提及或无明确倾向的不生成 Claim。"
            f"本环节**不产出 attribute / theme**——它们由随后两趟聚类产出。"
            f"写 {claims_raw}。拿不准的记入 {out}/review-queue.md 交 Suda 裁决，禁止关键词自动打标。")
    else:
        print(f"✓ [3b Claim 抽取] {claims_raw}")

    run([sys.executable, JUDGE, "claims-cluster-list", "--input", claims_raw,
         "--key", "claim", "--output", unique_claims], args.dry_run, "3c 聚类1 输入清单")
    if not claim_attr.exists():
        raise Pause(
            f"请做聚类 1（claim → attribute）：读 {unique_claims} 的去重 claim 清单，"
            f"把**相近的 claim 归到同一 attribute**（例：价格高 / 收费贵 / 定价偏贵 → Pricing > Expensive；"
            f"未公开定价页 / 要联系销售报价 → Pricing > Opaque）。"
            f"attribute 用「维度 > 极性」形式且**跨品牌通用**；每个 claim 只能归一个 attribute。"
            f'写 {claim_attr}（{{"claim": "attribute"}} 或 [{{"claim": ..., "attribute": ...}}]）。')
    else:
        print(f"✓ [3d 聚类1 claim→attribute] {claim_attr}")

    run([sys.executable, JUDGE, "claims-cluster-list", "--input", claim_attr,
         "--key", "attribute", "--output", unique_attrs], args.dry_run, "3e 聚类2 输入清单")
    if not attr_theme.exists():
        raise Pause(
            f"请做聚类 2（attribute → theme）：读 {unique_attrs} 的去重 attribute 清单，"
            f"把 attribute 再聚成**高层中性主题**（例：Pricing > Expensive 与 Pricing > Opaque → Pricing）。"
            f"theme 必须中性（是「价格」不是「价格贵」）；每个 attribute 只能归一个 theme。"
            f'写 {attr_theme}（{{"attribute": "theme"}}）。')
    else:
        print(f"✓ [3f 聚类2 attribute→theme] {attr_theme}")

    run([sys.executable, JUDGE, "claims-assemble", "--units", units,
         "--claims", claims_raw, "--claim-attributes", claim_attr,
         "--attribute-themes", attr_theme, "--output", claims_file], args.dry_run, "3g Claim 回装")

    metrics_file = out / "claims-metrics.json"
    run([sys.executable, JUDGE, "claims-metrics", "--claims", claims_file,
         "--brands", args.brands, "--out-metrics", metrics_file], args.dry_run, "3h Claim 统计")

    run([sys.executable, HERE / "attach_sentiment.py",
         "--report", out / "report-data.json", "--brands", args.brands,
         "--target", args.target, "--claims", claims_file,
         "--out", out / "report-data.json"], args.dry_run, "3i 情感接入")


def stage_comparison(args, out: Path) -> None:
    """阶段 3j–3l：对比题胜率（2026-12-14）。谁胜由模型按 geo-metrics references/win-rate.md 判，
    出批次、校验、计数都在 geo-metrics comparison_verdicts.py；题库没有对比题时跳过。"""
    import csv
    rows = list(csv.DictReader(args.questions.open(encoding="utf-8-sig"))) if args.questions.suffix.lower() == ".csv" else []
    if rows and not any(str(r.get("diagnosis_intent") or "").strip().casefold().removeprefix("intent:").strip()
                        == "competitor" for r in rows):
        print("○ [3j 对比胜率] 题库没有对比题,跳过(报告不出胜率面板)")
        return
    target = args.target or ""
    if not target:
        print("○ [3j 对比胜率] 缺 --target,跳过")
        return
    cmp_dir = out / "comparison"
    verdicts = cmp_dir / "comparison-verdicts.json"
    if not (cmp_dir / "comparison-items.json").exists():
        run([sys.executable, COMPARE, "prepare", "--bank", args.questions, "--crawl-dir", args.collect,
             "--lexicon", args.lexicon, "--target", target, "--out", cmp_dir], args.dry_run, "3j 对比判读批次")
    else:
        print(f"✓ [3j 对比判读批次] {cmp_dir}")
    if args.dry_run:
        return
    items = json.loads((cmp_dir / "comparison-items.json").read_text(encoding="utf-8"))
    if not items.get("items"):
        print("○ [3k 对比判读] 没有可判的对比回答,跳过")
        return
    judged = cmp_dir / "comparison-verdicts"
    if not judged.is_dir() or not any(judged.glob("*.jsonl")):
        raise Pause(
            f"请判对比题谁胜：读 {cmp_dir / 'comparison-batches'} 的每批 JSONL，按 geo-metrics/references/win-rate.md "
            f"逐条判 AI 最终推荐了谁，每批写一个 {judged}/batch-NNN.jsonl，"
            "每行 {\"key\", \"winner\": 候选品牌名|\"tie\", \"quote\": 逐字原句, \"reason\"}。拿不准记 tie 并写理由。")
    rc = subprocess.run([sys.executable, str(COMPARE), "merge", "--out", str(cmp_dir)]).returncode
    if rc:
        raise Pause(f"对比判读有退回或漏判，按 {cmp_dir / 'comparison-rejected.jsonl'} 和上面列出的未判 key 补判后重跑。")
    run([sys.executable, COMPARE, "metrics", "--out", cmp_dir, "--out-metrics", cmp_dir / "comparison-metrics.json"],
        False, "3k 对比胜率统计")
    run([sys.executable, HERE / "attach_comparison.py", "--report", out / "report-data.json",
         "--verdicts", verdicts, "--out", out / "report-data.json"], False, "3l 胜率接入")


def stage_translations(args, out: Path) -> None:
    """译文是必选环节：报告是给中文读者看的，抽屉里必须是中文。"""
    batches = out / "translation-batches"
    if not batches.exists():
        run([sys.executable, HERE / "export_translations.py", "--collect", args.collect,
             "--out-dir", batches, *(["--regions", args.regions] if args.regions else [])],
            args.dry_run, "4a 导出待翻译回答")
        if args.dry_run:
            return
    pending = [p.name for p in sorted(batches.glob("*.json"))
               if not p.name.endswith("-zh.json") and not (batches / f"{p.stem}-zh.json").exists()]
    if pending:
        raise Pause(
            f"译文未齐:{len(pending)} 个批次缺 <批次>-zh.json(如 {pending[:3]})。"
            f"按 SKILL.md 第 6 步的翻译要求逐批翻译,每翻完一条立即落盘,"
            f"补齐后重跑本命令。翻译要求:保留 markdown 结构、品牌名与型号保留英文、"
            f"URL 与数值原样、商品表格照原样、不增删信息。")
    run([sys.executable, HERE / "attach_translations.py",
         "--report", out / "report-data.json", "--batches", batches,
         "--out", out / "report-data.json"], args.dry_run, "4b 译文回填")


def case_report_kind(case: Path) -> str:
    """Case 里的「报告类型」；缺省按售前诊断，写「试跑」也按售前诊断。"""
    try:
        kind = json.loads(case.read_text(encoding="utf-8")).get("报告类型") or "售前诊断"
    except (OSError, ValueError, AttributeError):
        kind = "售前诊断"
    return KIND_ALIASES.get(str(kind).strip(), str(kind).strip())


def prep_bank(args, out: Path) -> tuple[Path, dict]:
    """按 report-data.json 拼一份诊断用题库：题号与采集文件名同一取法（id 列，空时按行序），
    主题用报告里的主题名，品牌、官网、竞品取报告 meta（Case + 词表合并后的结果）。"""
    import csv
    import build_report_data as brd
    meta = json.loads((out / "report-data.json").read_text(encoding="utf-8"))["meta"]
    topic_of = {int(q["qid"]): q.get("topic") or "" for q in meta.get("questions") or [] if q.get("qid")}
    with args.questions.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    questions = []
    for i, r in enumerate(rows, 1):
        code = str(r.get("diagnosis_intent") or "").strip().casefold().removeprefix("intent:").strip()
        backend = brd.CSV_INTENT_MAP.get(code, code)
        # 题号与采集文件名同一取法：id 列，空时按行序；主题按题号查，不按行号（id 不连续时行号会错位，
        # 老虎证券 2026-12-14 复现 151 行里 38 行主题取错）
        qid = str(r.get("id") or "").strip() or f"{i:04d}"
        questions.append({"question_id": qid,
                          "user_question": str(r.get("query") or "").strip(),
                          "topic": (topic_of.get(int(qid)) if qid.isdigit() else None) or str(r.get("topic") or "").strip(),
                          "prompt_type": PROMPT_TYPE.get(backend, backend.title()),
                          "region": str(r.get("region") or "").strip()})
    objects = meta.get("objects") or []
    target = next((o for o in objects if o.get("role") == "target"), {})
    config = {"brand_name": meta.get("brand") or target.get("name") or "",
              "official_domain": meta.get("official_domain") or "",
              "official_domains": target.get("domains") or [],
              "aliases": [a for a in target.get("aliases") or [] if a != target.get("name")],
              "competitors": [{"name": o["name"], "domain": (o.get("domains") or [""])[0]}
                              for o in objects if o.get("role") == "competitor"],
              "topics": [{"topic": t} for t in meta.get("topics") or []]}
    bank = out / "diagnosis-prep" / "bank.json"
    bank.parent.mkdir(parents=True, exist_ok=True)
    bank.write_text(json.dumps({"config": config, "questions": questions}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return bank, target


def stage_diagnosis_prep(args, out: Path) -> None:
    """阶段 2d：统计完就备诊断素材（2026-12-10 Suda「数据统计完就出诊断」）。
    读数、障碍、难度、素材包都是确定性脚本，判法在本 skill 的 references/diagnosis-rules.md 与 geo-monitoring；
    diagnosis.json 本身要查一手来源，仍由分析师按素材包写（阶段 5d）。"""
    kind = case_report_kind(args.case)
    if kind != "售前诊断" and not args.diagnosis_prep:
        print(f"○ [2d 诊断素材] {kind}报告不出诊断,跳过(要出时加 --diagnosis-prep)")
        return
    prep = out / "diagnosis-prep"
    materials = prep / "materials" / "materials.md"
    if materials.exists() and not args.dry_run:
        print(f"✓ [2d 诊断素材] {materials}(重跑请先删除 {prep})")
        return
    if args.dry_run:
        print(f"→ [2d 诊断素材] 读数 → 障碍 → 难度 → 素材包,写到 {prep}/")
        return
    bank, target = prep_bank(args, out)
    domains = list(target.get("domains") or [])
    official = [f"--official={d}" for d in domains]  # layer_readings：action="append"
    official_all = ["--official", *domains] if domains else []  # changeability_domains：nargs="*"，重复写只留最后一个
    readings, change, diff = prep / "readings", prep / "changeability", prep / "difficulty"
    cmd = [sys.executable, GAP / "layer_readings.py", "--bank", bank, "--collect", args.collect,
           "--lexicon", args.lexicon, "--out", readings, *official]
    print(f"→ [2d 读数] {' '.join(str(c) for c in cmd)}")
    rc = subprocess.run([str(c) for c in cmd], stdout=subprocess.DEVNULL).returncode
    if rc not in (0, 1):  # 1 = 有归不上的文件，清单在 readings/issues.json，照常往下
        raise SystemExit(f"[2d 读数] layer_readings 失败(退出码 {rc})")
    cmd = [sys.executable, MONITORING / "changeability_domains.py", "--bank", bank, "--collect", args.collect,
           "--lexicon", args.lexicon, "--out", change, *official_all]
    meta = json.loads((out / "report-data.json").read_text(encoding="utf-8"))["meta"]
    extra = [d for o in meta.get("objects") or [] if o.get("role") == "competitor" for d in (o.get("domains") or [])[1:]]
    if extra:
        cmd += ["--competitor-domain", *extra]
    print(f"→ [2d 障碍] {' '.join(str(c) for c in cmd)}")
    if subprocess.run([str(c) for c in cmd], stdout=subprocess.DEVNULL).returncode:
        raise SystemExit("[2d 障碍] changeability_domains 失败")
    run([sys.executable, GAP / "difficulty.py", "--readings", readings, "--changeability",
         change / "changeability.csv", "--out", diff], False, "2d 难度")
    import re
    names = [target.get("name") or ""] + list(target.get("aliases") or [])
    pattern = "|".join(re.escape(n) for n in dict.fromkeys(n for n in names if n))
    run([sys.executable, GAP / "diagnosis_materials.py", "--readings", readings, "--target-pattern", pattern,
         "--changeability", change / "changeability.csv", "--difficulty", diff,
         "--report-data", out / "report-data.json",  # 商品卡一节(2026-12-11)
         "--out", prep / "materials"], False, "2d 素材包")
    print(f"✓ [2d 诊断素材] {materials}")


def stage_verify_render(args, out: Path) -> None:
    run([sys.executable, HERE / "verify_report_data.py",
         "--report", out / "report-data.json", "--collect", args.collect],
        args.dry_run, "5 独立校验")
    # 页面多选筛选由 report-engine.js 从 facts 现算；每个预算切片对应的单选组合必须与引擎逐项一致
    run(["node", HERE / "check_engine_parity.js", out / "report-data.json"], args.dry_run, "5b 引擎对账")
    if args.difficulty:
        # 竞争难度与优化难度：同目录 difficulty.py 判，这里只接入并写成对客说法
        run([sys.executable, HERE / "attach_difficulty.py", "--report", out / "report-data.json",
             "--difficulty", args.difficulty, "--out", out / "report-data.json"], args.dry_run, "5c 难度接入")
    # 售后基线也走这条流水线（prepare_baseline.py 在 Case 里写「报告类型」），文件名跟着类型走
    kind = case_report_kind(args.case)
    if args.diagnosis:
        # 诊断与行动：分析师读报告后写成 diagnosis.json，这里只接入，内容原样渲染
        prep_diff = out / "diagnosis-prep" / "difficulty"
        check = ["--difficulty", prep_diff] if (prep_diff / "difficulty.json").exists() and not args.difficulty else []
        run([sys.executable, HERE / "attach_diagnosis.py", "--report", out / "report-data.json",
             "--diagnosis", args.diagnosis, *check, "--out", out / "report-data.json"], args.dry_run, "5d 诊断接入")
    elif kind == "售前诊断" and not args.dry_run:
        if args.allow_missing_diagnosis:
            print(f"⚠ 售前诊断报告缺诊断，已按 --allow-missing-diagnosis 放行:{args.allow_missing_diagnosis}")
        else:
            prep = out / "diagnosis-prep"
            raise Pause(
                f"售前诊断报告的「诊断与行动」是必选模块，缺 diagnosis.json。素材包已备好：{prep / 'materials' / 'materials.md'}"
                f"（难度 {prep / 'difficulty'}）。按 references/diagnosis-writing.md 核对官网一手来源后"
                "写 diagnosis.json，重跑时加 --diagnosis <diagnosis.json>；"
                "确实不出时加 --allow-missing-diagnosis \"<理由>\"。")
    html = out / f"{args.brand_name or 'report'}-{kind}报告.html"
    run([sys.executable, HERE / "render_report.py",
         "--data", out / "report-data.json", "--out", html], args.dry_run, "6 渲染")
    print(f"完成:{html}\n最后一步是人工/代理浏览器验证:逐个切国家/平台/主题,确认各模块有数、无空白、无变形。")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--collect", type=Path, required=True)
    parser.add_argument("--questions", type=Path, required=True)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--lexicon", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--brands", help="展示品牌(含目标),与词表标准名一致;情感必出,必填(确实不出用 --allow-missing-sentiment)")
    parser.add_argument("--target", help="目标品牌标准名")
    parser.add_argument("--sku-map", help="本品 SKU 归并表 JSON（见 build_report_data --sku-map）")
    parser.add_argument("--shopping-cards", choices=["开", "关", ""], default="",
                        help="商品卡开关;留空默认关,传开才出(且本次采集至少有一张带目录的商品卡)")
    parser.add_argument("--brand-suffixes",
                        help="逗号分隔的品类/产品线后缀,展示时从品牌名剥掉(如 LED,Display);"
                             "留空用内置净水器词表兜底")
    parser.add_argument("--allow-lexicon-gaps", default="", metavar="理由",
                        help="词表查漏不通过时仍继续(写明理由);缺省暂停")
    parser.add_argument("--difficulty", type=Path,
                        help="difficulty.py 的输出目录或 difficulty.json;给了才出「竞争与优化难度」模块")
    parser.add_argument("--diagnosis", type=Path,
                        help="分析师写的 diagnosis.json;售前诊断报告必带,给了才出「诊断与行动」模块")
    parser.add_argument("--diagnosis-prep", action="store_true",
                        help="非售前诊断报告(正式基线)也在统计完备诊断素材;售前诊断报告总是备")
    parser.add_argument("--allow-lexicon-unresearched", default="", metavar="理由",
                        help="词表有品牌没调研别名和官网时放行(默认暂停,见 geo-metrics references/lexicon-research.md)")
    parser.add_argument("--allow-missing-sentiment", default="", metavar="理由",
                        help="确实不出情感模块时写理由放行(情感默认必出)")
    parser.add_argument("--allow-missing-diagnosis", default="", metavar="理由",
                        help="售前诊断报告确实不出「诊断与行动」时写理由放行")
    parser.add_argument("--allow-incomplete-collect", default="", metavar="理由",
                        help="没有 manifest 的旧采集目录按题库清点缺格时,确实按现有数据出报告才用")
    parser.add_argument("--allow-crawl-defects", default="", metavar="理由",
                        help="阶段 0 采集校验有阻断缺陷时,确实降级口径出报告才用;理由写进报告可用性说明")
    parser.add_argument("--topic-labels", default="",
                        help="透传 build_report_data:逗号分隔的 题库主题=展示名。"
                             "当地语言主题的题库必须给,或在 Case 里写「主题映射」")
    parser.add_argument("--allow-unjudged-domains", default="", metavar="理由",
                        help="引用来源未判读超过 5%% 时流水线默认暂停等补判；写明理由才放行")
    parser.add_argument("--source-limit", type=int,
                        help="引用域名/页面榜单条数,透传给 build_report_data;缺省售前 Top 20,0 为全量(售后)")
    parser.add_argument("--regions", help="逗号分隔区域:新采集时必填(决定采哪些国家),同时透传给 build_report_data")
    parser.add_argument("--repeats", type=int, default=3,
                        help="每题每平台跑几次,默认 3(Suda 2026-12-11);重出只跑了 1 次的旧报告传 1")
    parser.add_argument("--platforms", default="chatgpt,gemini,aimode,overview",
                        help="新采集时的平台,默认售前四平台 ChatGPT/Gemini/AI Mode/AIO")
    parser.add_argument("--brand-name", help="输出 HTML 文件名用的品牌名,缺省 report")
    parser.add_argument("--dry-run", action="store_true", help="只打印步骤计划,不执行")
    args = parser.parse_args()

    for path, label in ((args.questions, "题库"), (args.case, "Case")):
        if not path.exists():
            raise SystemExit(f"{label}不存在:{path}")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    try:
        resolve_case(args)
        # 情感模块必出，不分报告类型（Suda 2026-12-11；此前只拦售前诊断）
        if not (args.brands and args.target) and not args.allow_missing_sentiment and not args.dry_run:
            raise Pause(
                "「情感」是必出模块，缺 --brands/--target。"
                "按展示品牌传 --brands \"目标,配置1,配置2,配置3\" --target <目标品牌标准名> 后重跑；"
                "确实不出时加 --allow-missing-sentiment \"<理由>\"。")
        if not (args.brands and args.target) and args.allow_missing_sentiment:
            print(f"⚠ 报告缺情感，已按 --allow-missing-sentiment 放行:{args.allow_missing_sentiment}")
        stage_collect(args)
        if not args.collect.exists():
            raise Pause(f"采集目录 {args.collect} 不存在(dry-run 到此为止)")
        stage_crawl_integrity(args, args.out_dir)
        stage_lexicon(args)
        stage_build(args, args.out_dir)
        stage_diagnosis_prep(args, args.out_dir)
        stage_sentiment(args, args.out_dir)
        stage_comparison(args, args.out_dir)
        stage_translations(args, args.out_dir)
        stage_verify_render(args, args.out_dir)
    except Pause as pause:
        print(f"\n⏸ 暂停点:{pause}\n补齐后重跑同一命令即可续跑。")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
