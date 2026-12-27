# -*- coding: utf-8 -*-
import json

from fxverify import cli


def test_cli_selfcheck():
    assert cli.main(['selfcheck']) == 0


def test_cli_extract_html(tmp_path):
    html = ('<html><body><div id="FD9-j-1-1"><math><mi>x</mi></math>'
            '<label>(4)</label></div></body></html>')
    src = tmp_path / 'a.html'
    src.write_text(html, encoding='utf-8')
    out = tmp_path / 'eqs.json'
    assert cli.main(['extract-html', str(src), '--out', str(out)]) == 0
    recs = json.loads(out.read_text(encoding='utf-8'))
    assert recs and recs[0]['visible_label'] == '4'


def test_cli_pdf_page(tmp_path):
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), 'formula test')
    pdf = tmp_path / 't.pdf'
    doc.save(str(pdf))
    doc.close()
    out = tmp_path / 'p.png'
    assert cli.main(['pdf-page', str(pdf), '1', str(out), '--dpi', '72']) == 0
    assert out.exists() and out.stat().st_size > 0
    # bbox crop
    out2 = tmp_path / 'crop.png'
    assert cli.main(['pdf-page', str(pdf), '1', str(out2), '--dpi', '72',
                     '--bbox', '0,0,200,200']) == 0
    assert out2.exists()
