# -*- coding: utf-8 -*-
"""Strict parsing regressions: incomplete / malformed LaTeX must be rejected, not silently
parsed on a valid prefix (e.g. 'x+' must not equal 'x' with residual 0).

Also covers unit-equivalence preconditions: variants must be physically equivalent inputs,
and plain numeric return values are compared like Quantities.
"""
import pytest
import sympy as sp

from fxverify.mathml import equation_records_from_html
from fxverify.verify import (
    check_formula_against_data, check_identity, check_limit, check_points_equal, check_value,
    check_unit_equivalence, check_unit_equivalence_multi,
)


@pytest.mark.parametrize("bad, prefix", [
    ("x+", "x"),
    ("P_0^2-", "P_0^2"),
    (r"\frac{x}{y}+", r"\frac{x}{y}"),
    ("x)", "x"),
    ("x/", "x"),
])
def test_reject_incomplete_input(bad, prefix):
    result = check_identity(bad, prefix)
    assert not result.ok, (bad, result.detail)
    assert result.detail.strip()
    assert result.error_type == 'parse_error'
    assert bad[:8] in result.detail   # the original input is kept in the reason


@pytest.mark.parametrize("a, b, expected", [
    ("x+1", "x", False),
    (r"\bar{q}", "q", False),
    ("x+0", "x", True),
    ("P^2-P_0^2", "(P-P_0)(P+P_0)", True),
    (r"\frac{2x}{4}", r"\frac{x}{2}", True),
])
def test_complete_input_controls(a, b, expected):
    result = check_identity(a, b)
    assert result.ok is expected, result.detail


x = sp.Symbol("x")


@pytest.mark.parametrize("check,args", [
    (check_value, ("x+", {x: 2}, 2)),
    (check_formula_against_data, ("x+", [({x: 2}, 2), ({x: 4}, 4)])),
    (check_limit, ("x+", x, 0, 0)),
    (check_points_equal, ("x+", "x", [{x: 1}, {x: 2}])),
])
def test_incomplete_input_downstream(check, args):
    result = check(*args)
    assert not result.ok, (check.__name__, result.detail)
    assert result.error_type == 'parse_error'


def test_extraction_to_verification():
    html = '<div id="FD17-fixture"><label>(6b)</label><math><mi>x</mi><mo>+</mo></math></div>'
    rec, = equation_records_from_html(html)
    assert rec["visible_label"] == "6b"
    result = check_identity(rec["latex"], "x")
    assert not result.ok, (rec["latex"], rec["warnings"], result.detail)


# ---------------------------------------------------------------- unit equivalence preconditions

def test_unit_equivalence_plain_number_output():
    """A correct function returning plain floats (not Quantities) must still pass."""
    r = check_unit_equivalence(lambda q: q.to('m').magnitude, [(5, 'm'), (500, 'cm')])
    assert r.ok is True, r.detail


def test_unit_equivalence_wrong_unit_ignoring_impl_is_caught():
    """An implementation that ignores the unit must fail on physically equivalent variants."""
    r = check_unit_equivalence(lambda q: q.magnitude, [(5, 'm'), (500, 'cm')])
    assert not r.ok and r.error_type == 'mismatch'


def test_unit_equivalence_rejects_non_equivalent_variants():
    """5 m vs 5 cm is not a valid unit-equivalence pair: rejected before comparing outputs."""
    r = check_unit_equivalence(lambda q: q.to('m').magnitude, [(5, 'm'), (5, 'cm')])
    assert not r.ok and r.error_type == 'invalid_input'
    assert 'not equivalent inputs' in r.detail
    # a wrong implementation that ignores units would otherwise "pass" on that bad pair
    r2 = check_unit_equivalence(lambda q: q.magnitude, [(5, 'm'), (5, 'cm')])
    assert not r2.ok and r2.error_type == 'invalid_input'


def test_unit_equivalence_multi_rejects_non_equivalent_variants():
    fn = lambda a, b: a / b  # noqa: E731
    ok = check_unit_equivalence_multi(fn, [[(400.0, 'kPa'), (100.0, 'kPa')],
                                           [(4e5, 'Pa'), (1e5, 'Pa')]])
    assert ok.ok is True, ok.detail
    bad = check_unit_equivalence_multi(fn, [[(400.0, 'kPa'), (100.0, 'kPa')],
                                            [(4e5, 'Pa'), (1e6, 'Pa')]])
    assert not bad.ok and bad.error_type == 'invalid_input'
