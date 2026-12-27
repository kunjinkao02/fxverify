# -*- coding: utf-8 -*-
"""fxverify 命令行入口。

  python -m fxverify.cli extract-html <paper.html> --out eqs.json [--labels 28,32,33]
  python -m fxverify.cli pdf-page <paper.pdf> <page(1-based)> <out.png> [--dpi 300] [--bbox x0,y0,x1,y1]
  python -m fxverify.cli pdf-images <paper.pdf> <page> <outdir>
  python -m fxverify.cli selfcheck
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .mathml import equation_records_from_html, count_math_elements
from . import pdfpage


def _cmd_extract_html(args):
    html = Path(args.html).read_text(encoding='utf-8', errors='replace')
    recs = equation_records_from_html(html)
    n_math = count_math_elements(html)
    if args.labels:
        wanted = {x.strip() for x in args.labels.split(',') if x.strip()}
        recs = [r for r in recs if (r.get('visible_label') or '') in wanted]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(recs, ensure_ascii=False, indent=2), encoding='utf-8')
    print('extracted %d labeled equations -> %s' % (len(recs), out))
    if n_math and len(recs) == 0:
        print('WARNING: %d <math> element(s) found but no labeled equation was extracted - '
              'check the page structure (supported: container id FD<n>... or a <label> next to <math>)'
              % n_math)
    elif n_math and len(recs) < n_math:
        print('note: %d of %d <math> elements extracted (others are unlabeled/inline/duplicates)'
              % (len(recs), n_math))
    from collections import Counter
    cnt = Counter(r.get('visible_label') for r in recs if r.get('visible_label') is not None)
    dups = {k: v for k, v in cnt.items() if v > 1}
    if dups:
        print('WARNING: duplicate visible labels (ambiguous equation numbers): %r' % dups)
    for r in recs:
        print('  %-5s <- %-28s %s' % (r.get('visible_label'), r.get('html_id'),
                                      (r.get('latex') or '')[:80]))
        if r.get('warnings'):
            print('        warnings:', r['warnings'][:5])
    return 0


def _cmd_pdf_page(args):
    bbox = None
    if args.bbox:
        bbox = [float(x) for x in args.bbox.split(',')]
    meta = pdfpage.render_page(args.pdf, int(args.page), args.out, dpi=int(args.dpi), bbox=bbox)
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


def _cmd_pdf_images(args):
    infos = pdfpage.extract_embedded_images(args.pdf, int(args.page), args.outdir)
    print(json.dumps(infos, ensure_ascii=False, indent=2))
    return 0


def _cmd_selfcheck(_args):
    import sympy as sp
    from . import verify as V

    x = sp.Symbol('x', positive=True)
    r1 = V.check_identity(x ** 2 - 1, (x - 1) * (x + 1), 'identity')
    r2 = V.check_dimension('kg * m^2 / s^2', 'J', 'dimension')
    r3 = V.check_unit_equivalence(lambda q: (q * V.to_quantity(1, 'm^2*s/kg')).to('m^2'),
                                  [(2.1, 'mg/s'), (2.1e-6, 'kg/s')], 'unit_equiv')
    ok = r1.ok and r2.ok and r3.ok
    for r in (r1, r2, r3):
        print('%-12s %s %s' % (r.name, 'PASS' if r.ok else 'FAIL', r.detail))
    print('fxverify', __version__, 'selfcheck:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


def build_parser():
    p = argparse.ArgumentParser(prog='fxverify', description='科研公式提取与验证工具箱')
    sub = p.add_subparsers(dest='cmd', required=True)

    e = sub.add_parser('extract-html', help='从 HTML(MathML) 提取带可见式号的公式')
    e.add_argument('html')
    e.add_argument('--out', required=True)
    e.add_argument('--labels', default='', help='逗号分隔的可见式号（如 28,32,33）')
    e.set_defaults(func=_cmd_extract_html)

    pg = sub.add_parser('pdf-page', help='渲染 PDF 原页或 bbox 裁切')
    pg.add_argument('pdf')
    pg.add_argument('page', type=int)
    pg.add_argument('out')
    pg.add_argument('--dpi', type=int, default=300)
    pg.add_argument('--bbox', default='', help='x0,y0,x1,y1（PDF pt）')
    pg.set_defaults(func=_cmd_pdf_page)

    im = sub.add_parser('pdf-images', help='导出某页的内嵌原图')
    im.add_argument('pdf')
    im.add_argument('page', type=int)
    im.add_argument('outdir')
    im.set_defaults(func=_cmd_pdf_images)

    sc = sub.add_parser('selfcheck', help='环境自检')
    sc.set_defaults(func=_cmd_selfcheck)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
