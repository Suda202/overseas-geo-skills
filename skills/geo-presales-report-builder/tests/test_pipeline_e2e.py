"""Offline collection → integrity gate → metrics → translated HTML regression.

Run with pytest --basetemp <directory> to retain the fixture, audit and HTML.
"""
import json
import shutil
import sys

import pytest

from test_win_rate_e2e import SCRIPTS, build, run


@pytest.mark.skipif(shutil.which('node') is None, reason='需要 node')
def test_pipeline_resume_after_collection_changes(tmp_path):
    build(tmp_path)
    collect = tmp_path / 'collect'
    out = tmp_path / 'pipeline'
    case = tmp_path / 'case.json'
    case.write_text(json.dumps({**json.loads(case.read_text()), '报告类型': '售后基线'}))
    cmd = (sys.executable, SCRIPTS / 'run_pipeline.py', '--collect', collect,
           '--questions', tmp_path / 'q.csv', '--case', case, '--lexicon', tmp_path / 'lex.json',
           '--out-dir', out, '--regions', 'US', '--repeats', '2',
           '--allow-missing-sentiment', 'offline fixture')
    result = run(*cmd)
    assert result.returncode == 3 and '1/2 次' in result.stdout, result.stdout + result.stderr
    assert not (out / 'crawl-integrity.json').exists()

    for p in collect.glob('scraper.*/*/*.json'):
        shutil.copyfile(p, p.with_name(f'{p.stem}-r2.json'))
    result = run(*cmd)
    assert result.returncode == 3 and '译文未齐' in result.stdout, result.stdout + result.stderr
    passed = out / 'crawl-integrity.passed'
    before = passed.read_text()
    data = json.loads((out / 'report-data.json').read_text())
    assert len(data['details']) == 12
    assert data['slices']['||']['kpis']['mention_rate'] != '—'
    batches = out / 'translation-batches'
    for batch in sorted(batches.glob('batch-*.json')):
        items = json.loads(batch.read_text())
        (batches / f'{batch.stem}-zh.json').write_text(json.dumps(
            {item['key']: '测试回答：Acme Matcha' for item in items}, ensure_ascii=False))
    result = run(*cmd)
    assert result.returncode == 0, result.stdout + result.stderr
    assert passed.read_text() == before and '采集目录没变' in result.stdout
    html = out / 'report-售后基线报告.html'
    assert html.stat().st_size > 10_000

    row = collect / 'scraper.chatgpt' / 'US' / '0001-r2.json'
    raw = json.loads(row.read_text())
    raw['task_result']['result_text'] = ''
    row.write_text(json.dumps(raw))
    result = run(*cmd)
    assert result.returncode == 3 and '重新审计' in result.stdout, result.stdout + result.stderr
    assert not passed.exists()
    assert json.loads((out / 'crawl-integrity.json').read_text())['counts']['defects'] > 0
