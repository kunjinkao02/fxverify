# -*- coding: utf-8 -*-
"""fxverify — 科研公式提取 / 公式卡 / 校验 工具箱（本地、可复用）。

模块：
  mathml    HTML 内 MathML 公式提取 → LaTeX；可见式号（<label>）优先，不用网页 FD 编号
  pdfpage   PDF 原页渲染 / 裁剪 / 内嵌原图导出（PyMuPDF）
  records   公式卡（JSON）：原始表达式、变量/单位表、上游定义、修订记录
  verify    SymPy 等价/极限/数值代回 + Pint 量纲/单位等价
  report    核验结果 Markdown/JSON 输出
  cli       命令行入口

约定：本包只做“提取 / 计算 / 校验 / 报警”，不做研究假设；无法可靠解析时显式报警。
"""
__version__ = '0.2.0'

from . import mathml, pdfpage, records, verify, report  # noqa: F401

__all__ = ['mathml', 'pdfpage', 'records', 'verify', 'report', '__version__']
