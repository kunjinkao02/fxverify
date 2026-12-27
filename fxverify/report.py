# -*- coding: utf-8 -*-
"""核验结果输出：Markdown / JSON。

块（block）结构（dict）：
  heading  小节标题（可选）
  text     文字说明（可选）
  table    {"headers": [...], "rows": [[...], ...]}   （可选）
  checks   [CheckResult | dict(name, ok, detail)]    （可选）
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

__all__ = ['render_markdown', 'summarize', 'checks_as_dicts']


def _check_dict(c) -> Dict[str, Any]:
    if hasattr(c, 'as_dict'):
        return c.as_dict()
    return dict(c)


def checks_as_dicts(checks: Iterable) -> List[Dict[str, Any]]:
    return [_check_dict(c) for c in checks]


def summarize(checks: Iterable) -> Dict[str, int]:
    rows = checks_as_dicts(checks)
    n = len(rows)
    ok = sum(1 for r in rows if r.get('ok'))
    return {'total': n, 'passed': ok, 'failed': n - ok}


def render_markdown(title: str, blocks: Iterable[Dict[str, Any]], subtitle: str = '') -> str:
    out = ['# ' + title, '']
    if subtitle:
        out += [subtitle, '']
    all_checks: List[Dict[str, Any]] = []
    for b in blocks:
        if b.get('heading'):
            out += ['## ' + b['heading'], '']
        if b.get('text'):
            out += [b['text'], '']
        tbl = b.get('table')
        if tbl:
            hs = tbl['headers']
            out.append('| ' + ' | '.join(str(h) for h in hs) + ' |')
            out.append('|' + '|'.join(['---'] * len(hs)) + '|')
            for row in tbl['rows']:
                out.append('| ' + ' | '.join(str(x) for x in row) + ' |')
            out.append('')
        chs = b.get('checks') or []
        if chs:
            out.append('| check | ok | detail |')
            out.append('|---|---|---|')
            for r in checks_as_dicts(chs):
                all_checks.append(r)
                out.append('| %s | %s | %s |' % (r.get('name', ''),
                                                  'PASS' if r.get('ok') else 'FAIL',
                                                  str(r.get('detail', '')).replace('|', '\\|')))
            out.append('')
    s = summarize(all_checks)
    out += ['---', '', '**汇总**：%d 项，通过 %d，失败 %d' % (s['total'], s['passed'], s['failed']), '']
    return '\n'.join(out)
