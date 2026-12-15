/* 海外 GEO 售前诊断报告 · 前端计算引擎（2026-11-07）
 *
 * 数据筛选支持多选（几个平台、几种意图类型、几个主题合在一起看）。预算切片只覆盖单选组合，
 * 多选时由本引擎从 DATA.facts（逐条有效回答的原始事实 + Claim）现算出与预算切片同结构的数据，
 * 渲染层不用分两套。公式逐条对应 Python 实现：
 *   提及类 / 引用 KPI / 可见度矩阵   build_report_data.build_slice + core metrics.compute_metrics
 *   引用模块                         build_report_data.build_sources
 *   问题明细                         build_report_data.build_records + attach_sentiment 明细列
 *   情感模块                         attach_sentiment.build_claims_sentiment
 *   商品卡                           core shopping.compute_shopping_metrics（render_report.slim_shopping 的字段）
 * 单选组合下本引擎的输出必须与预算切片逐项一致：scripts/check_engine_parity.js 逐切片对账。
 * 改任何一侧的口径，两侧一起改，再跑对账。
 */
(function (root) {
  "use strict";

  // ---------- 与 Python 一致的格式化 ----------

  // Python f"{x:.{d}f}"：按 double 的精确值舍入，恰好落在 5 上时取偶数（JS toFixed 取大的）
  function pyFixed(x, d) {
    var full = x.toFixed(Math.min(100, d + 25));
    var dot = full.indexOf(".");
    var cut = dot + d + 1;
    var tail = full.slice(cut);
    if (/^50*$/.test(tail)) {
      var kept = full.slice(0, d ? cut : dot);
      var last = Number(kept.replace(".", "").slice(-1));
      if (last % 2 === 0) return kept;
    }
    return x.toFixed(d);
  }
  function fmtPct(frac) { return frac === null || frac === undefined ? "—" : pyFixed(frac * 100, 1) + "%"; }
  function fmtNum(v) { return v === null || v === undefined ? "—" : pyFixed(v, 1); }
  function pctNum(v) { return v === null || v === undefined ? null : Number(pyFixed(v * 100, 1)); }
  function round1(v) { return v === null || v === undefined ? null : Number(pyFixed(v, 1)); }
  function barWidth(value, max) {
    if (value === null || value === undefined || !max || max <= 0) return "0%";
    var pct = value / max * 100;
    return pct >= 99.95 ? "100%" : pyFixed(pct, 1) + "%";
  }
  // core _percent(digits=1) / _average(digits=1)：十进制精确值四舍五入（ROUND_HALF_UP），整数百分比去掉小数点
  //（8.45% → "8.5%"，8.0% → "8%"）。商品卡指标一律 1 位小数，与核心洞察的百分比同一精度。
  function corePercent(num, den) {
    if (!den) return { numerator: num, denominator: den, display: "—", raw: null };
    var tenths = Math.floor((2000 * num + den) / (2 * den));
    var text = (tenths / 10).toFixed(1).replace(/\.0$/, "");
    return { numerator: num, denominator: den, display: text + "%", raw: num / den };
  }
  function coreAverage(values) {
    if (!values.length) return { numerator: 0, denominator: 0, display: "—", raw: null };
    var sum = values.reduce(function (a, b) { return a + b; }, 0), n = values.length;
    var tenths = Math.floor((20 * sum + n) / (2 * n));
    return { numerator: sum, denominator: n, display: "#" + (tenths / 10).toFixed(1), raw: sum / n };
  }
  function cmp(a, b) { return a < b ? -1 : a > b ? 1 : 0; }

  function create(DATA) {
    var F = DATA.facts || {};
    var META = DATA.meta || {};
    var OBJ = F.objects || [];
    var TARGET = OBJ.map(function (o) { return o.role; }).indexOf("target");
    var Q = {};
    (META.questions || []).forEach(function (q) { Q[Number(q.qid)] = q; });
    var SENT = F.sentiment || null;
    var CLAIMS = F.claims || [];
    var INTERNAL_TO_LABEL = {};
    if (SENT) Object.keys(SENT.platform_internal || {}).forEach(function (label) {
      if ((META.platforms || []).indexOf(label) >= 0) INTERNAL_TO_LABEL[SENT.platform_internal[label]] = label;
    });
    var BUCKET = (F.source_types || []).map(function (t) { return t.bucket; });

    function inSel(list, value) { return !list || !list.length || list.indexOf(value) >= 0; }
    // 题目标签可能是一条（多标签用「、」连），按标签筛选时命中任意一个即可（Suda 2026-11-23）
    function qTags(q) {
      var raw = q.tag && q.tag !== "—" ? String(q.tag) : "";
      return raw ? raw.split("、").filter(Boolean) : [];
    }
    function qOk(sel, qid) {
      var q = Q[qid] || {};
      var tags = sel.tags || [];
      var tagOk = !tags.length || qTags(q).some(function (t) { return tags.indexOf(t) >= 0; });
      return inSel(sel.intents, q.intent) && inSel(sel.topics, q.topic) && tagOk;
    }
    function pick(sel) {
      return (F.answers || []).filter(function (a) {
        return inSel(sel.regions, a.r) && inSel(sel.platforms, a.p) && qOk(sel, a.q);
      });
    }
    function intentOf(a) { return (Q[a.q] || {}).intent; }
    function visibility(answers) {
      var groups = F.visibility_groups || [];
      for (var i = 0; i < groups.length; i += 1) {
        var got = answers.filter(function (a) { return groups[i].indexOf(intentOf(a)) >= 0; });
        if (got.length) return got;
      }
      return [];
    }
    // 等权平均各平台读数；有分母的 0 计入，无分母的不参与。
    function platformMean(models, numerator, denominator) {
      var rates = [];
      models.forEach(function (model) {
        var d = denominator(model);
        if (d) rates.push(numerator(model) / d);
      });
      rates.sort(function (a, b) { return a - b; });
      return rates.length ? rates.reduce(function (sum, n) { return sum + n; }, 0) / rates.length : null;
    }

    // 切片与逐题明细共用品牌公式，调用方决定样本范围。
    function objectRows(answers) {
      var models = new Map(), counts = OBJ.map(function () { return 0; });
      var cited = OBJ.map(function () { return 0; });
      function zeros() { return OBJ.map(function () { return 0; }); }
      answers.forEach(function (a) {
        if (!models.has(a.p)) models.set(a.p, { branded: 0, entries: 0, cites: 0,
          counts: zeros(), rankSum: zeros(), rankN: zeros(), own: zeros() });
        var m = models.get(a.p), owners = new Set();
        if (a.m.length) m.branded += 1;
        m.entries += a.m.length;
        a.m.forEach(function (x) {
          counts[x[0]] += 1;
          m.counts[x[0]] += 1;
          if (x[1]) { m.rankSum[x[0]] += x[1]; m.rankN[x[0]] += 1; }
        });
        m.cites += a.c.length;
        a.c.forEach(function (c) { if (c[0] >= 0) { m.own[c[0]] += 1; owners.add(c[0]); } });
        owners.forEach(function (i) { cited[i] += 1; });
      });
      return OBJ.map(function (o, i) {
        function n(m) { return m.counts[i]; }
        return {
          index: i, role: o.role, name: o.name, domain: o.domain,
          topics: o.topics || [], mention_count: counts[i],
          mention_rate: platformMean(models, n, function (m) { return m.branded; }),
          share_of_voice: platformMean(models, n, function (m) { return m.entries; }),
          average_rank: platformMean(models, function (m) { return m.rankSum[i]; }, function (m) { return m.rankN[i]; }),
          citation_share: platformMean(models, function (m) { return m.own[i]; }, function (m) { return m.cites; }),
          citation_rate: answers.length ? cited[i] / answers.length : null
        };
      });
    }
    function rankLookup(rows) {
      var out = {};
      if (rows.every(function (r) { return r.mention_rate === null; })) {
        rows.forEach(function (r) { out[r.index] = "—"; });
        return out;
      }
      var ordered = rows.slice().sort(function (a, b) {
        return ((b.mention_rate || 0) - (a.mention_rate || 0)) || cmp(a.name, b.name);
      });
      var last, lastRank = 0;
      ordered.forEach(function (r, i) {
        if (i === 0 || r.mention_rate !== last) { lastRank = i + 1; last = r.mention_rate; }
        out[r.index] = lastRank;
      });
      return out;
    }

    function slice(sel) {
      var answers = pick(sel);
      var vis = visibility(answers);
      var rows = objectRows(vis);
      // 配置竞品可挂在指定主题上（facts.objects[].topics）；选中的主题里只展示本线竞品。
      // 没选主题（全部 / 只选了意图类型）时展示全部配置竞品（2026-11-11 放开 3 个上限）。
      var selTopics = (sel.topics && sel.topics.length) ? sel.topics : [];
      var configured = rows.filter(function (r) {
        if (r.role === "target") return true;
        if (r.role !== "competitor") return false;
        if (!selTopics.length) return true;
        if (!r.topics || !r.topics.length) return true;
        return selTopics.some(function (t) { return r.topics.indexOf(t) >= 0; });
      });
      var open = rows.filter(function (r) { return r.role === "open"; }).sort(function (a, b) {
        return ((b.mention_rate || 0) - (a.mention_rate || 0)) || cmp(a.name, b.name);
      });
      // 展示品牌：本品与配置竞品必留，按提及率补开放品牌到合计 7 个
      //（Suda 2026-12-11，与 build_report_data.DISPLAY_BRAND_TOTAL 一致）。
      var display = configured.concat(open.slice(0, Math.max(0, 7 - configured.length)));
      var byMention = display.slice().sort(function (a, b) {
        return ((b.mention_rate || 0) - (a.mention_rate || 0)) || ((a.role !== "target") - (b.role !== "target"));
      });
      var ranks = rankLookup(rows);
      var maxRate = Math.max.apply(null, byMention.map(function (r) { return r.mention_rate || 0; }).concat([0]));
      var fills = F.competition_fills || [], fi = 0;
      var mentionRows = [], shareValues = [];
      byMention.forEach(function (r) {
        var fill, label;
        if (r.role === "target") { fill = "gold"; label = r.name + " ★"; } else { fill = fills[fi % fills.length]; fi += 1; label = r.name; }
        mentionRows.push([label, r.domain, fmtPct(r.mention_rate), barWidth(r.mention_rate, maxRate), fill, ranks[r.index]]);
        shareValues.push(r.share_of_voice === null ? null : pctNum(r.share_of_voice));
      });
      var rankRows = display.slice().sort(function (a, b) {
        return (a.average_rank !== null ? a.average_rank : 999) - (b.average_rank !== null ? b.average_rank : 999);
      }).map(function (r) {
        var item = [r.role === "target" ? r.name + " ★" : r.name, r.domain, fmtNum(r.average_rank)];
        if (r.role === "target") item.push("target");
        return item;
      });
      // 可见度矩阵：列 = 选中的平台（没选 = 全部），值是同一筛选下逐平台单算
      var platforms = sel.platforms && sel.platforms.length
        ? (META.platforms || []).filter(function (p) { return sel.platforms.indexOf(p) >= 0; }) : (META.platforms || []);
      var perPlat = platforms.map(function (p) {
        return objectRows(visibility(answers.filter(function (a) { return a.p === p; })));
      });
      var matrix = { platforms: platforms, mention: [], share: [], rank: [], sent: [], official: [] };
      byMention.forEach(function (r) {
        var label = r.role === "target" ? r.name + " ★" : r.name;
        function row(fn) { return { name: label, target: r.role === "target", vals: perPlat.map(function (pr) { return fn(pr[r.index]); }) }; }
        matrix.mention.push(row(function (x) { return pctNum(x.mention_rate); }));
        matrix.share.push(row(function (x) { return pctNum(x.share_of_voice); }));
        matrix.rank.push(row(function (x) { return round1(x.average_rank); }));
        matrix.sent.push(row(function () { return null; }));
        matrix.official.push(row(function (x) { return pctNum(x.citation_share); }));
      });
      var target = rows[TARGET];
      return {
        kpis: {
          mention_rate: fmtPct(target.mention_rate),
          mention_rank: String(ranks[TARGET] !== undefined ? ranks[TARGET] : rows.length),
          share_of_voice: fmtPct(target.share_of_voice),
          average_rank: fmtNum(target.average_rank),
          official_share: fmtPct(target.citation_share),
          official_citation_rate: fmtPct(target.citation_rate)
        },
        competition: { mention: mentionRows, share: shareValues, rank: rankRows },
        // 可见度与情感共用的展示品牌（与 competition.mention 同集，按提及率降序）。
        brand_display: byMention.map(function (r) { return r.name; }),
        matrix: matrix,
        sources: sources(answers),
        sentiment: sentiment(sel),
        comparison: winRate(sel),
        shopping: shopping(answers, platforms),
        records: records(sel, answers),
        _counts: { valid_answers: answers.length, visibility_answers: vis.length }
      };
    }

    // ---------- 引用模块（build_sources，全部意图类型） ----------
    function sources(answers) {
      var limit = F.source_limit || 0;
      function top(list) { return limit > 0 ? list.slice(0, limit) : list; }
      var HOST_ROWS_PER_DOMAIN = 5;
      var domainTypes = new Map(), hostTypes = new Map(), hostDomain = {};
      var pageMeta = {}, pageAnswers = {}, pageCounts = {}, officialCounts = {};
      var rawTotal = 0, officialCited = 0, bucketCounts = {}, tableRows = 0, unique = {};
      var domainAnswers = {}, hostAnswers = {}, typeAnswers = {};
      var models = new Map();
      function hitGroup(model, kind, key) {
        var group = model.groups[kind];
        group.set(key, (group.get(key) || 0) + 1);
      }
      answers.forEach(function (a, ai) {
        if (!models.has(a.p)) models.set(a.p, { total: 0, official: 0, groups: {
          type: new Map(), domain: new Map(), host: new Map(), page: new Map(), officialPage: new Map()
        } });
        var model = models.get(a.p);
        model.total += a.c.length;
        var hit = false;
        a.c.forEach(function (c) {
          rawTotal += 1;
          var domain = F.domains[c[1]];
          var bucket = BUCKET[c[2]];
          bucketCounts[bucket] = (bucketCounts[bucket] || 0) + 1;
          hitGroup(model, "type", bucket);
          if (c[0] === TARGET) { model.official += 1; hit = true; }
          if (c[4]) tableRows += 1;
          if (domain) {
            (domainAnswers[domain] = domainAnswers[domain] || {})[ai] = 1;
            if (!domainTypes.has(domain)) domainTypes.set(domain, new Map());
            var m = domainTypes.get(domain);
            m.set(c[2], (m.get(c[2]) || 0) + 1);
            hitGroup(model, "domain", domain);
          }
          var host = (c[5] !== undefined && c[5] >= 0) ? ((F.hosts || [])[c[5]] || "") : "";
          if (host) {
            hostDomain[host] = domain || "";
            hitGroup(model, "host", host);
            (hostAnswers[host] = hostAnswers[host] || {})[ai] = 1;
            if (!hostTypes.has(host)) hostTypes.set(host, new Map());
            var hmap = hostTypes.get(host);
            hmap.set(c[2], (hmap.get(c[2]) || 0) + 1);
          }
          (typeAnswers[bucket] = typeAnswers[bucket] || {})[ai] = 1;
          if (c[3] < 0) return;
          var url = F.urls[c[3]];
          unique[url] = 1;
          if (!(url in pageMeta)) pageMeta[url] = c[2];
          (pageAnswers[url] = pageAnswers[url] || {})[ai] = 1;
          pageCounts[url] = (pageCounts[url] || 0) + 1;
          hitGroup(model, "page", url);
          if (c[0] === TARGET) {
            officialCounts[url] = (officialCounts[url] || 0) + 1;
            hitGroup(model, "officialPage", url);
          }
        });
        if (hit) officialCited += 1;
      });
      function share(kind, key) {
        return fmtPct(platformMean(models, function (m) { return m.groups[kind].get(key) || 0; },
          function (m) { return m.total; }));
      }
      var order = F.bucket_order || [];
      var types = order.slice().sort(function (a, b) {
        return ((bucketCounts[b] || 0) - (bucketCounts[a] || 0)) || (order.indexOf(a) - order.indexOf(b));
      }).map(function (name) {
        return [name, share("type", name), String(bucketCounts[name] || 0), (F.bucket_fill || {})[name] || ""];
      });
      var SOURCE_SHORT = {"自有网站": "自有", "竞品网站": "竞品", "媒体网站": "媒体", "社交平台": "社交",
                          "新闻稿平台": "新闻稿", "机构网站": "机构", "其他": "其他"};
      function domainTypesOf(domain) {
        var m = domainTypes.get(domain), entries = [], total = 0;
        if (m) m.forEach(function (n, t) { entries.push([t, n]); total += n; });
        entries.sort(function (a, b) {
          return (b[1] - a[1]) || ((order.indexOf(BUCKET[a[0]] || "其他") - order.indexOf(BUCKET[b[0]] || "其他")));
        });
        return { entries: entries, total: total };
      }
      function domainMajority(domain) {
        var x = domainTypesOf(domain);
        return x.entries.length ? (BUCKET[x.entries[0][0]] || "其他") : "其他";
      }
      function domainBucket(domain) {
        return domainMajority(domain);
      }
      var domainCounts = [];
      domainTypes.forEach(function (m, d) {
        var n = 0;
        m.forEach(function (v) { n += v; });
        domainCounts.push([d, n]);
      });
      domainCounts.sort(function (a, b) { return (b[1] - a[1]) || cmp(a[0], b[0]); });
      var domainRows = top(domainCounts).map(function (x) { return [x[0], share("domain", x[0]), domainBucket(x[0])]; });
      var thirdParty = [];
      domainCounts.forEach(function (x) {
        var majority = domainMajority(x[0]);
        if (thirdParty.length >= 5 || majority === "自有网站" || majority === "竞品网站") return;
        thirdParty.push([x[0], share("domain", x[0]), domainBucket(x[0])]);
      });
      var mentionedAt = answers.map(function (a) { return a.m.some(function (x) { return x[0] === TARGET; }); });
      // 子域层（2026-12-10）：域名榜按可注册域名，子域挂在所属域名下展开；每个域名最多 5 个。
      var hostRows = [];
      (function () {
        var hostCounts = [];
        hostTypes.forEach(function (m, h) { var n = 0; m.forEach(function (v) { n += v; }); hostCounts.push([h, n]); });
        var byDomain = {};
        hostCounts.forEach(function (x) {
          var d = hostDomain[x[0]] || "";
          if (!d || x[0] === d) return;  // 根域本身不用再列一行
          (byDomain[d] = byDomain[d] || []).push(x);
        });
        Object.keys(byDomain).sort(cmp).forEach(function (d) {
          byDomain[d].sort(function (a, b) { return (b[1] - a[1]) || cmp(a[0], b[0]); })
            .slice(0, HOST_ROWS_PER_DOMAIN)
            .forEach(function (x) { hostRows.push([x[0], d, share("host", x[0]), hostBucketOf(x[0])]); });
        });
        function hostBucketOf(host) {
          var m = hostTypes.get(host), best = "其他", bestN = -1;
          if (!m) return best;
          m.forEach(function (n, t) {
            var label = BUCKET[t] || "其他";
            var rank = order.indexOf((BUCKET[t] || "其他"));
            if (n > bestN || (n === bestN && rank < order.indexOf(best))) { best = label; bestN = n; }
          });
          return best;
        }
      })();
      function sortedCounts(map) {
        return Object.keys(map).map(function (u) { return [u, map[u]]; })
          .sort(function (a, b) { return (b[1] - a[1]) || cmp(a[0], b[0]); });
      }
      var pageRows = top(sortedCounts(pageCounts)).map(function (x) {
        var mentioned = Object.keys(pageAnswers[x[0]] || {}).some(function (ai) { return mentionedAt[ai]; });
        return [x[0], BUCKET[pageMeta[x[0]]] || "其他", mentioned ? "提及" : "未提及", share("page", x[0])];
      });
      var officialRows = top(sortedCounts(officialCounts)).map(function (x) { return [x[0], share("officialPage", x[0])]; });
      function rate(set) { return answers.length ? fmtPct(Object.keys(set || {}).length / answers.length) : "—"; }
      var rates = { types: {}, domains: {}, subdomains: {}, pages: {} };
      types.forEach(function (r) { rates.types[r[0]] = rate(typeAnswers[r[0]]); });
      domainRows.forEach(function (r) { rates.domains[r[0]] = rate(domainAnswers[r[0]]); });
      hostRows.forEach(function (r) { rates.subdomains[r[0]] = rate(hostAnswers[r[0]]); });
      pageRows.concat(officialRows).forEach(function (r) { rates.pages[r[0]] = rate(pageAnswers[r[0]]); });
      return {
        total_citations: rawTotal,
        official_share: fmtPct(platformMean(models, function (m) { return m.official; }, function (m) { return m.total; })),
        official_citation_rate: answers.length ? fmtPct(officialCited / answers.length) : "—",
        rates: rates, types: types, domains: domainRows, subdomains: hostRows, third_party_domains: thirdParty,
        pages: pageRows, official_pages: officialRows,
        citation_units: { occurrences: rawTotal, unique_sources: Object.keys(unique).length, occurrences_in_table_rows: tableRows }
      };
    }

    // ---------- 情感（Claim 信号） ----------
    function claimOk(sel, c) {
      if (!inSel(sel.regions, c.r)) return false;
      if (sel.platforms && sel.platforms.length && sel.platforms.indexOf(INTERNAL_TO_LABEL[c.p]) < 0) return false;
      return qOk(sel, c.q);
    }
    function countSignal(models, c) {
      if (!models.has(c.p)) models.set(c.p, { positive: 0, negative: 0 });
      models.get(c.p)[c.d] += 1;
    }
    function signalShare(models, direction) {
      return platformMean(models || new Map(), function (m) { return m[direction]; },
        function (m) { return m.positive + m.negative; });
    }
    function signalKey(c) { return [c.b, c.r, c.p, c.k, c.t, c.d].join("\u0001"); }
    function sentiment(sel) {
      if (!SENT || !CLAIMS.length) return {};
      var claims = CLAIMS.filter(function (c) { return claimOk(sel, c); });
      var brands = SENT.brands || [], target = SENT.target;
      var seen = new Set(), perAttr = new Map(), perTheme = new Map(), byBrandModel = new Map();
      function bump(map, key, extra) {
        if (!map.has(key)) map.set(key, extra);
        map.get(key).v += 1;
      }
      claims.forEach(function (c) {
        if (brands.indexOf(c.b) < 0) return;
        if (c.d !== "positive" && c.d !== "negative") return;
        var key = signalKey(c);
        if (seen.has(key)) return;
        seen.add(key);
        if (!byBrandModel.has(c.b)) byBrandModel.set(c.b, new Map());
        countSignal(byBrandModel.get(c.b), c);
        bump(perAttr, [c.b, c.a, c.d].join("\u0001"), { b: c.b, a: c.a, s: c.d, v: 0 });
        var themeKey = JSON.stringify([c.b, c.h]);
        if (!perTheme.has(themeKey)) perTheme.set(themeKey, new Map());
        countSignal(perTheme.get(themeKey), c);
      });
      var byBrand = {};
      brands.forEach(function (b) {
        var pos = 0, neg = 0, attrs = [];
        perAttr.forEach(function (x) {
          if (x.b !== b) return;
          if (x.s === "positive") pos += x.v; else neg += x.v;
          attrs.push({ attribute: x.a, sentiment: x.s, occurrence: x.v });
        });
        attrs.sort(function (x, y) { return (y.occurrence - x.occurrence) || cmp(x.attribute, y.attribute); });
        byBrand[b] = { signal_total: pos + neg, positive_signals: pos, negative_signals: neg, pos_rate: fmtPct(signalShare(byBrandModel.get(b), "positive")),
          neg_rate: fmtPct(signalShare(byBrandModel.get(b), "negative")), by_attribute: attrs };
      });
      var themes = [], attrTheme = {};
      claims.forEach(function (c) {
        if (c.h && themes.indexOf(c.h) < 0) themes.push(c.h);
        attrTheme[c.a] = c.h;
      });
      var matrix = {};
      themes.forEach(function (theme) {
        matrix[theme] = {};
        brands.forEach(function (b) {
          var rows = [];
          perAttr.forEach(function (x) { if (x.b === b && attrTheme[x.a] === theme) rows.push(x); });
          if (!rows.length) {
            matrix[theme][b] = { pos: 0, neg: 0, top_attribute: "", top_count: 0, top_dir: "", rate: "—", neg_rate: "—" };
            return;
          }
          var top = rows[0];
          rows.forEach(function (x) { if (x.v > top.v || (x.v === top.v && x.a > top.a)) top = x; });
          var pos = 0, neg = 0;
          rows.forEach(function (x) { if (x.s === "positive") pos += x.v; else neg += x.v; });
          matrix[theme][b] = { pos: pos, neg: neg, top_attribute: top.a, top_count: top.v,
            top_dir: top.s === "positive" ? "pos" : "neg",
            rate: fmtPct(signalShare(perTheme.get(JSON.stringify([b, theme])), "positive")),
            neg_rate: fmtPct(signalShare(perTheme.get(JSON.stringify([b, theme])), "negative")) };
        });
      });
      var ts = byBrand[target] || { by_attribute: [] };
      function groups(direction) {
        var evidence = {};
        claims.forEach(function (c) {
          if (c.b !== target || c.d !== direction || (c.a in evidence) || !c.e) return;
          evidence[c.a] = { sentence: c.e, region: c.r, platform: c.p, question_id: String(c.q).padStart(4, "0") };
        });
        return ts.by_attribute.filter(function (x) { return x.sentiment === direction; }).map(function (x) {
          return { label: x.attribute, count: x.occurrence, evidence: evidence[x.attribute] || {} };
        });
      }
      var pos = ts.positive_signals || 0, neg = ts.negative_signals || 0;
      // 品牌情感占比表按正向占比从大到小（Suda 2026-11-27），与 attach_sentiment 同一规则、同一字段
      function rateValue(v) { var n = parseFloat(String(v == null ? "" : v).replace("%", "")); return Number.isFinite(n) ? n : -1; }
      var matrixRows = brands.filter(function (b) { return byBrand[b]; })
        .sort(function (a, b) { return (rateValue(byBrand[b].pos_rate) - rateValue(byBrand[a].pos_rate)) || cmp(a, b); })
        .map(function (b) {
          return { brand: b, target: b === target,
            values: [byBrand[b].pos_rate, String(byBrand[b].positive_signals), String(byBrand[b].negative_signals)] };
        });
      return {
        metric_basis: "claim_signals",
        summary: { total: pos + neg, pos: pos, neu: 0, neg: neg, pos_rate: fmtPct(signalShare(byBrandModel.get(target), "positive")),
          neg_rate: fmtPct(signalShare(byBrandModel.get(target), "negative")) },
        claims: { pos: groups("positive"), neg: groups("negative") },
        by_brand: byBrand,
        matrix: { columns: ["正向情感占比", "正向信号", "负向信号"], rows: matrixRows },
        theme_matrix: { themes: themes, brands: brands.slice(), matrix: matrix }
      };
    }

    // 明细使用与汇总相同的品牌、回答、claim 文本和方向去重键。
    function recordSentiment(sel) {
      var seen = new Set(), byQuestion = new Map();
      CLAIMS.forEach(function (c) {
        if (!claimOk(sel, c) || (c.d !== "positive" && c.d !== "negative")) return;
        if (c.b !== SENT.target && (SENT.brands || []).indexOf(c.b) < 0) return;
        var key = signalKey(c);
        if (seen.has(key)) return;
        seen.add(key);
        if (!byQuestion.has(c.q)) byQuestion.set(c.q, new Map());
        var byBrand = byQuestion.get(c.q);
        if (!byBrand.has(c.b)) byBrand.set(c.b, new Map());
        countSignal(byBrand.get(c.b), c);
      });
      return byQuestion;
    }

    // ---------- 问题明细（build_records） ----------
    function records(sel, answers) {
      var byQ = {};
      answers.forEach(function (a) { (byQ[a.q] = byQ[a.q] || []).push(a); });
      var sentQ = SENT ? (SENT.record_qids || []) : [];
      var sig = SENT ? recordSentiment(sel) : new Map();
      // 题库按市场写（同一句提示词可能只在某一个市场），选地区/平台后没有回答的题
      // 不应出现在明细里，否则筛选后条数不变（2026-11-11 实测）。
      return (META.questions || []).filter(function (q) {
        var qid = Number(q.qid);
        return qOk(sel, qid) && (byQ[qid] || []).length > 0;
      }).map(function (q) {
        var qid = Number(q.qid);
        var valid = byQ[qid] || [];
        var row = { qid: qid, en: q.en, zh: q.zh, topic: q.topic, intent: q.intent, tag: q.tag === "—" ? "" : (q.tag || ""),
          mention_rate: "—", rank: "—", mention_rank: "—", position: "—", share: "—",
          citation_share: "—", citation_rate: "—", sentiment: null, mentioned: null, brands: [] };
        if (valid.length) {
          row.brands = objectRows(valid);
          var target = row.brands[TARGET];
          row.mention_rate = fmtPct(target.mention_rate);
          row.share = fmtPct(target.share_of_voice);
          row.citation_share = fmtPct(target.citation_share);
          row.citation_rate = fmtPct(target.citation_rate);
          row.mentioned = target.mention_count > 0;
          row.position = fmtNum(target.average_rank);
          row.rank = row.mentioned ? row.position : String(OBJ.length);
          if (row.mentioned) row.mention_rank = String(rankLookup(row.brands)[TARGET]);
        }
        if (SENT && sentQ.indexOf(qid) >= 0) {
          var byBrand = sig.get(qid) || new Map();
          var rate = signalShare(byBrand.get(SENT.target), "positive");
          row.sentiment = rate === null ? null : fmtPct(rate);
          row.brand_sentiment = {};
          byBrand.forEach(function (models, b) {
            if ((SENT.brands || []).indexOf(b) >= 0) row.brand_sentiment[b] = fmtPct(signalShare(models, "positive"));
          });
        }
        return row;
      });
    }

    // ---------- 商品卡（compute_shopping_metrics，按平台分开） ----------
    function shopping(answers, platforms) {
      var dirs = META.platform_dirs || {};
      var scopeTypes = F.shopping_scope || [];
      var skuNames = F.sku_names || [];
      var out = {};
      platforms.forEach(function (label) {
        var list = answers.filter(function (a) { return a.p === label && a.s; });
        if (!list.length) return;
        var scoped = list.filter(function (a) { return scopeTypes.indexOf(intentOf(a)) >= 0; });
        var shop = scoped.filter(function (a) { return a.s.t > 0; });
        var present = {}, firstPos = {}, linked = {}, skuPos = {}, skuLinked = {};
        shop.forEach(function (a) {
          var seen = {}, link = {}, seenSku = {}, linkSku = {};
          a.s.k.forEach(function (k) {
            if (k[0] < 0) return;
            if (!(k[0] in seen)) seen[k[0]] = k[1];
            if (k[2]) link[k[0]] = 1;
            if (k[0] === TARGET && k[3] >= 0) {
              if (!(k[3] in seenSku)) seenSku[k[3]] = k[1];
              if (k[2]) linkSku[k[3]] = 1;
            }
          });
          Object.keys(seen).forEach(function (i) { (present[i] = present[i] || []).push(seen[i]); });
          Object.keys(link).forEach(function (i) { linked[i] = (linked[i] || 0) + 1; });
          Object.keys(seenSku).forEach(function (i) { (skuPos[i] = skuPos[i] || []).push(seenSku[i]); });
          Object.keys(linkSku).forEach(function (i) { skuLinked[i] = (skuLinked[i] || 0) + 1; });
        });
        var brands = [];
        OBJ.forEach(function (o, i) {
          if (o.role !== "target" && o.role !== "competitor") return;
          var pos = present[i] || [];
          brands.push({ name: o.name, role: o.role,
            shopping_visibility: corePercent(pos.length, shop.length),
            average_card_position: coreAverage(pos),
            official_link_coverage: corePercent(linked[i] || 0, pos.length) });
        });
        var skus = [];
        skuNames.forEach(function (name, i) {
          if (!skuPos[i]) return;
          skus.push({ name: name, shopping_visibility: corePercent(skuPos[i].length, shop.length),
            average_card_position: coreAverage(skuPos[i]),
            official_link_coverage: corePercent(skuLinked[i] || 0, skuPos[i].length) });
        });
        out[dirs[label] || label] = {
          product_field_returned: list.some(function (a) { return a.s.f !== 0; }),
          scope_answers: scoped.length, shopping_answers: shop.length,
          shopping_mode_rate: corePercent(shop.length, scoped.length),
          brands: brands, target_skus: skus
        };
      });
      return { by_platform: out };
    }

    // ---------- 对比题胜率（geo-metrics core comparison.tally） ----------
    function winRate(sel) {
      var rows = (F.comparisons || []).filter(function (c) {
        return inSel(sel.regions, c.r) && inSel(sel.platforms, c.p) && qOk(sel, c.q);
      });
      if (!rows.length) return null;
      function row(w, l, t) {
        var n = w + l + t;
        return { wins: w, losses: l, ties: t, n: n,
          rate: w + l ? fmtPct(w / (w + l)) : "—", rate_with_ties: n ? fmtPct(w / n) : "—" };
      }
      var total = { win: 0, loss: 0, tie: 0 }, groups = {}, order = [];
      rows.forEach(function (c) {
        total[c.w] += 1;
        if (!groups[c.o]) { groups[c.o] = { win: 0, loss: 0, tie: 0 }; order.push(c.o); }
        groups[c.o][c.w] += 1;
      });
      var byOpp = order.map(function (name) {
        var g = groups[name], r = row(g.win, g.loss, g.tie);
        r.name = name;
        return r;
      });
      byOpp.sort(function (a, b) { return (b.n - a.n) || cmp(a.name, b.name); });
      return { overall: row(total.win, total.loss, total.tie), by_opponent: byOpp };
    }

    var cache = {};
    return {
      slice: function (sel) {
        var key = JSON.stringify([sel.regions || [], sel.platforms || [], sel.intents || [], sel.topics || [], sel.tags || []]);
        if (!cache[key]) cache[key] = slice(sel);
        return cache[key];
      },
      _fmt: { pyFixed: pyFixed }
    };
  }

  var api = { create: create };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.ReportEngine = api;
})(typeof window !== "undefined" ? window : this);
