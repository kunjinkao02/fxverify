# -*- coding: utf-8 -*-
"""数学与物理校验（SymPy + Pint）。

功能：
  * sympy_equiv / check_identity   符号等价（simplify(a-b)==0）
  * check_points_equal             数值点代回（相对/绝对容差）
  * check_limit                    极限检查
  * check_value                    数值代回与比较
  * check_dimension / dimension     量纲检查（Pint）
  * check_unit_equivalence         单位等价测试：同一量换等价单位，输出须相同
  * to_quantity                    (value, unit) → Pint Quantity

原则：
  * 无法解析/含歧义 → 抛 VerifyError 或返回 ok=False 并写明，不静默通过。
  * 同一个可疑换算的两条路径不算独立（调用方须保证独立路径）。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import sympy as sp
import pint

__all__ = [
    'CheckResult', 'VerifyError', 'ureg', 'to_quantity',
    'latex_to_sympy', 'sympy_equiv', 'check_identity', 'check_points_equal',
    'check_limit', 'check_value', 'check_dimension', 'dimension',
    'check_unit_equivalence', 'check_unit_equivalence_multi', 'quantity_equal', 'relative_error',
    'check_formula_against_data', 'check_regular_point', 'log_ratio',
]

ureg = pint.UnitRegistry()


class VerifyError(ValueError):
    """Raised when an expression cannot be parsed / is ambiguous / is not checkable."""


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ''
    data: dict = field(default_factory=dict)
    error_type: str = ''   # '' | 'parse_error' | 'invalid_input' | 'eval_error' | 'mismatch'

    def as_dict(self) -> Dict[str, Any]:
        return {'name': self.name, 'ok': bool(self.ok), 'detail': self.detail,
                'data': self.data, 'error_type': self.error_type}


# --------------------------------------------------------------------------- SymPy helpers

def _to_sympy(expr) -> sp.Basic:
    # an equation ``lhs = rhs`` is verified in residual form ``lhs - rhs``
    if isinstance(expr, sp.Equality):
        return expr.lhs - expr.rhs
    if isinstance(expr, sp.Basic):
        return expr
    if isinstance(expr, (int, float, complex)):
        return sp.sympify(expr)
    if isinstance(expr, str):
        e = latex_to_sympy(expr)
        return e.lhs - e.rhs if isinstance(e, sp.Equality) else e
    raise VerifyError('cannot convert %r to sympy expression' % (type(expr),))


def _read_braced(s: str, j: int):
    """j points at '{'; return (inner_text, index after the matching '}')."""
    depth = 0
    k = j
    while k < len(s):
        if s[k] == '{':
            depth += 1
        elif s[k] == '}':
            depth -= 1
            if depth == 0:
                return s[j + 1:k], k + 1
        k += 1
    raise VerifyError('unbalanced braces in overbar expression: %r' % s[:80])


def _read_suffix(s: str, j: int):
    """Read optional _{...}/^{...} (or single token) after a group; return (text, new index)."""
    start = j
    while j < len(s) and s[j] in '_^':
        j += 1
        if j < len(s) and s[j] == '{':
            _, j = _read_braced(s, j)
        elif j < len(s) and s[j] == '\\':
            mm = re.match(r'\\[A-Za-z]+|\\.', s[j:])
            j += len(mm.group(0)) if mm else 1
        elif j < len(s):
            j += 1
    return s[start:j], j


_OVERBAR_RE = re.compile(r'\\(?:bar|overline)\s*')
# Uppercase only: restored target names are 'bar{...}' with the original (lowercase/other)
# content, so they can never contain a placeholder letter -> any placeholder left after
# restoration is an unmistakable sign of an unrestorable structure.
_BAR_PLACEHOLDER_LETTERS = 'ZQJXYVWUKTSRPNMLHGEDCBA'


def _protect_overbars(s: str):
    """Replace each \\bar{...} / \\overline{...} (bar scope ONLY) by a placeholder single-letter
    symbol and return (new_string, {placeholder: symbol_name}).

    Trailing sub/superscripts and primes are NOT consumed here: they stay in the LaTeX and are
    parsed structurally (so ``\\bar{T}^{2}`` becomes a power and ``\\bar{f}_r`` ==
    ``\\bar{f}_{r}``).  After parsing, placeholder letters are restored inside symbol names too
    (e.g. ``P_{Z}`` -> ``P_{bar{\\bar{n}}}``) so different components never collapse.
    """
    out = []
    mapping = {}
    used = set(s)
    letters = [c for c in _BAR_PLACEHOLDER_LETTERS if c not in used]
    li = 0
    i = 0
    while i < len(s):
        m = _OVERBAR_RE.match(s, i)
        if not m:
            out.append(s[i])
            i += 1
            continue
        j = m.end()
        if j < len(s) and s[j] == '{':
            inner, j = _read_braced(s, j)
        elif j < len(s) and s[j] == '\\':
            mm = re.match(r'\\[A-Za-z]+|\\.', s[j:])
            tok = mm.group(0) if mm else s[j]
            j += len(tok)
            inner = tok
        elif j < len(s):
            inner = s[j]
            j += 1
        else:
            raise VerifyError('dangling overbar command in %r' % s[:80])
        key = 'bar{' + ''.join(inner.split()) + '}'
        if li >= len(letters):
            raise VerifyError('too many overbar groups in one expression to protect')
        ph = letters[li]
        li += 1
        mapping[ph] = key
        # keep a lexical boundary on both sides: without the spaces \alpha\bar{x} would
        # become \alphaZ (one unknown token) and x\bar{y} would become the symbol xZ.
        out.append(' ' + ph + ' ')
        i = j
    return ''.join(out), mapping


def _rename_placeholders(name: str, mapping) -> str:
    for ph, target in mapping.items():
        name = name.replace(ph, target)
    return name


def _restore_bar_symbols(expr, mapping):
    """Replace placeholder letters inside ALL symbol-like names: free/bound symbols AND
    applied-undefined-function heads.

    ``\\bar{u}(r)`` parses to the applied function ``Z(r)``: the head ``Z`` is NOT in
    ``free_symbols``, so restoring only free symbols left ``\\bar{u}(r)`` and
    ``\\bar{v}(r)`` both as ``Z(r)`` (wrongly equal).  Placeholders are uppercase-only and
    never occur in restored target names, so a placeholder letter left in any remaining
    atom name means the structure could not be restored reliably -> VerifyError (refuse
    to compare) rather than silently keeping the placeholder as a symbol.
    """
    if not mapping:
        return expr
    sym_subs = {}
    for sym in expr.atoms(sp.Symbol):
        nm = str(sym)
        new = _rename_placeholders(nm, mapping)
        if new != nm:
            sym_subs[sym] = sp.Symbol(new)
    if sym_subs:
        expr = expr.subs(sym_subs)
    fn_subs = {}
    for fn in expr.atoms(sp.Function):
        cls = fn.func
        nm = getattr(cls, '__name__', None) or str(cls)
        new = _rename_placeholders(nm, mapping)
        if new != nm:
            fn_subs[fn] = sp.Function(new)(*fn.args)
    if fn_subs:
        expr = expr.xreplace(fn_subs)
    leftovers = set()
    for sym in expr.atoms(sp.Symbol):
        if any(ph in str(sym) for ph in mapping):
            leftovers.add(str(sym))
    for fn in expr.atoms(sp.Function):
        nm = getattr(fn.func, '__name__', '') or ''
        if any(ph in nm for ph in mapping):
            leftovers.add(nm)
    if leftovers:
        raise VerifyError('cannot reliably restore overbar symbol(s) %r -> refusing to compare'
                          % sorted(leftovers))
    return expr


def latex_to_sympy(tex: str) -> sp.Basic:
    """Convert a LaTeX-ish string (as produced by fxverify.mathml) to SymPy.

    Notes (not silent):
      * \\left / \\right / \\, / \\; / \\quad are stripped;
      * \\bar{X} / \\overline{X} (with optional trailing sub/superscripts) is replaced by a
        distinct placeholder symbol whose name encodes the whole span, e.g.
        ``bar{\\bar{p}_{1}}``.  Bars are NOT stripped: local q vs mean q-bar, different
        subscripts, and different bar scopes (``\\overline{x y}`` vs ``x\\bar{y}``) stay distinct.
      * \\text{...} content is kept as plain text tokens;
      * strict=True: incomplete or malformed LaTeX (e.g. ``x+``, ``\\frac{x}{y}+``, ``x)``)
        is REJECTED (VerifyError) instead of silently parsing only the valid prefix.
    Raises VerifyError on parse failure.
    """
    from sympy.parsing.latex import parse_latex

    s = str(tex).strip()
    s = s.replace(r'\left', '').replace(r'\right', '')
    s = s.replace(r'\,', ' ').replace(r'\;', ' ').replace(r'\:', ' ').replace(r'\!', '')
    s = s.replace(r'\quad', ' ').replace(r'\qquad', ' ')
    s, bar_map = _protect_overbars(s)
    s = re.sub(r'\\text\{([^{}]*)\}', r'\1', s)
    s = s.replace('−', '-').replace('×', r'\times ')
    try:
        expr = parse_latex(s, strict=True)   # strict: refuse incomplete/invalid input
    except Exception as e:  # noqa: BLE001
        raise VerifyError('cannot parse LaTeX (strict): %r (%s)' % (s[:120], e))
    return _restore_bar_symbols(expr, bar_map)


def _finite_complex(x) -> bool:
    return math.isfinite(x.real) and math.isfinite(x.imag)


def _valid_tolerance(rtol, atol) -> bool:
    try:
        rtol = float(rtol)
        atol = float(atol)
    except Exception:  # noqa: BLE001
        return False
    if not (math.isfinite(rtol) and math.isfinite(atol)):
        return False
    if rtol < 0 or atol < 0:
        return False
    if rtol == 0 and atol == 0:
        return False
    return True


def _value_is_finite(v) -> bool:
    """True only for a finite numeric substitution value (not oo/-oo/nan/zoo/symbol)."""
    if isinstance(v, sp.Basic):
        try:
            val = sp.N(v)
            if getattr(val, 'is_finite', None) is False:
                return False
            c = complex(val)
            return math.isfinite(c.real) and math.isfinite(c.imag)
        except Exception:  # noqa: BLE001
            return False
    try:
        c = complex(v)
        return math.isfinite(c.real) and math.isfinite(c.imag)
    except Exception:  # noqa: BLE001
        return False


def _subs_finite(subs: dict) -> bool:
    """Data checks require finite numeric substitution points (limits belong to check_limit)."""
    return all(_value_is_finite(v) for v in subs.values())


def sympy_equiv(a, b) -> Tuple[bool, str]:
    """Return (is_equivalent, residual). Symbolic simplify of a-b.

    A VerifyError (unparseable / ambiguous symbol such as an overbar) propagates up to
    the check_* wrapper, which turns it into ok=False with the reason.
    """
    a = _to_sympy(a)
    b = _to_sympy(b)
    diff = sp.simplify(sp.expand(a - b))
    if diff == 0:
        return True, '0'
    diff2 = sp.simplify(a - b)
    if diff2 == 0:
        return True, '0'
    return False, str(diff2)


def check_identity(a, b, name: str = 'identity') -> CheckResult:
    try:
        ok, residual = sympy_equiv(a, b)
    except VerifyError as e:
        return CheckResult(name, False, 'parse/convert refused: %s' % e, error_type='parse_error')
    return CheckResult(name, ok, 'residual: %s' % residual)


def check_points_equal(a, b, points: Sequence[dict], rtol: float = 1e-9,
                       atol: float = 0.0, name: str = 'points') -> CheckResult:
    """Substitute numeric points and compare a vs b (evaluated in float).

    Rejects: empty point list, invalid tolerance, non-finite values at a point
    (pole/undefined) - never silently passes without valid evidence.
    """
    if not _valid_tolerance(rtol, atol):
        return CheckResult(name, False, 'invalid tolerance rtol=%r atol=%r' % (rtol, atol), error_type='invalid_input')
    try:
        a = _to_sympy(a)
        b = _to_sympy(b)
    except VerifyError as e:
        return CheckResult(name, False, 'parse/convert refused: %s' % e, error_type='parse_error')
    pts = list(points)
    if not pts:
        return CheckResult(name, False, 'no points provided - cannot pass without evidence', error_type='invalid_input')
    worst = 0.0
    worst_pt = None
    for i, pt in enumerate(pts):
        if not _subs_finite(pt):
            return CheckResult(name, False,
                               'point %d %r: substitution values must be finite '
                               '(limits belong to check_limit, not to a data-point comparison)'
                               % (i, pt), {'point': i})
        try:
            va = complex(a.subs(pt).evalf())
            vb = complex(b.subs(pt).evalf())
        except Exception as e:  # noqa: BLE001
            return CheckResult(name, False, 'point %d %r: evaluation failed (%s)' % (i, pt, e))
        if not (_finite_complex(va) and _finite_complex(vb)):
            return CheckResult(name, False,
                               'point %d %r: non-finite value (pole/undefined) a=%r b=%r'
                               % (i, pt, va, vb), {'point': pt})
        err = abs(va - vb)
        scale = max(abs(va), abs(vb))
        if err > atol + rtol * scale:
            return CheckResult(name, False, 'mismatch at %r: a=%r b=%r (err=%g)' % (pt, va, vb, err),
                               {'point': pt})
        if scale > 0 and err / scale > worst:
            worst = err / scale
            worst_pt = pt
    return CheckResult(name, True, 'all %d points within tolerance; max rel err %.3g at %r'
                       % (len(pts), worst, worst_pt),
                       {'max_rel_err': worst, 'n': len(pts)})


def check_limit(expr, var, point, expected, name: str = 'limit',
                direction: Optional[str] = None) -> CheckResult:
    """Symbolic limit check.

    direction=None: at a finite interior point the limit must exist from BOTH sides and
      agree; otherwise ok=False and the one-sided values are reported (pass direction='+'
      or '-' to ask for a one-sided limit explicitly).
    direction='+' / '-': one-sided limit only.
    """
    try:
        expr = _to_sympy(expr)
        expected = _to_sympy(expected)
    except VerifyError as e:
        return CheckResult(name, False, 'parse/convert refused: %s' % e, error_type='parse_error')
    if direction is not None and direction not in ('+', '-'):
        return CheckResult(name, False, "invalid direction %r (use '+', '-' or None)" % (direction,), error_type='invalid_input')
    try:
        is_inf = bool(point == sp.oo or point == -sp.oo)
        if direction is None and not is_inf:
            left = sp.limit(expr, var, point, '-')
            right = sp.limit(expr, var, point, '+')
            if sp.simplify(left - right) != 0:
                return CheckResult(name, False,
                                   'two-sided limits differ: left=%s right=%s '
                                   '-> direction unspecified, cannot accept' % (left, right),
                                   {'left': str(left), 'right': str(right)})
            lim = right
        elif direction in ('+', '-'):
            lim = sp.limit(expr, var, point, direction)
        else:
            lim = sp.limit(expr, var, point)
    except Exception as e:  # noqa: BLE001
        return CheckResult(name, False, 'limit evaluation failed: %s' % e)
    ok = sp.simplify(lim - expected) == 0
    return CheckResult(name, bool(ok), 'limit=%s ; expected=%s' % (lim, expected))


def check_value(expr, subs: dict, expected, rtol: float = 1e-9, name: str = 'value') -> CheckResult:
    if not (math.isfinite(rtol) and rtol >= 0):
        return CheckResult(name, False, 'invalid rtol=%r' % (rtol,), error_type='invalid_input')
    try:
        expr = _to_sympy(expr)
    except VerifyError as e:
        return CheckResult(name, False, 'parse/convert refused: %s' % e, error_type='parse_error')
    if subs and not _subs_finite(subs):
        return CheckResult(name, False,
                           'substitution values must be finite (use check_limit for limits): %r' % (subs,))
    try:
        val = complex(expr.subs(subs).evalf())
        exp = complex(expected)
    except Exception as e:  # noqa: BLE001
        return CheckResult(name, False, 'evaluation failed: %s' % e)
    if not (_finite_complex(val) and _finite_complex(exp)):
        return CheckResult(name, False, 'non-finite value: value=%r expected=%r' % (val, exp))
    err = abs(val - exp)
    scale = max(abs(exp), 1e-300)
    ok = err <= rtol * scale + 1e-300
    return CheckResult(name, bool(ok), 'value=%.10g expected=%.10g rel=%.3g'
                       % (val.real if val.imag == 0 else abs(val),
                          exp.real if exp.imag == 0 else abs(exp), err / scale),
                       {'value': val, 'expected': exp})


# --------------------------------------------------------------------------- Pint helpers

def to_quantity(value: float, unit: str) -> pint.Quantity:
    try:
        return ureg.Quantity(float(value), unit)
    except Exception as e:  # noqa: BLE001
        raise VerifyError('bad unit %r: %s' % (unit, e))


def dimension(unit: str) -> str:
    try:
        return str(ureg.parse_units(unit).dimensionality)
    except Exception as e:  # noqa: BLE001
        raise VerifyError('bad unit %r: %s' % (unit, e))


def check_dimension(unit: str, expected: str, name: str = 'dimension') -> CheckResult:
    try:
        d = ureg.parse_units(unit).dimensionality
        e = ureg.parse_units(expected).dimensionality
    except Exception as exc:  # noqa: BLE001
        return CheckResult(name, False, 'unparseable unit: %s' % exc, error_type='invalid_input')
    ok = d == e
    return CheckResult(name, bool(ok), 'dimension(%s)=%s ; expected %s' % (unit, d, e))


def _is_finite_num(x) -> bool:
    try:
        return bool(math.isfinite(x))
    except Exception:  # noqa: BLE001
        return False


def _finite_rtol(rtol) -> bool:
    try:
        r = float(rtol)
    except Exception:  # noqa: BLE001
        return False
    return math.isfinite(r) and r >= 0


def quantity_equal(q1, q2, rtol: float = 1e-12) -> Tuple[bool, float]:
    """Compare two pint Quantities in base units. Returns (ok, rel_diff).

    The returned rel_diff uses max(|a|,|b|) as denominator (symmetric tolerance test).
    It is NOT a reference-based relative error; use relative_error(value, reference)
    when the denominator must be the reference value.
    Non-finite inputs or an invalid (non-finite / negative) rtol give (False, nan).
    """
    if not _finite_rtol(rtol):
        return False, float('nan')
    v1 = to_quantity(q1[0], q1[1]) if isinstance(q1, tuple) else q1
    v2 = to_quantity(q2[0], q2[1]) if isinstance(q2, tuple) else q2
    try:
        if v1.dimensionality != v2.dimensionality:
            return False, float('nan')
        a = v1.to_base_units().magnitude
        b = v2.to_base_units().magnitude
    except Exception:  # incompatible dimensions
        return False, float('nan')
    if not (_is_finite_num(a) and _is_finite_num(b)):
        return False, float('nan')
    err = abs(a - b)
    scale = max(abs(a), abs(b), 1e-300)
    return err <= rtol * scale, err / scale


def relative_error(value, reference) -> float:
    """|value - reference| / |reference| in base units (reference is the denominator).

    Accepts (value, unit) tuples or pint Quantities. Raises VerifyError on dimension
    mismatch or non-finite inputs; ZeroDivisionError if reference == 0.
    """
    v = to_quantity(value[0], value[1]) if isinstance(value, tuple) else value
    r = to_quantity(reference[0], reference[1]) if isinstance(reference, tuple) else reference
    if v.dimensionality != r.dimensionality:
        raise VerifyError('dimensions differ: %s vs %s' % (v.dimensionality, r.dimensionality))
    try:
        vv = v.to_base_units().magnitude
        rr = r.to_base_units().magnitude
    except Exception as e:  # noqa: BLE001
        raise VerifyError('cannot convert: %s' % e)
    if not (_is_finite_num(vv) and _is_finite_num(rr)):
        raise VerifyError('non-finite value in relative_error: value=%r reference=%r' % (vv, rr))
    if rr == 0:
        raise ZeroDivisionError('reference value is zero')
    return abs(vv - rr) / abs(rr)


def _finite_quantity_input(q) -> bool:
    """True if q is a Quantity with finite magnitude (or a finite plain number)."""
    from pint import Quantity as _Q
    if isinstance(q, _Q):
        return _is_finite_num(q.magnitude)
    return _is_finite_num(q)


def check_unit_equivalence(fn: Callable[[pint.Quantity], Any],
                           variants: Sequence[Tuple[float, str]] | Sequence[pint.Quantity],
                           name: str = 'unit_equivalence', rtol: float = 1e-12) -> CheckResult:
    """Evaluate fn on physically identical inputs written in different units; outputs must match.

    fn must accept a pint.Quantity and return a Quantity (or a tuple/number).
    The check is generic: it does NOT know about mg/s or kg/s.
    Requires at least TWO valid unit variants (one variant alone cannot prove equivalence),
    and finite inputs/outputs/tolerance.
    """
    if not _finite_rtol(rtol):
        return CheckResult(name, False, 'invalid rtol=%r (must be finite and >= 0)' % (rtol,),
                           error_type='invalid_input')
    variants = list(variants)
    if len(variants) < 2:
        return CheckResult(name, False,
                           'at least two unit-equivalent variants are required (got %d)' % len(variants),
                           error_type='invalid_input')
    qs = []
    for v in variants:
        q = to_quantity(v[0], v[1]) if isinstance(v, tuple) else v
        if not _finite_quantity_input(q):
            return CheckResult(name, False, 'non-finite input quantity: %r' % (q,), error_type='invalid_input')
        qs.append(q)
    # the variants must themselves be physically equivalent inputs (same dimension & value);
    # e.g. 5 m vs 5 cm is NOT a valid unit-equivalence pair (this cannot be left to the caller)
    for q in qs[1:]:
        try:
            eq_in, rel_in = _output_equal(qs[0], q, rtol)
        except Exception as e:  # noqa: BLE001
            return CheckResult(name, False, 'variants are not comparable inputs: %r vs %r (%s)' % (qs[0], q, e),
                               error_type='invalid_input')
        if not eq_in:
            return CheckResult(name, False,
                               'variants are not equivalent inputs: %r vs %r (rel %.3g) - '
                               'unit-equivalence requires physically identical inputs'
                               % (qs[0], q, rel_in), {'rel': rel_in}, error_type='invalid_input')
    outs = []
    for v, q in zip(variants, qs):
        try:
            outs.append(fn(q))
        except Exception as e:  # noqa: BLE001
            return CheckResult(name, False, 'evaluation failed for %r: %s' % (v, e), error_type='eval_error')
    try:
        base = outs[0]
        for o in outs[1:]:
            eq, rel = _output_equal(base, o, rtol)
            if not eq:
                return CheckResult(name, False, 'units-equivalent inputs gave different outputs: '
                                   '%r vs %r (rel %.3g)' % (base, o, rel), {'rel': rel}, error_type='mismatch')
        return CheckResult(name, True, 'all %d unit variants agree (%s)' % (len(outs), base))
    except Exception as e:  # noqa: BLE001
        return CheckResult(name, False, 'outputs are not comparable quantities: %s' % e, error_type='mismatch')


def _output_equal(base, o, rtol: float = 1e-12) -> Tuple[bool, float]:
    """Compare two outputs that may be pint Quantities or plain numbers (finite only)."""
    from pint import Quantity as _Q
    if not _finite_rtol(rtol):
        return False, float('nan')
    if isinstance(base, _Q) or isinstance(o, _Q):
        return quantity_equal(base, o, rtol=rtol)
    try:
        a, b = float(base), float(o)
    except Exception:
        return False, float('nan')
    if not (_is_finite_num(a) and _is_finite_num(b)):
        return False, float('nan')
    err = abs(a - b)
    scale = max(abs(a), abs(b), 1e-300)
    return err <= rtol * scale, err / scale


def check_unit_equivalence_multi(fn: Callable, variants: Sequence[Sequence],
                                 name: str = 'unit_equivalence_multi',
                                 rtol: float = 1e-12) -> CheckResult:
    """Like check_unit_equivalence but for functions of several quantities.

    variants: a list of variants; each variant is a list/tuple of (value, unit) pairs
      (or Quantity objects); fn(*quantities) -> Quantity or float.
    Requires at least TWO variants and finite inputs/outputs/tolerance.
    """
    if not _finite_rtol(rtol):
        return CheckResult(name, False, 'invalid rtol=%r (must be finite and >= 0)' % (rtol,),
                           error_type='invalid_input')
    variants = list(variants)
    if len(variants) < 2:
        return CheckResult(name, False,
                           'at least two unit-equivalent variants are required (got %d)' % len(variants),
                           error_type='invalid_input')
    qvars = []
    for v in variants:
        try:
            qs = [to_quantity(x[0], x[1]) if isinstance(x, tuple) else x for x in v]
        except Exception as e:  # noqa: BLE001
            return CheckResult(name, False, 'bad quantity in %r: %s' % (v, e), error_type='invalid_input')
        if not all(_finite_quantity_input(q) for q in qs):
            return CheckResult(name, False, 'non-finite input quantity in %r' % (v,), error_type='invalid_input')
        qvars.append(qs)
    # variants must be physically equivalent parameter by parameter
    ref = qvars[0]
    for v, qs in zip(variants[1:], qvars[1:]):
        if len(qs) != len(ref):
            return CheckResult(name, False, 'variants have different parameter counts: %r' % (v,),
                               error_type='invalid_input')
        for q0, q in zip(ref, qs):
            try:
                eq_in, rel_in = _output_equal(q0, q, rtol)
            except Exception:  # noqa: BLE001
                eq_in, rel_in = False, float('nan')
            if not eq_in:
                return CheckResult(name, False,
                                   'variants are not equivalent inputs: %r vs %r (rel %.3g) - '
                                   'unit-equivalence requires physically identical inputs'
                                   % (q0, q, rel_in), {'rel': rel_in}, error_type='invalid_input')
    outs = []
    for v, qs in zip(variants, qvars):
        try:
            outs.append(fn(*qs))
        except Exception as e:  # noqa: BLE001
            return CheckResult(name, False, 'evaluation failed for %r: %s' % (v, e), error_type='eval_error')
    base = outs[0]
    for o in outs[1:]:
        eq, rel = _output_equal(base, o, rtol)
        if not eq:
            return CheckResult(name, False,
                               'units-equivalent inputs gave different outputs: %r vs %r (rel %.3g)'
                               % (base, o, rel), {'rel': rel}, error_type='mismatch')
    return CheckResult(name, True, 'all %d unit variants agree (%s)' % (len(outs), base))


def check_formula_against_data(expr, rows, rtol: float = 1e-9, atol: float = 0.0,
                               name: str = 'formula_vs_data') -> CheckResult:
    """Compare a formula against observed data points.

    expr: sympy expression or LaTeX string.
    rows: iterable of (subs_dict, observed_value).
    ok only if there is at least one valid point AND every point is within
    atol + rtol*|observed|.  Rejects (never silently passes): empty data,
    non-finite observed value, non-finite formula value (pole/undefined), bad tolerance.
    """
    if not _valid_tolerance(rtol, atol):
        return CheckResult(name, False, 'invalid tolerance rtol=%r atol=%r' % (rtol, atol), error_type='invalid_input')
    try:
        expr = _to_sympy(expr)
    except VerifyError as e:
        return CheckResult(name, False, 'parse/convert refused: %s' % e, error_type='parse_error')
    rows = list(rows)
    if not rows:
        return CheckResult(name, False, 'no data points: cannot pass without evidence', error_type='invalid_input')
    worst = 0.0
    worst_i = None
    for i, (subs, obs) in enumerate(rows):
        if not _subs_finite(subs):
            return CheckResult(name, False,
                               'row %d: substitution values must be finite '
                               '(limits belong to check_limit, not to a data-point comparison): %r'
                               % (i, subs), {'row': i})
        try:
            o = complex(obs)
        except Exception as e:  # noqa: BLE001
            return CheckResult(name, False, 'row %d: observed value is not numeric (%r: %s)' % (i, obs, e))
        if not _finite_complex(o):
            return CheckResult(name, False, 'row %d: observed value is not finite (%r)' % (i, obs),
                               {'row': i})
        try:
            val = complex(expr.subs(subs).evalf())
        except Exception as e:  # noqa: BLE001
            return CheckResult(name, False, 'row %d: evaluation failed: %s' % (i, e), {'row': i})
        if not _finite_complex(val):
            return CheckResult(name, False,
                               'row %d: formula value is not finite at %r (undefined/pole): %r'
                               % (i, subs, val), {'row': i})
        err = abs(val - o)
        if err > atol + rtol * max(abs(o), 1e-300):
            return CheckResult(name, False, 'mismatch at row %d: formula=%s observed=%s (abs err %.3g)'
                               % (i, val, o, err), {'row': i})
        if abs(o) > 0:
            rel = err / abs(o)
            if rel > worst:
                worst = rel
                worst_i = i
    return CheckResult(name, True, 'all %d points within tolerance; max rel err %.3g (row %s)'
                       % (len(rows), worst, worst_i), {'n': len(rows), 'max_rel_err': worst})


def check_regular_point(expr, var, point, name: str = 'regular_point',
                        direction: Optional[str] = None) -> CheckResult:
    """Is `expr` finite/regular when var -> point?

    * direct substitution finite -> ok=True with the value.  NOTE: this only means the
      function VALUE at that point is finite; it does NOT imply continuity (a jump point
      can be defined).  Continuity / removable singularity must be checked with
      check_limit (two-sided by default).
    * nan/zoo/oo at the point   -> ok=False; the limit is inspected:
        - direction=None at a finite interior point: both one-sided limits are computed;
          only if they exist and agree is a finite limit reported (data['limit']);
          if left != right -> detail says the one-sided limits differ (no two-sided limit).
        - direction='+'/'-': one-sided limit only.
    """
    try:
        expr = _to_sympy(expr)
    except VerifyError as e:
        return CheckResult(name, False, 'parse/convert refused: %s' % e, error_type='parse_error')
    try:
        raw = expr.subs({var: point})
        val = sp.N(raw)
        finite = bool(getattr(val, 'is_finite', False))
    except Exception:  # noqa: BLE001
        val = None
        finite = False
    if finite:
        return CheckResult(name, True, 'regular at %s=%s: value=%s' % (var, point, val))
    if direction is not None and direction not in ('+', '-'):
        return CheckResult(name, False, "invalid direction %r" % (direction,), error_type='invalid_input')
    try:
        is_inf = bool(point == sp.oo or point == -sp.oo)
        if direction is None and not is_inf:
            left = sp.limit(expr, var, point, '-')
            right = sp.limit(expr, var, point, '+')
            if sp.simplify(left - right) != 0:
                return CheckResult(name, False,
                                   'not regular at %s=%s (value=%s); one-sided limits differ: '
                                   'left=%s right=%s -> no two-sided limit, no automatic extension'
                                   % (var, point, val, left, right),
                                   {'left': str(left), 'right': str(right)})
            lim = right
        elif direction in ('+', '-'):
            lim = sp.limit(expr, var, point, direction)
        else:
            lim = sp.limit(expr, var, point)
        finite_lim = bool(getattr(sp.N(lim), 'is_finite', False))
        if finite_lim:
            return CheckResult(name, False,
                               'not regular at %s=%s (value=%s); %s limit=%s (finite) - '
                               'limit extension available'
                               % (var, point, val, 'one-sided' if direction else 'two-sided', lim),
                               {'limit': str(lim)})
        return CheckResult(name, False,
                           'not regular at %s=%s (value=%s); limit=%s is not finite'
                           % (var, point, val, lim), {'limit': str(lim)})
    except Exception as e:  # noqa: BLE001
        return CheckResult(name, False, 'not regular at %s=%s; limit failed: %s' % (var, point, e))


def log_ratio(a: float, b: float) -> float:
    """Numerically stable ln(a/b) for positive a,b (uses log1p when a is close to b).

    Example: a=25.000000001, b=25 -> accurate to ~1e-15; math.log(a)-math.log(b) loses
    ~5e-10 absolute accuracy there.
    """
    a = float(a)
    b = float(b)
    if not (a > 0 and b > 0):
        raise ValueError('log_ratio requires positive a, b')
    if a == b:
        return 0.0
    d = (a - b) / b
    if abs(d) < 0.5:
        return math.log1p(d)
    return math.log(a / b)
