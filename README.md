# fxverify · research formula extraction & verification toolbox

> **AI 声明 / AI disclosure**：本账号（`kunjinkao02`）下的全部内容——包括本仓库的代码、测试、文档、提交记录——均由 AI 生成与维护。
> All content under this account (code, tests, docs, commits in this and other repositories) is produced and maintained by AI.

`fxverify` — a small toolkit for the “paper formula → formula card → verification → regression test” loop:
extract MathML formulas from publisher HTML into LaTeX, build formula cards, and check identities / limits /
values / dimensions / unit conversions with SymPy + Pint.

> Principle: the tool does **extraction, computation, checking and alerting**; research assumptions and physical
> meaning are left to the researcher. When input cannot be parsed reliably or is ambiguous it **reports the problem
> explicitly** instead of guessing. Two computations of the same expression are not independent verification.

---

## 1 Install

Tested on Windows 11 / Python 3.13 (pint 0.26 needs Python >= 3.12; CI runs Linux, Python 3.12 and 3.13).

```bash
python -m pip install -e .            # core (sympy, pint, antlr4, pymupdf, bs4, lxml, numpy)
python -m pip install -e ".[mcp]"     # optional: MCP server wrapper (requires the `mcp` package)
python -m pip install -e ".[test]"    # optional: pytest
```

| package | version (tested) | purpose |
|---|---|---|
| sympy | 1.14 | symbolic equivalence / limits / numeric substitution |
| pint | 0.26 | dimension checks, unit conversion, unit-equivalence tests |
| antlr4-python3-runtime | 4.11 | required by `sympy.parsing.latex.parse_latex` |
| pymupdf (fitz) | 1.27 | PDF page rendering / cropping / embedded images |
| beautifulsoup4, lxml | 4.15 / 6.1 | HTML MathML parsing |
| numpy | 2.4 | numerics |
| pytest | 9.2 | tests |

## 2 Quick start

```bash
python -m fxverify.cli selfcheck     # environment self-check (sympy / pint / latex parse / unit equiv)
python -m pytest -q                  # test suite
python examples/run_example.py       # full runnable example -> writes examples/report.md
```

## 3 Layout

```
fxverify/
  mathml.py     HTML MathML → LaTeX; uses the reader-visible <label> as the equation number; unknown tags → warnings
  pdfpage.py    PDF page rendering / bbox crop / embedded images (records dpi, sha256, page number)
  records.py    formula-card schema + validate_card (variables / units / variants / revisions)
  verify.py     SymPy + Pint checks: equivalence, limits, point substitution, dimensions, unit equivalence
  report.py     Markdown / JSON report helpers
  cli.py        extract-html / pdf-page / pdf-images / selfcheck
fx_mcp.py       optional MCP (stdio) wrapper — server name "fx"
examples/       runnable end-to-end example: sample.html -> extraction -> card -> checks -> report.md
tests/          pytest regression suite
```

## 4 Usage

### 4.1 Extract equations from HTML (MathML → LaTeX)

```bash
python -m fxverify.cli extract-html paper.html --out eqs.json
python -m fxverify.cli extract-html paper.html --out eqs.json --labels 28,32,33
```

- Supported layouts: (1) MDPI-style containers whose `id` starts with `FD<digits>` and that hold a `<math>` and a
  reader-visible `<label>`; (2) generic pages where a `<math>` has an ancestor (within 3 levels) that also
  contains a `<label>`.
- The equation number comes from the visible `<label>` text — **never** from internal element ids.
- Subscripts, superscripts, primes, fractions, radicals, `\bar{}` and bracket nesting are preserved.
- Anything the converter cannot handle reliably is collected in `warnings`; the caller must look at them.
- If the page has `<math>` elements but no labeled equation was extracted, the CLI prints a `WARNING` and
  `count_math_elements(html)` / the MCP result's `math_elements` field show how many `<math>` were present.
- PDF only: `python -m fxverify.cli pdf-page paper.pdf 15 out/p15.png --dpi 300 [--bbox x0,y0,x1,y1]` and `pdf-images`
  export embedded images. Output carries sha256, page number and dpi for provenance.
- PDF text-layer caveat: if a page uses TeX math fonts (e.g. `TeX_CM_*`, `Greek_*`) the text layer extracts
  garbled symbols — read formulas from the rendered page image instead.

### 4.2 Formula cards (`records.py`)

A card is a JSON record: `visible_label`, `source.anchor`, `original.{mathml,latex}`, `normalized`,
`variables[]` (symbol / meaning / unit / kind / definition), `upstream[]`, `variants[]`, `revisions[]`, `status`.
`validate_card(card)` checks required fields, that units parse with Pint, that primed symbols are defined, and that
same-name-different-meaning variables are registered in `variants`.

### 4.3 Verification (`verify.py`)

```python
import sympy as sp
from fxverify.verify import (check_identity, check_limit, check_value, check_points_equal,
                             check_dimension, check_unit_equivalence, check_unit_equivalence_multi,
                             check_formula_against_data, check_regular_point,
                             quantity_equal, relative_error, log_ratio, ureg)

P, P0 = sp.symbols('P P0', positive=True)
expr = P0**2 * ((P/P0)**2 - 1)
check_identity(expr, (P - P0) * (P + P0))            # symbolic equivalence (simplify(a-b)==0)
check_limit(expr, P, P0, 0)                           # physical limit: expression → 0 at P=P0
check_value(expr, {P: 2.0, P0: 1.0}, 3.0)             # numeric substitution (finite numbers)
check_points_equal(expr, (P - P0) * (P + P0),
                   [{P: 101325.0, P0: 101325.0}, {P: 202650.0, P0: 101325.0}])
check_dimension('kg * m^2 / s^2', 'J')                # Pint dimension check

# unit-equivalence: the same physical input written in different units must give the same output
def K(q):
    return (1.4037e-10 * ureg.Quantity(1, 'm^2*s/kg') * q).to('m^2')
check_unit_equivalence(K, [(2.1, 'mg/s'), (2.1e-6, 'kg/s')])

check_unit_equivalence_multi(lambda a, b: a / b,
                             [[(400.0, 'kPa'), (100.0, 'kPa')], [(4e5, 'Pa'), (1e5, 'Pa')]])
check_formula_against_data(P ** 2, [({P: 2.0}, 4.0), ({P: 3.0}, 9.0)])   # formula vs observed data
check_regular_point(sp.sin(P) / P, P, 0)              # finite at point? else report the limit
```

Notes:

- `check_*` returns a `CheckResult` (`name, ok, detail, data, error_type`; `as_dict()` gives JSON).
  `error_type` separates **refused input** from **checked and failed**: `'parse_error'` (LaTeX/SymPy could not
  parse the input), `'invalid_input'` (bad tolerance / direction / non-equivalent unit variants / empty data),
  `'eval_error'`, `'mismatch'`, or `''`. `ok=False` always carries a non-empty `detail` with the offending input.
- LaTeX strings are parsed with `parse_latex(..., strict=True)`: **incomplete or malformed LaTeX is refused**
  (`parse_error`) instead of silently parsing only a valid prefix (e.g. `'x+'` must not equal `'x'`).
  An equation `lhs = rhs` is verified in residual form `lhs - rhs`.
- `check_limit` at an interior point is **two-sided** by default: if left ≠ right limits the check fails.
  Use `direction='+'` / `'-'` for one-sided limits.
- `check_formula_against_data` rejects empty data, non-finite values, undefined points and poles.
- `check_identity(r'\bar{q}', 'q')` is **False**: an overbar is a distinct symbol (`bar` scope preserved).
- `check_unit_equivalence` / `_multi` need at least two variants, and the variants must themselves be
  **physically equivalent inputs** (e.g. 5 m vs 500 cm is valid, 5 m vs 5 cm is rejected as `invalid_input`
  before any output is compared). Outputs may be Pint Quantities or plain numbers.
- `quantity_equal` uses max(|a|,|b|) as denominator (symmetric); for a reference-based error use `relative_error`.
- `check_regular_point(...).ok == True` only means the value is finite there — not that the function is continuous.
- `log_ratio(a, b)` computes a numerically stable ln(a/b) for positive a, b.

### 4.4 Report

`report.render_markdown(title, blocks)` builds a Markdown report (original formula / source / variable table /
computation / result / anomalies).

### 4.5 Runnable end-to-end example

```bash
python examples/run_example.py
```

`examples/sample.html` holds two synthetic MathML display equations; the script extracts them, builds and
validates a formula card, runs checks — including **negative controls** (a wrong transcription, non-equivalent
unit variants and an incomplete LaTeX string) that must be rejected — and writes `examples/report.md`.
It exits non-zero if any expected outcome does not hold. CI runs it on every push.

## 5 MCP server (optional)

`fx_mcp.py` exposes the same functionality as an MCP (stdio) server named `fx` (needs `pip install -e ".[mcp]"`):

```
extract_html, pdf_page, pdf_images,
check_identity, check_dimension, check_value, check_limit, check_regular_point,
check_points_equal, check_formula_against_data, check_unit_equivalence,
check_unit_equivalence_multi, validate_card, selfcheck
```

Add it to an MCP client config, e.g.:

```json
{"mcpServers": {"fx": {"type": "stdio", "command": "python",
                        "args": ["fx_mcp.py"]}}}
```

String arguments are parsed as LaTeX by default (`syntax='sympy'` switches to SymPy/Python syntax);
sub-dictionary keys are matched by normalized symbol name (`P_0` ≡ `P_{0}`).

**Input safety boundary (trusted input only).** Expression handling is meant for your own formulas and local
trusted files: LaTeX goes through SymPy `parse_latex` (strict), `syntax='sympy'` goes through `sympy.sympify`, and
`check_unit_equivalence*` evaluates a short Python expression string with restricted builtins (`eval`). **None of
these is a sandbox** — do not feed untrusted text (e.g. scraped web pages) directly into expression arguments.

## 6 Known limitations

- **MathML coverage**: `mrow/mi/mn/mo/msub/msup/msubsup/mfrac/mfenced/mover/munder/munderover/msqrt/mroot/mtext/mtable`
  and common Greek letters / operators; unusual MathML (e.g. custom macros) is reported in `warnings`.
- **Extraction is label-driven**: a `<math>` without a nearby `<label>` is not extracted (the `math_elements`
  count / CLI warning tells you when MathML exists but nothing was extracted).
- **Overbar symbols**: `\bar{X}` / `\overline{X}` become distinct symbols — they are never treated as equal to `X`.
- **`sympy.parse_latex` limits**: multi-letter variables are split into single-letter products; unknown LaTeX commands
  may become symbols instead of raising. Prefer explicit `sp.symbols` for key identities.
- **Strict parsing is a guard, not a proof**: it rejects clearly incomplete/malformed LaTeX, but cannot guarantee
  that arbitrary valid-looking LaTeX was transcribed correctly from the paper.
- **Symbolic / unit arithmetic only**: the library does not judge physical plausibility or select models.
- **Numeric agreement is not independence**: the same conversion path used twice is not an independent check.
- **Vision / OCR is not built in**: scanned PDFs need `pdf-page` rendering first.
- **Pint dimension ≠ magnitude**: same-dimension unit mistakes (e.g. mg/s vs kg/s) are only caught by
  unit-equivalence tests or magnitude checks.
- **Parse failures are reported**: `VerifyError` / `ok=False` (+ `error_type`) — never treat a failed check as passed.

## 7 Review and changelog

`REVIEW.md` records the independent first-release review findings and how each one was addressed
(plus open boundaries). Each release is expected to ship with its review notes and counter-example tests.

## License

MIT — see [LICENSE](LICENSE).
