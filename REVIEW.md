# Review notes — v0.1 → v0.2

Independent review of the first public release (commit `131ebaf`) was performed on 2026-12-27.
This file records the findings, what was changed in response, and the boundaries that remain open.

## 1. Critical — incomplete LaTeX could pass verification (fixed in 0.2.0)

- **Finding.** SymPy's `parse_latex` (non-strict) parsed only the valid prefix of an incomplete input:
  `check_identity("x+", "x")` returned `ok=True` with `residual: 0`. If an extraction dropped a trailing term,
  the verification could still report success. The same prefix behaviour appeared in `check_value`,
  `check_formula_against_data`, `check_limit` and `check_points_equal`.
- **Fix.** `latex_to_sympy` now calls `parse_latex(s, strict=True)`; incomplete/malformed LaTeX raises
  `VerifyError`, and every check returns `ok=False` with `error_type='parse_error'` and the offending input in
  `detail`. A result can now distinguish **refused input** (`error_type='parse_error'` / `'invalid_input'`) from
  **checked and unequal** (`ok=False`, `error_type=''` or `'mismatch'`).
- **Tests.** `tests/test_strict_parse.py` — incomplete inputs rejected (`x+`, `P_0^2-`, `\frac{x}{y}+`, `x)`, `x/`),
  complete controls (equal and unequal), downstream checks, and the extraction → verification chain.
  An equation `lhs = rhs` is verified in residual form `lhs - rhs`.

## 2. Unit equivalence preconditions (fixed)

- **Finding.** Variants were not checked for being physically equivalent inputs: with a wrong pair (e.g. 5 m vs
  5 cm) a unit-ignoring implementation could "pass". Also, a correct function returning plain numbers (not Pint
  Quantities) was rejected by the single-argument check.
- **Fix.** `check_unit_equivalence` / `check_unit_equivalence_multi` verify element-wise that the variants are
  physically equivalent (`invalid_input` otherwise) before comparing outputs, and compare plain-number outputs
  with the same tolerance logic as Quantities.

## 3. Extraction coverage (improved)

- Besides MDPI-style containers (`id` starting with `FD<digits>`), any `<math>` whose ancestor (within 3 levels)
  contains a `<label>` is now extracted.
- `count_math_elements(html)` and the CLI warning / MCP `math_elements` field highlight the case
  "`<math>` exists but no labeled equation was extracted" (ask for a manual check instead of assuming none).

## 4. First-run experience (fixed)

- README code snippets corrected (finite substitution values; previously undefined names).
- `examples/run_example.py` + `examples/sample.html` → `examples/report.md`: a complete runnable flow
  (HTML MathML → extraction → formula card → validation → checks, with negative controls that must be rejected).
  CI runs it.

## 5. Packaging and automation (added)

- `pyproject.toml` (pip install -e ., extra `mcp`, extra `test`, console script `fxverify`).
- GitHub Actions `.github/workflows/ci.yml`: selfcheck + pytest + runnable example on Python 3.11 and 3.13.

## 6. MCP input boundary (documented)

- `fx_mcp.py` and the README now state the boundary explicitly: expression arguments are for trusted local
  input only. `syntax='sympy'` goes through `sympy.sympify`, `check_unit_equivalence*` evaluates a short Python
  expression with restricted builtins — neither is a sandbox.

## Open boundaries (not claimed to be solved)

- Strict parsing rejects clearly incomplete/malformed LaTeX; it cannot prove that arbitrary valid-looking LaTeX
  was transcribed correctly from the paper. Cross-check against the rendered page image.
- Multi-letter variable names are still subject to `parse_latex` behaviour — use explicit `sp.symbols` for key
  identities, and keep the same symbol spelling in expected strings (e.g. `P_{0}` vs `P_0`).
- No vision/OCR: scanned pages need `pdf-page` rendering first.
- Numeric agreement is not independent verification: the same conversion path twice is not a second path.
