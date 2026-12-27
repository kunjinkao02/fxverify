# -*- coding: utf-8 -*-
"""fxverify MCP server (stdio), server name "fx".

MCP wrapper around the fxverify package in this repository:
  extraction    extract_html, pdf_page, pdf_images
  verification  check_identity, check_dimension, check_value, check_limit,
                check_regular_point, check_points_equal, check_formula_against_data,
                check_unit_equivalence, check_unit_equivalence_multi
  cards         validate_card
  selfcheck     selfcheck
Register it in an MCP client config (stdio) as server "fx" -> tools mcp__fx__*.

SECURITY / INPUT BOUNDARY (trusted input only):
  - LaTeX strings are parsed by SymPy parse_latex (strict=True);
  - syntax='sympy' goes through sympy.sympify, and check_unit_equivalence* evaluate a short
    Python expression string with restricted builtins (eval);
  - neither is a sandbox: use these tools on your own formulas / local trusted files only,
    never feed untrusted text (e.g. scraped web pages) directly into expression arguments.
"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import sympy as sp  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402

from fxverify import verify as V  # noqa: E402
from fxverify import records as R  # noqa: E402
from fxverify import pdfpage as P  # noqa: E402
from fxverify.mathml import equation_records_from_html, duplicate_labels, count_math_elements  # noqa: E402

mcp = FastMCP('fx')


def _j(obj):
    return json.dumps(obj, ensure_ascii=False, default=str)


def _res(r):
    """CheckResult -> one-line JSON string."""
    return _j(r.as_dict())


def _norm(name):
    return str(name).replace('{', '').replace('}', '').replace(' ', '')


def _sym(expr, name):
    """Find the symbol in expr whose normalized name matches `name` (P_0 == P_{0})."""
    for s in getattr(expr, 'free_symbols', ()):
        if _norm(s.name) == _norm(name):
            return s
    return sp.Symbol(str(name))


def _parse(s, syntax='latex'):
    """String -> sympy. syntax='latex' (default, via fxverify.latex_to_sympy) or 'sympy'."""
    if isinstance(s, sp.Basic):
        return s
    if isinstance(s, (int, float)):
        return sp.sympify(s)
    if syntax == 'sympy':
        return sp.sympify(str(s))
    return V.latex_to_sympy(str(s).strip())


def _point_or_expr(expr, v):
    """Numeric value / 'oo' / matching symbol in expr / sympy expression string."""
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip()
    low = s.lower()
    if low in ('oo', 'inf', '+inf', '+oo'):
        return sp.oo
    if low in ('-oo', '-inf'):
        return -sp.oo
    for sym in getattr(expr, 'free_symbols', ()):
        if _norm(sym.name) == _norm(s):
            return sym
    try:
        return float(s)
    except ValueError:
        return sp.sympify(s)


def _subs(exprs, subs):
    """User subs dict {"P_0": 101325.0} -> sympy subs dict matched against `exprs`' symbols."""
    out = {}
    for k, v in (subs or {}).items():
        tgt = None
        for e in exprs:
            for s in getattr(e, 'free_symbols', ()):
                if _norm(s.name) == _norm(k):
                    tgt = s
                    break
            if tgt is not None:
                break
        out[tgt if tgt is not None else sp.Symbol(str(k))] = float(v)
    return out


_UNIT_FUNCS = {'sqrt': lambda x: x ** 0.5, 'log': math.log, 'log10': math.log10,
               'exp': math.exp, 'pi': math.pi, 'abs': abs, 'sin': math.sin, 'cos': math.cos}


def _make_fn(expr, names=('q',)):
    code = compile(str(expr), '<fx_unit_expr>', 'eval')

    def fn(*qs):
        env = dict(_UNIT_FUNCS)
        for nm, q in zip(names, qs):
            env[nm] = q
        return eval(code, {'__builtins__': {}}, env)  # noqa: S307

    return fn


# --------------------------------------------------------------------------- extraction

@mcp.tool()
def extract_html(html_path: str, labels: str = '', out: str = '') -> str:
    """从出版社 HTML 的 MathML 提取公式 → LaTeX（按读者可见 <label> 式号，绝不从 FD id 推断）。
    labels: 逗号分隔可见式号，如 "28,32,33"（空=全部）。out: 可选，写完整记录 JSON 的路径。
    返回 JSON {count, duplicates, records:[{visible_label, latex, warnings}]}；warnings 必须当回事。"""
    try:
        html = Path(html_path).read_text(encoding='utf-8', errors='replace')
    except OSError as e:
        return _j({'error': 'cannot read: %s' % e})
    recs = equation_records_from_html(html)
    n_math = count_math_elements(html)
    if labels.strip():
        wanted = {x.strip() for x in labels.split(',') if x.strip()}
        recs = [r for r in recs if str(r.get('visible_label')) in wanted]
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(recs, ensure_ascii=False, indent=2), encoding='utf-8')
    result = {'count': len(recs), 'math_elements': n_math, 'duplicates': duplicate_labels(recs),
              'records': [{'visible_label': r.get('visible_label'), 'latex': r.get('latex'),
                           'warnings': r.get('warnings') or []} for r in recs]}
    if n_math and len(recs) == 0:
        result['note'] = ('%d <math> element(s) found but no labeled equation was extracted - '
                          'check the page structure' % n_math)
    return _j(result)


def _pdf_math_fonts(pdf_path, page):
    """Fonts on the page that indicate TeX/CM math typesetting without a usable Unicode mapping
    (text-layer formulas from such pages extract garbled: sigma->s, eps->1, =->1/4 ...)."""
    try:
        import fitz
        doc = fitz.open(pdf_path)
        pg = doc[int(page) - 1]
        sus = []
        for f in pg.get_fonts():
            base = str(f[3] or '')
            if any(k in base for k in ('TeX_CM', 'Greek_', 'CMSY', 'CMMI', 'CMEX')):
                sus.append(base)
        return sorted(set(sus))
    except Exception:  # noqa: BLE001
        return []


@mcp.tool()
def pdf_page(pdf_path: str, page: int, out_png: str, dpi: int = 300, bbox: str = '') -> str:
    """PDF 原页渲染/裁剪为 PNG（记录 dpi、sha256、页码）。page 从 1 起；bbox: "x0,y0,x1,y1"（pt）。
    若该页含 TeX 数学字体（TeX_CM_*/Greek_*），返回 text_layer_warning + math_fonts：
    该页 text layer 的公式是乱码（σ→s、ε→1、=→¼）——公式必须从本渲染图读，禁止抄 get_text 串。"""
    b = [float(x) for x in bbox.split(',')] if bbox.strip() else None
    try:
        meta = P.render_page(pdf_path, int(page), out_png, dpi=int(dpi), bbox=b)
    except Exception as e:  # noqa: BLE001
        return _j({'ok': False, 'error': repr(e)[:300]})
    mf = _pdf_math_fonts(pdf_path, page)
    if mf:
        meta['math_fonts'] = mf
        meta['text_layer_warning'] = ('text layer has TeX math fonts (%s): formulas extract garbled '
                                      '(sigma->s, eps->1, =->1/4); read formulas from THIS rendered image, '
                                      'never copy get_text math strings' % ', '.join(mf[:4]))
    return _j(meta)


@mcp.tool()
def pdf_images(pdf_path: str, page: int, outdir: str) -> str:
    """导出 PDF 某页的内嵌原图（page 从 1 起）→ 返回文件信息 JSON 列表。"""
    try:
        infos = P.extract_embedded_images(pdf_path, int(page), outdir)
    except Exception as e:  # noqa: BLE001
        return _j({'ok': False, 'error': repr(e)[:300]})
    return _j(infos)


# --------------------------------------------------------------------------- verification

@mcp.tool()
def check_identity(a: str, b: str, syntax: str = 'latex', name: str = 'identity') -> str:
    """符号等价检查：simplify(a-b)==0？a,b 默认按 LaTeX 解析（syntax='sympy' 则按 sympy 语法）。
    返回 JSON {name, ok, detail, data}；解析失败 ok=false 并写明原因（不静默通过）。"""
    try:
        ea, eb = _parse(a, syntax), _parse(b, syntax)
    except Exception as e:  # noqa: BLE001
        return _j({'name': name, 'ok': False, 'detail': 'parse/convert refused: %s' % e})
    return _res(V.check_identity(ea, eb, name))


@mcp.tool()
def check_dimension(unit: str, expected: str, name: str = 'dimension') -> str:
    """量纲检查（Pint）：unit 与 expected 量纲是否相同，如 "kg*m^2/s^2" vs "J"。"""
    return _res(V.check_dimension(unit, expected, name))


@mcp.tool()
def check_value(expr: str, subs: dict, expected: float, rtol: float = 1e-9,
                syntax: str = 'latex', name: str = 'value') -> str:
    """数值代回：expr 在 subs（{"P": 101325.0, "P_0": 101325.0}）处求值 ≈ expected？
    expr 默认 LaTeX；subs 的键按归一符号名匹配（P_0 与 P_{0} 同）。"""
    try:
        e = _parse(expr, syntax)
        s = _subs([e], subs)
    except Exception as ex:  # noqa: BLE001
        return _j({'name': name, 'ok': False, 'detail': 'parse/convert refused: %s' % ex})
    return _res(V.check_value(e, s, expected, rtol=rtol, name=name))


@mcp.tool()
def check_limit(expr: str, var: str, point, expected, direction: str = '',
                syntax: str = 'latex', name: str = 'limit') -> str:
    """极限检查：limit(expr, var → point) == expected？point/expected 可为数、"oo"、或 expr 里的符号。
    direction 空=内点须双侧一致；'+'/'-' 单侧。"""
    try:
        e = _parse(expr, syntax)
        v = _sym(e, var)
        p = _point_or_expr(e, point)
        ex = _point_or_expr(e, expected)
    except Exception as err:  # noqa: BLE001
        return _j({'name': name, 'ok': False, 'detail': 'parse/convert refused: %s' % err})
    d = direction.strip() or None
    return _res(V.check_limit(e, v, p, ex, name=name, direction=d))


@mcp.tool()
def check_regular_point(expr: str, var: str, point, direction: str = '',
                        syntax: str = 'latex', name: str = 'regular_point') -> str:
    """点是否正则（直接代入有限）。nan/zoo 时 ok=False 并报双侧/单侧极限是否有有限极限。"""
    try:
        e = _parse(expr, syntax)
        v = _sym(e, var)
        p = _point_or_expr(e, point)
    except Exception as err:  # noqa: BLE001
        return _j({'name': name, 'ok': False, 'detail': 'parse/convert refused: %s' % err})
    d = direction.strip() or None
    return _res(V.check_regular_point(e, v, p, name=name, direction=d))


@mcp.tool()
def check_points_equal(a: str, b: str, points: list, rtol: float = 1e-9, atol: float = 0.0,
                       syntax: str = 'latex', name: str = 'points') -> str:
    """在若干数值点代回比较两个表达式：points=[{"x": 2.0}, ...]（空表必 False，不静默通过）。"""
    try:
        ea, eb = _parse(a, syntax), _parse(b, syntax)
        pts = [_subs([ea, eb], pt) for pt in points]
    except Exception as err:  # noqa: BLE001
        return _j({'name': name, 'ok': False, 'detail': 'parse/convert refused: %s' % err})
    return _res(V.check_points_equal(ea, eb, pts, rtol=rtol, atol=atol, name=name))


@mcp.tool()
def check_formula_against_data(expr: str, rows: list, rtol: float = 1e-9, atol: float = 0.0,
                               syntax: str = 'latex', name: str = 'formula_vs_data') -> str:
    """公式对数据：rows=[{"subs": {"x": 2.0}, "observed": 4.0}, ...] 或 [[{...}, observed], ...]。
    空表 / 非有限 / 极点 → ok=False。"""
    try:
        e = _parse(expr, syntax)
    except Exception as err:  # noqa: BLE001
        return _j({'name': name, 'ok': False, 'detail': 'parse/convert refused: %s' % err})
    out = []
    for r in rows or []:
        if isinstance(r, dict) and 'subs' in r:
            sub, obs = r.get('subs') or {}, r.get('observed')
        elif isinstance(r, (list, tuple)) and len(r) == 2:
            sub, obs = r[0], r[1]
        else:
            return _j({'name': name, 'ok': False, 'detail': 'bad row %r' % (r,)})
        try:
            out.append((_subs([e], sub), float(obs)))
        except Exception as err:  # noqa: BLE001
            return _j({'name': name, 'ok': False, 'detail': 'bad row %r: %s' % (r, err)})
    return _res(V.check_formula_against_data(e, out, rtol=rtol, atol=atol, name=name))


@mcp.tool()
def check_unit_equivalence(expr: str, variants: list, rtol: float = 1e-12, name: str = 'unit_equivalence') -> str:
    """单位等价测试：expr 是 Python 表达式（变量 q 为 pint Quantity，如 "1.4037e-10 * q"），
    variants=[[value, unit], ...] ≥2 组物理等价输入（如 [[2.1,'mg/s'],[2.1e-6,'kg/s']]），输出须一致。
    变体自身须物理等价（不等价 → error_type=invalid_input）。
    ⚠ expr 用 eval（builtins 受限）求值——只接受可信的本地表达式，勿传外部不可信文本。"""
    try:
        fn = _make_fn(expr)
        vs = []
        for v in variants or []:
            if isinstance(v, (list, tuple)) and len(v) == 2:
                vs.append((float(v[0]), str(v[1])))
            else:
                vs.append(v)
    except Exception as err:  # noqa: BLE001
        return _j({'name': name, 'ok': False, 'detail': 'bad expr/variants: %s' % err})
    return _res(V.check_unit_equivalence(fn, vs, name=name, rtol=rtol))


@mcp.tool()
def check_unit_equivalence_multi(expr: str, variants: list, rtol: float = 1e-12,
                                 name: str = 'unit_equivalence_multi') -> str:
    """多输入单位等价：expr 用 q1..qN（如 "q1 / q2"）；variants=[[[v1,u1],[v2,u2]], [...]] ≥2 组。
    变体须逐参数物理等价（否则 error_type=invalid_input）。
    ⚠ expr 用 eval（builtins 受限）求值——只接受可信的本地表达式，勿传外部不可信文本。"""
    try:
        variants = list(variants or [])
        if not variants or not isinstance(variants[0], (list, tuple)):
            return _j({'name': name, 'ok': False, 'detail': 'variants must be a list of variants'})
        k = len(variants[0])
        fn = _make_fn(expr, ['q%d' % (i + 1) for i in range(k)])
        vs = [[(float(x[0]), str(x[1])) for x in v] for v in variants]
    except Exception as err:  # noqa: BLE001
        return _j({'name': name, 'ok': False, 'detail': 'bad expr/variants: %s' % err})
    return _res(V.check_unit_equivalence_multi(fn, vs, name=name, rtol=rtol))


# --------------------------------------------------------------------------- cards / selfcheck

@mcp.tool()
def validate_card(card_path: str) -> str:
    """校验公式卡 JSON（schema：visible_label/source/original/variables/upstream/variants/revisions）。
    返回 JSON {ok, errors:[...]}；errors 非空即不合规。"""
    try:
        card = R.load_card(card_path)
        errs = R.validate_card(card)
    except Exception as e:  # noqa: BLE001
        return _j({'ok': False, 'errors': ['cannot load/validate: %s' % e]})
    return _j({'ok': not errs, 'errors': list(errs)})


@mcp.tool()
def selfcheck() -> str:
    """工具箱环境自检（sympy/pint/LaTeX 解析/单位等价各一项）。返回 JSON {ok, checks}。"""
    x = sp.Symbol('x', positive=True)
    r1 = V.check_identity(x ** 2 - 1, (x - 1) * (x + 1), 'identity')
    r2 = V.check_dimension('kg * m^2 / s^2', 'J', 'dimension')
    r3 = V.check_unit_equivalence(lambda q: (q * V.to_quantity(1, 'm^2*s/kg')).to('m^2'),
                                  [(2.1, 'mg/s'), (2.1e-6, 'kg/s')], 'unit_equiv')
    ok = r1.ok and r2.ok and r3.ok
    return _j({'ok': bool(ok), 'checks': [r.as_dict() for r in (r1, r2, r3)]})


if __name__ == '__main__':
    mcp.run()
