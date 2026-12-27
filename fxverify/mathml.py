# -*- coding: utf-8 -*-
"""HTML(MDPI-style) 中 MathML 公式提取 → LaTeX。

关键规则
--------
* 式号取**读者可见的 <label> 文本**（如 "(28)"），绝不从网页内部 id（FD29-...）的数字推断。
  实测 Malakho 2026 网页：FD28 显示式(27)，FD29 显示式(28)，FD33 显示式(32)，FD34 显示式(33)。
* 保留上下标、撇号(prime)、括号层级、分式、根号、重音(bar)。
* 无法识别的 MathML 元素不会静默猜：收集到 record['warnings'] 里，调用方须显式处理。

用法
----
    from fxverify.mathml import equation_records_from_html, mathml_to_latex
    recs = equation_records_from_html(html_text)
    rec = recs[0]   # dict: html_id, visible_label, latex, mathml, warnings
"""
from __future__ import annotations

import re
from typing import List, Optional

from bs4 import BeautifulSoup

__all__ = ['mathml_to_latex', 'equation_records_from_html', 'find_labeled_equations', 'duplicate_labels', 'count_math_elements']

GREEK = {
    'α': r'\alpha', 'β': r'\beta', 'γ': r'\gamma', 'δ': r'\delta', 'ε': r'\varepsilon',
    'ζ': r'\zeta', 'η': r'\eta', 'θ': r'\theta', 'ι': r'\iota', 'κ': r'\kappa',
    'λ': r'\lambda', 'μ': r'\mu', 'ν': r'\nu', 'ξ': r'\xi', 'π': r'\pi', 'ρ': r'\rho',
    'σ': r'\sigma', 'τ': r'\tau', 'υ': r'\upsilon', 'φ': r'\phi', 'χ': r'\chi',
    'ψ': r'\psi', 'ω': r'\omega',
    'Γ': r'\Gamma', 'Δ': r'\Delta', 'Θ': r'\Theta', 'Λ': r'\Lambda', 'Ξ': r'\Xi',
    'Π': r'\Pi', 'Σ': r'\Sigma', 'Υ': r'\Upsilon', 'Φ': r'\Phi', 'Ψ': r'\Psi', 'Ω': r'\Omega',
}

# multi-letter <mi> words understood as LaTeX operators
FUNCS = {'ln': r'\ln', 'log': r'\log', 'exp': r'\exp', 'sin': r'\sin', 'cos': r'\cos',
         'tan': r'\tan', 'arcsin': r'\arcsin', 'arccos': r'\arccos', 'arctan': r'\arctan',
         'max': r'\max', 'min': r'\min', 'det': r'\det', 'lim': r'\lim'}

MO_MAP = {
    '−': '-', '–': '-', '—': '-', '‐': '-', '‑': '-',
    '×': r'\times ', '·': r'\cdot ', '⋅': r'\cdot ', '∗': '*', '∙': r'\cdot ',
    '≤': r'\le ', '≥': r'\ge ', '≈': r'\approx ', '≠': r'\ne ', '≃': r'\simeq ',
    '±': r'\pm ', '∓': r'\mp ', '∞': r'\infty ', '∂': r'\partial ', '∇': r'\nabla ',
    '∑': r'\sum ', '∏': r'\prod ', '∫': r'\int ', '→': r'\to ', '⇒': r'\Rightarrow ',
    '′': "'", '″': "''", '‴': "'''",
    '⁡': '', '​': '', '﻿': '', '​': '',
}

BAR_CHARS = {'¯', '‾', '_', '¯', '‾', '―', '−'}
HAT_CHARS = {'^', 'ˆ', '̂', '⌃'}
VEC_CHARS = {'→', '⃗', '⃗'}

# tags whose children are simply concatenated
_SIMPLE = {'math', 'semantics', 'mrow', 'mstyle', 'mpadded', 'menclose', 'mphantom', 'merror',
           'maction', 'mtd'}

_WARNED = '__warnings__'


def _tag(el) -> str:
    return (el.name or '').split()[-1].lower() if getattr(el, 'name', None) else ''


def _kids(el):
    return [c for c in el.children if getattr(c, 'name', None)]


def _split_mi_run(word: str) -> list:
    """Split a run of single-letter <mi> chars into ['\\ln', 'x', ...] tokens.

    Multi-letter operator names (ln, log, exp, sin, cos, ...) are recognised inside the run
    (e.g. "μRTln" -> μ, R, T, \\ln). Everything else stays one token per character.
    """
    out = []
    i, n = 0, len(word)
    funcs = sorted(FUNCS, key=len, reverse=True)
    while i < n:
        hit = None
        for f in funcs:
            if word.startswith(f, i) and (i + len(f) == n
                                          or not (word[i + len(f)].isascii() and word[i + len(f)].isalpha())):
                hit = f
                break
        if hit:
            out.append(FUNCS[hit])
            i += len(hit)
        else:
            out.append(word[i])
            i += 1
    return out


def _conv_children(el, warnings: Optional[list] = None) -> str:
    """Convert children of a container, merging runs of single-letter <mi> into function names."""
    kids = _kids(el)
    out = []
    i = 0
    while i < len(kids):
        k = kids[i]
        t = _tag(k)
        if t == 'mi' and len(k.get_text(strip=True)) == 1:
            j = i
            word = ''
            while j < len(kids) and _tag(kids[j]) == 'mi' and len(kids[j].get_text(strip=True)) == 1:
                word += kids[j].get_text(strip=True)
                j += 1
            toks = _split_mi_run(word)
            for tok in toks:
                if tok in GREEK.values() or tok in FUNCS.values():
                    out.append(tok)
                else:
                    out.append(GREEK.get(tok, tok))
            if warnings is not None and word.islower() and 2 <= len(word) <= 3 \
                    and not any(tok in FUNCS.values() for tok in toks):
                warnings.append('single-char <mi> run %r - possible subscript/ambiguity; check against PDF'
                                % word)
            i = j
        elif t == 'mi' and k.get_text(strip=True) in FUNCS:
            out.append(FUNCS[k.get_text(strip=True)])
            i += 1
        else:
            out.append(_conv(k, warnings))
            i += 1
    return ' '.join(x for x in out if x)


def _mi(el, warnings=None) -> str:
    t = el.get_text(strip=True)
    if not t:
        return ''
    if t in GREEK:
        return GREEK[t]
    if t in FUNCS:
        return FUNCS[t]
    if t in {'′', "'"}:
        return "'"
    # ordinary identifier (single letter) — keep as-is
    return t


def _mn(el, warnings=None) -> str:
    return el.get_text(strip=True)


def _mo(el, warnings=None) -> str:
    t = el.get_text(strip=True)
    if t in MO_MAP:
        return MO_MAP[t]
    return t


def _compact(s: str) -> str:
    """Remove spaces inside sub/superscript braces (C_{G 1} -> C_{G1})."""
    return s.replace(' ', '')


def _msub(el, warnings=None) -> str:
    kids = _kids(el)
    if len(kids) != 2:
        return _conv_children(el, warnings)
    base, sub = _conv(kids[0], warnings), _conv(kids[1], warnings)
    return '%s_{%s}' % (base, _compact(sub))


def _msup(el, warnings=None) -> str:
    kids = _kids(el)
    if len(kids) != 2:
        return _conv_children(el, warnings)
    base, sup = _conv(kids[0], warnings), _conv(kids[1], warnings)
    s = sup.replace(' ', '')
    if s in ("'", '′', r'\prime', "''", "'''"):
        return base + s
    return '%s^{%s}' % (base, _compact(sup))


def _msubsup(el, warnings=None) -> str:
    kids = _kids(el)
    if len(kids) != 3:
        return _conv_children(el, warnings)
    base, sub, sup = (_conv(k, warnings) for k in kids)
    s = sup.replace(' ', '')
    if s in ("'", '′', r'\prime', "''", "'''"):
        return '%s_{%s}%s' % (base, _compact(sub), s)
    return '%s_{%s}^{%s}' % (base, _compact(sub), _compact(sup))


def _delim_balance(s: str) -> int:
    """Very small balance check for (), [] in a LaTeX fragment (ignores \\left etc.)."""
    return (s.count('(') - s.count(')')) + (s.count('[') - s.count(']'))


def _mfrac(el, warnings=None) -> str:
    kids = _kids(el)
    if len(kids) != 2:
        return _conv_children(el, warnings)
    num, den = _conv(kids[0], warnings), _conv(kids[1], warnings)
    # MDPI MathML sometimes leaves the closing ")" inside the denominator mrow
    # (e.g. den = "r i )").  If the closing delimiter is unbalanced in the denominator,
    # move it right after the fraction and record the repair.
    trailing = ''
    while den and den.rstrip()[-1] in ')]' and _delim_balance(den) < 0:
        ch = den.rstrip()[-1]
        den = den.rstrip()[:-1].rstrip()
        trailing = ch + trailing
    if trailing and warnings is not None:
        warnings.append('mfrac: moved unbalanced closing %r out of denominator (MDPI MathML markup issue)' % trailing)
    return r'\frac{%s}{%s}%s' % (num, den, trailing)


def _mfenced(el, warnings=None) -> str:
    op = el.get('open', '(')
    cl = el.get('close', ')')
    sep = el.get('separators', ',')
    kids = _kids(el)
    parts = [_conv(k, warnings) for k in kids]
    if len(parts) == 1:
        inner = parts[0]
    else:
        s = ',' if sep is None else sep
        inner = (' ' + (s if s else ' ') + ' ').join(parts)
    return r'\left%s %s \right%s' % (op, inner, cl)


def _mover(el, warnings=None) -> str:
    kids = _kids(el)
    if len(kids) != 2:
        return _conv_children(el, warnings)
    base, over = _conv(kids[0], warnings), _conv(kids[1], warnings)
    o = over.strip()
    if o in BAR_CHARS or o == '-' or o == r'\bar':
        return r'\bar{%s}' % base
    if o in HAT_CHARS:
        return r'\hat{%s}' % base
    if o in VEC_CHARS:
        return r'\vec{%s}' % base
    if warning_collect(warnings):
        warnings.append('mover: unknown accent %r' % o)
    return r'\overset{%s}{%s}' % (over, base)


def _munder(el, warnings=None) -> str:
    kids = _kids(el)
    if len(kids) != 2:
        return _conv_children(el, warnings)
    base, under = _conv(kids[0], warnings), _conv(kids[1], warnings)
    return r'\underset{%s}{%s}' % (under, base)


def _munderover(el, warnings=None) -> str:
    kids = _kids(el)
    if len(kids) != 3:
        return _conv_children(el, warnings)
    base, under, over = (_conv(k, warnings) for k in kids)
    return r'\overset{%s}{\underset{%s}{%s}}' % (over, under, base)


def _msqrt(el, warnings=None) -> str:
    return r'\sqrt{%s}' % _conv_children(el, warnings)


def _mroot(el, warnings=None) -> str:
    kids = _kids(el)
    if len(kids) != 2:
        return _conv_children(el, warnings)
    base, deg = _conv(kids[0], warnings), _conv(kids[1], warnings)
    return r'\sqrt[%s]{%s}' % (deg, base)


def _mtext(el, warnings=None) -> str:
    return r'\text{%s}' % el.get_text()


def _mtable(el, warnings=None) -> str:
    rows = []
    for tr in _kids(el):
        cells = [_conv_children(td, warnings) for td in _kids(tr)]
        rows.append(' & '.join(cells))
    return r' \\ '.join(rows)


_HANDLERS = {
    'mi': _mi, 'mn': _mn, 'mo': _mo,
    'msub': _msub, 'msup': _msup, 'msubsup': _msubsup,
    'mfrac': _mfrac, 'mfenced': _mfenced, 'mover': _mover, 'munder': _munder,
    'munderover': _munderover, 'msqrt': _msqrt, 'mroot': _mroot, 'mtext': _mtext,
    'mtable': _mtable,
}


def warning_collect(warnings) -> bool:
    return warnings is not None


def _conv(el, warnings=None) -> str:
    t = _tag(el)
    if not t:
        return ''
    if t in ('annotation', 'annotation-xml'):
        return ''
    if t in _HANDLERS:
        return _HANDLERS[t](el, warnings)
    if t in _SIMPLE:
        return _conv_children(el, warnings)
    if t == 'mspace':
        return ''
    if warnings is not None:
        warnings.append('unknown mathml tag: <%s>' % t)
    return _conv_children(el, warnings)


def _clean_tex(tex: str) -> str:
    tex = tex.replace('⁡', '').replace('​', '')
    tex = re.sub(r'\s+', ' ', tex).strip()
    return tex


def mathml_to_latex(math_el, warnings: Optional[list] = None) -> str:
    """Convert a BeautifulSoup <math> element (or its string) to a LaTeX string."""
    if isinstance(math_el, str):
        math_el = BeautifulSoup(math_el, 'lxml').find('math')
        if math_el is None:
            raise ValueError('no <math> element in input string')
    return _clean_tex(_conv(math_el, warnings))


def _label_to_number(label_text: str) -> str:
    """'(28)' -> '28'; keeps prefixes like 'A.1'.  Never derives the number from the HTML id."""
    s = label_text.strip()
    m = re.match(r'^\(\s*([^()]+?)\s*\)$', s)
    if m:
        return m.group(1).strip()
    return s.strip('()').strip()


def find_labeled_equations(html_text: str) -> List[dict]:
    """Return every display-equation record found in the HTML, in document order.

    Each record: {index, html_id, visible_label, latex, mathml, warnings}

    Supported page layouts:
      1. MDPI-style: a container whose id starts with ``FD<digits>`` holding a <math> and a
         reader-visible <label> (the equation number comes from the label, never the id);
      2. generic: any <math> whose ancestor (within 3 levels) also contains a <label>.
    Unlabeled <math> elements are not extracted; use ``count_math_elements`` to detect
    "MathML exists but nothing was extracted" and ask for a manual check.
    """
    soup = BeautifulSoup(html_text, 'lxml')
    recs: List[dict] = []
    used = set()

    def _add(math_el, html_id, visible):
        warnings: list = []
        latex = mathml_to_latex(math_el, warnings)
        recs.append({
            'index': len(recs) + 1,
            'html_id': html_id,
            'visible_label': visible,
            'latex': latex,
            'mathml': str(math_el),
            'warnings': warnings,
        })
        used.add(id(math_el))

    # (1) MDPI: display equations wrapped in div.html-disp-formula-info, id FDn-<journal>-...
    for div in soup.find_all(id=re.compile(r'^FD\d+')):
        math_el = div.find('math')
        if math_el is None or id(math_el) in used:
            continue
        lab_el = div.find('label')
        visible = _label_to_number(lab_el.get_text()) if lab_el is not None else None
        _add(math_el, div.get('id'), visible)

    # (2) generic layout: a <math> whose ancestor (within 3 levels) holds a <label>
    for math_el in soup.find_all('math'):
        if id(math_el) in used:
            continue
        par, lab_el, depth = math_el.parent, None, 0
        while par is not None and depth < 3:
            cand = par.find('label')
            if cand is not None:
                lab_el = cand
                break
            par = par.parent
            depth += 1
        if lab_el is None:
            continue
        visible = _label_to_number(lab_el.get_text())
        _add(math_el, (par.get('id') if par is not None else None), visible)

    # duplicate visible labels are ambiguous: warn on every affected record (never silent)
    from collections import Counter
    cnt = Counter(r['visible_label'] for r in recs if r.get('visible_label') is not None)
    for r in recs:
        v = r.get('visible_label')
        if v is not None and cnt[v] > 1:
            ids = [x['html_id'] for x in recs if x.get('visible_label') == v]
            r['warnings'].append('duplicate visible_label %r appears %d times in HTML (ids: %s)'
                                 % (v, cnt[v], ', '.join(str(i) for i in ids)))
    return recs


def count_math_elements(html_text: str) -> int:
    """Total number of <math> elements in the HTML (to detect un-extracted MathML)."""
    return len(BeautifulSoup(html_text, 'lxml').find_all('math'))


def duplicate_labels(records: List[dict]) -> dict:
    """Return {visible_label: count} for labels that occur more than once."""
    from collections import Counter
    cnt = Counter(r.get('visible_label') for r in records if r.get('visible_label') is not None)
    return {k: v for k, v in cnt.items() if v > 1}


def equation_records_from_html(html_text: str) -> List[dict]:
    """Alias of find_labeled_equations (stable public name)."""
    return find_labeled_equations(html_text)


def label_map(records: List[dict]) -> dict:
    """Convenience: visible_label -> record (warns on duplicates by keeping the first)."""
    out = {}
    for r in records:
        v = r.get('visible_label')
        if v is None:
            continue
        if v in out:
            out[v].setdefault('duplicate_of', []).append(r['html_id'])
            continue
        out[v] = r
    return out
