# -*- coding: utf-8 -*-
"""PDF 原页渲染 / 裁剪 / 内嵌原图导出（PyMuPDF / fitz）。

用途：当论文只有 PDF（或需要回看原页核对 MathML 转录）时，生成可复核的图像证据：
  * render_page(...)      整页或 bbox 裁剪 → PNG，记录 dpi、来源 sha256、页码（1-based）
  * extract_embedded_images(...)  导出该页内嵌原图（无损位图）
  * search_text(...)      在页内找文字 bbox（help 定位公式行）

调用方负责把返回值写进记录/报告；本模块不做任何 OCR/猜测。
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

try:  # PyMuPDF
    import fitz
except ImportError:  # pragma: no cover
    fitz = None

__all__ = ['file_sha256', 'render_page', 'extract_embedded_images', 'search_text', 'page_size']


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _open(pdf_path):
    if fitz is None:
        raise ImportError('PyMuPDF (fitz) is required for PDF rendering')
    doc = fitz.open(str(pdf_path))
    return doc


def page_size(pdf_path, page_1based: int) -> Tuple[float, float]:
    """Page width/height in PDF points (1/72 inch)."""
    doc = _open(pdf_path)
    try:
        p = doc[page_1based - 1]
        return float(p.rect.width), float(p.rect.height)
    finally:
        doc.close()


def render_page(pdf_path, page_number: int, out_png, dpi: int = 300,
                bbox: Optional[Sequence[float]] = None) -> Dict:
    """Render one page (1-based) or its clip bbox (points) to PNG.

    Returns metadata dict: source, sha256, page, dpi, bbox, pixels(w,h), out.
    """
    doc = _open(pdf_path)
    try:
        page = doc[page_number - 1]
        clip = None
        if bbox is not None:
            if len(bbox) != 4:
                raise ValueError('bbox must be (x0,y0,x1,y1) in PDF points')
            x0, y0, x1, y1 = map(float, bbox)
            if not (x1 > x0 and y1 > y0):
                raise ValueError('bbox must have x1>x0, y1>y0')
            clip = fitz.Rect(x0, y0, x1, y1)
        pix = page.get_pixmap(dpi=int(dpi), clip=clip, alpha=False)
        out_png = Path(out_png)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(out_png))
        return {
            'source': str(pdf_path),
            'sha256': file_sha256(pdf_path),
            'page': int(page_number),
            'dpi': int(dpi),
            'bbox': list(map(float, bbox)) if bbox is not None else None,
            'pixels': [int(pix.width), int(pix.height)],
            'out': str(out_png),
        }
    finally:
        doc.close()


def extract_embedded_images(pdf_path, page_number: int, out_dir) -> List[Dict]:
    """Save the images embedded on a page (xref order). Returns metadata list."""
    doc = _open(pdf_path)
    try:
        page = doc[page_number - 1]
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        infos = []
        for i, img in enumerate(page.get_images(full=True)):
            xref = img[0]
            base = doc.extract_image(xref)
            ext = base.get('ext', 'png')
            p = out_dir / ('p%02d_img%d_%s.%s' % (page_number, i + 1, xref, ext))
            p.write_bytes(base['image'])
            infos.append({'page': int(page_number), 'xref': int(xref), 'path': str(p),
                          'width': int(base.get('width', 0)), 'height': int(base.get('height', 0))})
        return infos
    finally:
        doc.close()


def search_text(pdf_path, page_number: int, needle: str) -> List[Sequence[float]]:
    """Return list of bboxes (x0,y0,x1,y1) where `needle` occurs on the page."""
    doc = _open(pdf_path)
    try:
        page = doc[page_number - 1]
        return [tuple(r) for r in page.search_for(needle)]
    finally:
        doc.close()
