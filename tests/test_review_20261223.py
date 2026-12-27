# -*- coding: utf-8 -*-
"""Regression tests: false-passing cases, two-sided limits, overbar symbols, duplicate labels."""
import math
from pathlib import Path

import pytest
import sympy as sp

from fxverify import verify as v
from fxverify.mathml import equation_records_from_html, duplicate_labels
from fxverify.verify import (relative_error, quantity_equal, check_limit,
                             check_regular_point, check_identity, check_formula_against_data,
                             check_points_equal)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def test_review_snippet_only_valid_passes():
    x = sp.Symbol('x', real=True)
    assert v.check_formula_against_data(x ** 2, [({x: 3}, 9)]).ok is True
    assert v.check_formula_against_data(x ** 2, [({x: 3}, 8)]).ok is False
    assert v.check_formula_against_data(x ** 2, []).ok is False
    assert v.check_formula_against_data(x ** 2, [({x: 3}, math.nan)]).ok is False
    assert v.check_formula_against_data(sp.sin(x) / x, [({x: 0}, 17)]).ok is False
    assert v.check_points_equal(1 / x, x, [{x: 0}]).ok is False
    assert v.check_identity(r'\bar{q}', 'q').ok is False
    assert v.check_limit(sp.Abs(x) / x, x, 0, 1).ok is False


def test_no_data_empty_and_invalid_tolerance_rejected():
    x = sp.Symbol('x', real=True)
    r = check_formula_against_data(x ** 2, [])
    assert not r.ok and 'no data' in r.detail.lower()
    assert not check_formula_against_data(x ** 2, [({x: 3}, 9)], rtol=-1).ok
    assert not check_formula_against_data(x ** 2, [({x: 3}, 9)], rtol=0, atol=0).ok
    assert not check_points_equal(x, x, []).ok
    assert not check_points_equal(x, x, [{x: 1}], rtol=-1).ok


def test_nan_observed_and_undefined_value_have_reasons():
    x = sp.Symbol('x', real=True)
    r1 = check_formula_against_data(x ** 2, [({x: 3}, math.nan)])
    assert not r1.ok and 'not finite' in r1.detail
    r2 = check_formula_against_data(sp.sin(x) / x, [({x: 0}, 17)])
    assert not r2.ok and ('not finite' in r2.detail)
    r3 = check_points_equal(1 / x, x, [{x: 0}])
    assert not r3.ok and 'non-finite' in r3.detail


def test_bar_symbol_is_distinct_not_stripped():
    r = check_identity(r'\bar{q}', 'q')
    assert not r.ok
    a = v.latex_to_sympy(r'\bar{q}')
    b = v.latex_to_sympy('q')
    assert a != b
    # and a bar formula can still be parsed into a distinct symbol
    c = v.latex_to_sympy(r'\bar{\sigma} + 1')
    assert c.free_symbols


def test_limit_two_sided_default_and_direction():
    x = sp.Symbol('x', real=True)
    r = check_limit(sp.Abs(x) / x, x, 0, 1)
    assert not r.ok and 'two-sided' in r.detail and 'left=-1' in r.detail and 'right=1' in r.detail
    assert check_limit(sp.Abs(x) / x, x, 0, 1, direction='+').ok
    assert check_limit(sp.Abs(x) / x, x, 0, -1, direction='-').ok
    assert not check_limit(sp.Abs(x) / x, x, 0, -1, direction='+').ok
    assert not check_limit(x, x, 0, 0, direction='bogus').ok
    # smooth function: two-sided agrees
    assert check_limit(x ** 2, x, 0, 0).ok


def test_regular_point_different_sides_no_extension():
    x = sp.Symbol('x', real=True)
    r = check_regular_point(sp.Abs(x) / x, x, 0)
    assert not r.ok
    assert 'one-sided limits differ' in r.detail
    assert 'limit' not in (r.data or {})
    # a true removable 0/0 offers the two-sided limit
    y = sp.Symbol('y', positive=True)
    z = sp.Symbol('z', positive=True)
    r2 = check_regular_point((y - z) / sp.log(y / z), y, z)
    assert not r2.ok and r2.data.get('limit') == 'z'


def test_relative_error_uses_reference_denominator():
    e = relative_error((1.01, 'm'), (1.0, 'm'))
    assert abs(e - 0.01) < 1e-12
    ok, rel_sym = quantity_equal((1.01, 'm'), (1.0, 'm'))
    assert abs(rel_sym - abs(1.01 - 1.0) / 1.01) < 1e-12   # max denominator (symmetric) != reference
    assert abs(e - rel_sym) > 1e-5
    with pytest.raises(Exception):
        relative_error((1.0, 'm'), (1.0, 's'))
    with pytest.raises(ZeroDivisionError):
        relative_error((1.0, 'm'), (0.0, 'm'))


def _dup_html():
    return ('<html><body>'
            '<div id="FD1-j"><math><mi>a</mi></math><label>(7)</label></div>'
            '<div id="FD2-j"><math><mi>b</mi></math><label>(7)</label></div>'
            '<div id="FD3-j"><math><mi>c</mi></math><label>(8)</label></div>'
            '</body></html>')


def test_duplicate_visible_label_warns(capsys=None):
    recs = equation_records_from_html(_dup_html())
    warns = [w for r in recs if r['visible_label'] == '7' for w in r['warnings']]
    assert any('duplicate visible_label' in w for w in warns)
    assert duplicate_labels(recs) == {'7': 2}
    assert all('duplicate' not in ' '.join(r['warnings']) for r in recs if r['visible_label'] == '8')
