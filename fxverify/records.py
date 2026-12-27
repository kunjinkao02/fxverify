# -*- coding: utf-8 -*-
"""公式卡（formula card）：原始表达式 / 转换后的计算表达式 / 变量与单位 / 上游定义 / 修订记录。

每张卡是一个 JSON dict（见 make_card）。中文/英文皆可。
  * original   原文表达式（MathML + 按可见式号转录的 LaTeX）
  * normalized 计算用的形式（可另存），不得覆盖 original
  * variables  变量表：符号 / 含义 / 单位 / 维度类别(kind) / 定义来源
  * variants   同名异义、带撇号系数等变体分别列
  * revisions  修改记录（只追加）

validate_card(card) 返回问题列表（空 = 通过）。不确定的符号必须写明，不静默猜。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = ['make_card', 'from_extraction', 'validate_card', 'save_card', 'load_card',
           'base_symbol', 'is_primed', 'new_variable', 'add_revision']

_REQUIRED = ('id', 'visible_label', 'original', 'variables')


def is_primed(symbol: str) -> bool:
    s = str(symbol)
    return s.endswith("'") or s.endswith('′') or r'\prime' in s or r"'" in s


def base_symbol(symbol: str) -> str:
    """'C_{G1}'' -> 'C_{G1}'  (only strips trailing primes)."""
    s = str(symbol).strip()
    while s.endswith("'") or s.endswith('′'):
        s = s[:-1]
    return s


def new_variable(symbol: str, meaning: str = '', unit: str = '-', kind: str = '',
                 definition: str = '', **extra) -> Dict[str, Any]:
    """Create a variable entry.

    kind: dimensional | dimensionless | primed | symbol | index | constant
    """
    v = {'symbol': symbol, 'meaning': meaning, 'unit': unit,
         'kind': kind or ('primed' if is_primed(symbol) else 'symbol'),
         'definition': definition}
    v.update(extra)
    return v


def make_card(id_: str, visible_label: str, latex: str, *, mathml: str = '',
              paper: Optional[dict] = None, source: Optional[dict] = None,
              variables: Optional[List[dict]] = None, upstream: Optional[List[str]] = None,
              variants: Optional[List[dict]] = None, normalized: Optional[dict] = None,
              status: str = 'transcribed') -> Dict[str, Any]:
    return {
        'id': id_,
        'paper': paper or {},
        'visible_label': str(visible_label),
        'source': source or {},
        'original': {'mathml': mathml, 'latex': latex},
        'normalized': normalized or {'latex': '', 'notes': ''},
        'variables': list(variables or []),
        'upstream': list(upstream or []),
        'variants': list(variants or []),
        'revisions': [],
        'status': status,
    }


def from_extraction(rec: dict, id_: str, *, paper: Optional[dict] = None,
                    variables: Optional[List[dict]] = None,
                    upstream: Optional[List[str]] = None,
                    variants: Optional[List[dict]] = None) -> Dict[str, Any]:
    """Build a card from an fxverify.mathml extraction record."""
    return make_card(
        id_=id_, visible_label=rec.get('visible_label') or '', latex=rec.get('latex', ''),
        mathml=rec.get('mathml', ''), paper=paper,
        source={'kind': 'html_mathml', 'anchor': rec.get('html_id'), 'warnings': rec.get('warnings', [])},
        variables=variables, upstream=upstream, variants=variants)


def validate_card(card: Dict[str, Any]) -> List[str]:
    """Return a list of problems (empty = OK)."""
    problems: List[str] = []
    for k in _REQUIRED:
        if k not in card:
            problems.append('missing required field: %s' % k)
    if not card.get('visible_label'):
        problems.append('visible_label is empty (must be the visible <label>, not an HTML id)')
    if not card.get('original', {}).get('latex'):
        problems.append('original.latex is empty')
    src_anchor = (card.get('source') or {}).get('anchor') or ''
    m = re.match(r'^FD(\d+)', src_anchor)
    if m and card.get('visible_label'):
        # anchor number != visible label is EXPECTED; only record it for transparency
        pass
    variables = card.get('variables') or []
    if not isinstance(variables, list):
        problems.append('variables must be a list')
        variables = []
    seen: Dict[str, str] = {}
    for idx, v in enumerate(variables):
        if not isinstance(v, dict) or 'symbol' not in v:
            problems.append('variables[%d] missing symbol' % idx)
            continue
        sym = v['symbol']
        unit = v.get('unit', '-')
        kind = v.get('kind', '')
        if not kind:
            problems.append('variable %r missing kind (dimensional/dimensionless/primed/...)' % sym)
        if is_primed(sym) and not (v.get('meaning') or v.get('definition') or v.get('primed_from')):
            problems.append('primed symbol %r must carry meaning/definition/primed_from' % sym)
        if kind not in ('dimensionless', 'index', 'symbol') and unit not in ('-', ''):
            # validate the unit string with pint (without hard dependency failure)
            try:
                from .verify import ureg
                ureg.parse_units(unit)
            except Exception as exc:  # noqa: BLE001
                problems.append('variable %r has unparseable unit %r: %s' % (sym, unit, exc))
        if sym in seen and seen[sym] != (v.get('meaning') or ''):
            problems.append('symbol %r appears twice with different meanings' % sym)
        seen[sym] = v.get('meaning') or ''
    # same base symbol with different primes / meanings should be flagged in `variants`
    bases: Dict[str, List[str]] = {}
    for v in variables:
        if isinstance(v, dict) and 'symbol' in v:
            bases.setdefault(base_symbol(v['symbol']), []).append(v['symbol'])
    for b, syms in bases.items():
        if len(set(syms)) > 1:
            known = [x for v in (card.get('variants') or []) for x in (v.get('symbols') or [])]
            if not any(s in known for s in syms):
                problems.append('base symbol %r has multiple forms %r but no matching variants entry' % (b, syms))
    return problems


def add_revision(card: Dict[str, Any], date: str, action: str, note: str = '',
                 basis: str = '') -> Dict[str, Any]:
    card.setdefault('revisions', []).append({'date': date, 'action': action,
                                              'note': note, 'basis': basis})
    return card


def save_card(card: Dict[str, Any], path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding='utf-8')


def load_card(path) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding='utf-8'))
