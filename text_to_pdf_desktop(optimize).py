#!/usr/bin/env python3
"""Text to PDF Converter（桌面版 / PySide6）
运行:  pip install PySide6
       python text_to_pdf_desktop.py
"""
import os
import re
import sys

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt, QTimer, QUrl
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontDatabase, QImage, QPageLayout,
                           QPageSize, QPainter, QPdfWriter, QTextCharFormat, QTextCursor,
                           QTextDocument, QTextFormat, QTextFrameFormat, QTextImageFormat,
                           QTextLength, QTextListFormat, QTextTableFormat)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox,
                               QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFontComboBox,
                               QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu,
                               QMessageBox, QPushButton, QSpinBox, QTextEdit, QToolBar, QToolButton,
                               QVBoxLayout, QWidget)

BASE_SIZE = 12
HEADINGS = [(BASE_SIZE, False), (24, True), (18, True), (14, True)]
PAGES = {"A4": (QPageSize.PageSizeId.A4, 210, 297), "Letter": (QPageSize.PageSizeId.Letter, 215.9, 279.4)}
DEFAULT_MARGIN = 20
IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
PLACEHOLDER = ("Start writing, paste your text or drop a .txt file here. Select any text to change "
               "its font, size, color or highlight, then download a PDF. New here? Press Sample below "
               "for an example.")
SAMPLE = """<h1>Text to PDF 示例</h1>
<p>Select any text to change its <b>font</b>, <span style="color:#dc2626">color</span> or
<span style="background-color:#facc15">highlight</span>. 中文也可以正常导出：你好，世界！</p>
<h2>Features</h2>
<ul><li>Bold, <i>italic</i>, <u>underline</u> and <s>strikethrough</s></li>
<li>Bullet &amp; numbered lists</li>
<li>Links: <a href="https://example.com">example.com</a></li></ul>
<ol><li>First step</li><li>Second step</li></ol>
<p align="center">Centered text</p>
<p align="right"><span style="font-family:'Times New Roman';font-size:16pt">Right aligned serif, 16pt</span></p>
<p><span style="font-family:'Courier New'">Monospace: print("hello")</span></p>
<table border="1" cellspacing="0" cellpadding="5" width="100%">
<tr bgcolor="#e5e7eb"><th>Item</th><th>Qty</th><th>Price</th></tr>
<tr><td>Apple</td><td>3</td><td>$1.20</td></tr><tr><td>橙子</td><td>5</td><td>$2.00</td></tr></table>"""

STYLE = """
QWidget{font-size:14px;color:#1f2937}
#head{background:#2b3a4f}
QToolBar{background:#f8fafc;border:0;border-bottom:1px solid #e2e8f0;padding:6px;spacing:4px}
QToolButton{border:1px solid transparent;border-radius:8px;min-width:30px;min-height:30px;background:transparent}
QToolButton:hover{background:#eef2f7}QToolButton:checked{background:#dbeafe;color:#1d4ed8}
QComboBox{border:1px solid #e2e8f0;border-radius:8px;min-height:30px;padding:0 6px;background:#fff}
QTextEdit{border:0;padding:24px;background:#fff}
#stat{background:#f8fafc;border-top:1px solid #e2e8f0;padding:10px 16px;color:#475569}
QPushButton{border:1px solid #d1d5db;border-radius:8px;min-height:36px;padding:0 18px;background:#fff}
QPushButton:hover{background:#f3f4f6}
#pri{background:#dc2626;color:#fff;border-color:#dc2626;font-weight:600}#pri:hover{background:#b91c1c}
#dng{color:#dc2626;border-color:#fecaca}
"""


def read_text(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "gb18030", "big5", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass


class Editor(QTextEdit):
    """粘贴一律转纯文本（图片除外）；支持拖入 .txt 与图片文件。"""
    max_img_w = 600
    n_img = 0

    def canInsertFromMimeData(self, src):
        return src.hasText() or src.hasUrls() or src.hasImage()

    def insert_image(self, img):
        if img.isNull():
            return
        Editor.n_img += 1
        name = f"image_{Editor.n_img}"
        self.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(name), img)
        w = min(img.width(), self.max_img_w)
        f = QTextImageFormat()
        f.setName(name)
        f.setWidth(w)
        f.setHeight(img.height() * w / img.width())
        c = self.textCursor()
        c.insertImage(f)
        self.setTextCursor(c)

    def insertFromMimeData(self, src):
        for u in src.urls():
            path = u.toLocalFile().lower()
            if path.endswith(".txt"):
                self.insertPlainText(read_text(u.toLocalFile()))
                return
            if path.endswith(IMG_EXT):
                self.insert_image(QImage(u.toLocalFile()))
                return
        if src.hasImage() and not src.hasText():
            self.insert_image(QImage(src.imageData()))
        elif src.hasText():
            self.insertPlainText(src.text())


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Text to PDF Converter")
        self.resize(1240, 800)
        fams = QFontDatabase.families()
        self.base_family = next((f for f in ("Helvetica", "Arial") if f in fams), QApplication.font().family())
        self.colors = {"fg": QColor("#dc2626"), "bg": QColor("#facc15")}

        head = QLabel("<span style='color:#fff;font-size:22px;font-weight:700'>Text to PDF Converter</span>"
                      "&nbsp;&nbsp;<span style='color:#9aa7b8'>Write, format and export a real PDF.</span>")
        head.setObjectName("head")
        head.setContentsMargins(20, 12, 20, 12)

        self.ed = Editor()
        self.ed.setPlaceholderText(PLACEHOLDER)
        self.ed.setAcceptRichText(False)
        self.ed.document().setDefaultFont(QFont(self.base_family, BASE_SIZE))
        self.ed.setFont(QFont(self.base_family, BASE_SIZE))

        self.stat = QLabel()
        self.stat.setObjectName("stat")
        self.build_toolbar()

        card = QFrame()
        card.setStyleSheet("QFrame#card{border:1px solid #e2e8f0;border-radius:14px}")
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        for w in (self.tb, self.ed, self.stat):
            cl.addWidget(w)

        sample, clear = QPushButton("Sample"), QPushButton("Clear")
        clear.setObjectName("dng")
        self.psize = QComboBox()
        self.psize.addItems(list(PAGES))
        dl = QPushButton("Download PDF")
        dl.setObjectName("pri")
        sample.clicked.connect(lambda: (self.ed.setHtml(SAMPLE), self.ed.setFocus()))
        clear.clicked.connect(self.clear)
        dl.clicked.connect(self.export)
        self.psize.currentIndexChanged.connect(self.update_stats)
        row = QHBoxLayout()
        for w in (sample, clear):
            row.addWidget(w)
        row.addStretch()
        row.addWidget(QLabel("Margins:"))
        self.m_spins = []
        for tag, tip in (("T", "Top"), ("B", "Bottom"), ("L", "Left"), ("R", "Right")):
            sp = QDoubleSpinBox()
            sp.setRange(0, 80)
            sp.setDecimals(1)
            sp.setSuffix(" mm")
            sp.setPrefix(tag + " ")
            sp.setToolTip(tip + " margin")
            sp.setValue(DEFAULT_MARGIN)
            sp.valueChanged.connect(self.update_stats)
            self.m_spins.append(sp)
            row.addWidget(sp)
        self.pn_check = QCheckBox("Page numbers")
        self.pn_check.setChecked(True)
        row.addWidget(self.pn_check)
        row.addWidget(QLabel("Page:"))
        row.addWidget(self.psize)
        row.addWidget(dl)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        body = QVBoxLayout()
        body.setContentsMargins(24, 20, 24, 20)
        body.addWidget(card, 1)
        body.addLayout(row)
        lay.addLayout(body, 1)
        self.setStyleSheet(STYLE)

        self.timer = QTimer(self, singleShot=True, interval=400)
        self.timer.timeout.connect(self.update_pages)
        self.pages = 1
        self.ed.textChanged.connect(self.update_stats)
        self.ed.currentCharFormatChanged.connect(self.sync)
        self.ed.cursorPositionChanged.connect(self.sync)
        self.update_stats()

    # ------------------------------------------------------------ 工具栏
    def btn(self, text, tip, slot, checkable=False, style=""):
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setFocusPolicy(Qt.NoFocus)
        if style:
            b.setStyleSheet(style)
        (b.clicked.connect(slot) if not checkable else b.toggled.connect(slot))
        self.tb.addWidget(b)
        return b

    def build_toolbar(self):
        self.tb = QToolBar()
        self.undo = self.btn("↶", "Undo", lambda: self.ed.undo())
        self.redo = self.btn("↷", "Redo", lambda: self.ed.redo())
        self.undo.setEnabled(False)
        self.redo.setEnabled(False)
        self.ed.undoAvailable.connect(self.undo.setEnabled)
        self.ed.redoAvailable.connect(self.redo.setEnabled)
        self.tb.addSeparator()

        self.font_box = QFontComboBox()
        self.font_box.setCurrentFont(QFont(self.base_family))
        self.font_box.setMaximumWidth(170)
        self.font_box.textActivated.connect(lambda f: self.merge(font_families=[f]))
        self.size_box = QComboBox()
        self.size_box.setEditable(True)
        self.size_box.addItems([str(n) for n in (8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48)])
        self.size_box.setCurrentText(str(BASE_SIZE))
        self.size_box.setMinimumWidth(70)
        self.size_box.textActivated.connect(self.set_size)
        self.size_box.lineEdit().returnPressed.connect(lambda: self.set_size(self.size_box.currentText()))
        self.blk_box = QComboBox()
        self.blk_box.addItems(["Normal text", "Heading 1", "Heading 2", "Heading 3"])
        self.blk_box.activated.connect(self.set_block)
        for w in (self.font_box, self.size_box, self.blk_box):
            self.tb.addWidget(w)
        self.tb.addSeparator()

        self.b_bold = self.btn("B", "Bold (Ctrl+B)", lambda c: self.merge(bold=c), True, "font-weight:bold")
        self.b_ital = self.btn("I", "Italic (Ctrl+I)", lambda c: self.merge(italic=c), True, "font-style:italic")
        self.b_under = self.btn("U", "Underline (Ctrl+U)", lambda c: self.merge(under=c), True, "text-decoration:underline")
        self.b_strike = self.btn("S", "Strikethrough", lambda c: self.merge(strike=c), True, "text-decoration:line-through")
        self.tb.addSeparator()
        self.b_fg = self.btn("A", "Text color", lambda: self.pick("fg"))
        self.b_bg = self.btn("✎", "Highlight", lambda: self.pick("bg"))
        for k in self.colors:
            self.paint_btn(k)
        self.tb.addSeparator()
        self.btn("• ≡", "Bullet list", lambda: self.toggle_list(QTextListFormat.Style.ListDisc))
        self.btn("1.≡", "Numbered list", lambda: self.toggle_list(QTextListFormat.Style.ListDecimal))
        self.tb.addSeparator()
        self.aligns = QButtonGroup(self)
        self.align_btns = []
        for txt, tip, a in (("⇤", "Align left", Qt.AlignLeft), ("↔", "Center", Qt.AlignHCenter),
                            ("⇥", "Align right", Qt.AlignRight)):
            b = self.btn(txt, tip, lambda c, a=a: c and self.ed.setAlignment(a), True)
            self.aligns.addButton(b)
            self.align_btns.append((b, a))
        self.tb.addSeparator()
        self.btn("🔗", "Insert link", self.add_link)
        self.tb.addSeparator()
        self.menu_btn("▦ Table", "Tables", [
            ("Insert table…", self.insert_table), (None, None),
            ("Add row below", lambda: self.table_op("row+")), ("Add column right", lambda: self.table_op("col+")),
            ("Delete row", lambda: self.table_op("row-")), ("Delete column", lambda: self.table_op("col-")),
            ("Merge selected cells", lambda: self.table_op("merge")), (None, None),
            ("Delete table", lambda: self.table_op("del"))])
        self.menu_btn("🖼 Image", "Images", [
            ("Insert image…", self.insert_image_dialog), ("Resize image…", self.resize_image),
            ("Fit image to page width", lambda: self.resize_image(fit=True))])
        self.btn("⌫", "Clear formatting", self.clear_format)

    def menu_btn(self, text, tip, items):
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(b)
        for label, slot in items:
            m.addSeparator() if label is None else m.addAction(label, slot)
        b.setMenu(m)
        self.tb.addWidget(b)

    def paint_btn(self, k):
        b = self.b_fg if k == "fg" else self.b_bg
        b.setStyleSheet(f"border-bottom:3px solid {self.colors[k].name()};border-radius:0")

    # ------------------------------------------------------------ 格式操作
    def merge(self, bold=None, italic=None, under=None, strike=None, font_families=None, size=None):
        f = QTextCharFormat()
        if bold is not None:
            f.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
        if italic is not None:
            f.setFontItalic(italic)
        if under is not None:
            f.setFontUnderline(under)
        if strike is not None:
            f.setFontStrikeOut(strike)
        if font_families:
            f.setFontFamilies(font_families)
        if size:
            f.setFontPointSize(size)
        self.ed.mergeCurrentCharFormat(f)
        self.ed.setFocus()

    def set_size(self, text):
        try:
            n = float(text)
        except ValueError:
            return
        if 4 <= n <= 200:
            self.merge(size=n)

    def pick(self, k):
        c = QColorDialog.getColor(self.colors[k], self, "Choose color")
        if not c.isValid():
            return
        self.colors[k] = c
        self.paint_btn(k)
        f = QTextCharFormat()
        (f.setForeground if k == "fg" else f.setBackground)(c)
        self.ed.mergeCurrentCharFormat(f)
        self.ed.setFocus()

    def block_range(self):
        c = self.ed.textCursor()
        s, e = sorted((c.selectionStart(), c.selectionEnd()))
        r = QTextCursor(self.ed.document())
        r.setPosition(s)
        r.movePosition(QTextCursor.StartOfBlock)
        r.setPosition(e, QTextCursor.KeepAnchor)
        r.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        return r

    def set_block(self, i):
        size, bold = HEADINGS[i]
        f = QTextCharFormat()
        f.setFontPointSize(size)
        f.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
        self.block_range().mergeCharFormat(f)
        self.ed.mergeCurrentCharFormat(f)
        self.ed.setFocus()

    def toggle_list(self, style):
        c = self.ed.textCursor()
        cur = c.currentList()
        if cur and cur.format().style() == style:
            c.beginEditBlock()
            r = self.block_range()
            blk, end = self.ed.document().findBlock(r.selectionStart()), r.selectionEnd()
            while blk.isValid() and blk.position() <= end:
                if blk.textList():
                    blk.textList().remove(blk)
                    bc = QTextCursor(blk)
                    bf = bc.blockFormat()
                    bf.setIndent(0)
                    bc.setBlockFormat(bf)
                blk = blk.next()
            c.endEditBlock()
        else:
            c.createList(style)
        self.ed.setFocus()

    def add_link(self):
        url, ok = QInputDialog.getText(self, "Insert link", "URL:", text="https://")
        if not ok or not url.strip():
            return
        c = self.ed.textCursor()
        f = QTextCharFormat()
        f.setAnchor(True)
        f.setAnchorHref(url.strip())
        f.setForeground(QColor("#1155cc"))
        f.setFontUnderline(True)
        if c.hasSelection():
            c.mergeCharFormat(f)
        else:
            c.insertText(url.strip(), f)
        self.ed.setFocus()

    def clear_format(self):
        c = self.ed.textCursor()
        if c.hasSelection():
            c.setCharFormat(QTextCharFormat())
        self.ed.setCurrentCharFormat(QTextCharFormat())
        self.ed.setFocus()

    def clear(self):
        if not self.ed.toPlainText().strip() or QMessageBox.question(self, "Clear", "Clear all text?") == QMessageBox.Yes:
            self.ed.clear()

    # ------------------------------------------------------------ 状态同步
    def sync(self, *_):
        f = self.ed.currentCharFormat()
        size = f.fontPointSize() or BASE_SIZE
        bold = f.fontWeight() >= 600
        fam = (f.fontFamilies() or [self.base_family])[0]
        for b, v in ((self.b_bold, bold), (self.b_ital, f.fontItalic()),
                     (self.b_under, f.fontUnderline()), (self.b_strike, f.fontStrikeOut())):
            b.blockSignals(True)
            b.setChecked(bool(v))
            b.blockSignals(False)
        for w, fn in ((self.font_box, lambda: self.font_box.setCurrentFont(QFont(fam))),
                      (self.size_box, lambda: self.size_box.setCurrentText(f"{size:g}"))):
            w.blockSignals(True)
            fn()
            w.blockSignals(False)
        idx = next((i for i, (s, bd) in enumerate(HEADINGS) if i and bd == bold and s == size), 0)
        self.blk_box.setCurrentIndex(idx)
        al = self.ed.alignment()
        for b, a in self.align_btns:
            b.blockSignals(True)
            b.setChecked(bool(al & a) if a != Qt.AlignLeft else not (al & (Qt.AlignHCenter | Qt.AlignRight)))
            b.blockSignals(False)

    def page_info(self):
        pid, w, h = PAGES[self.psize.currentText()]
        return pid, w, h

    def margins(self):  # top, bottom, left, right (mm)
        return [sp.value() for sp in self.m_spins]

    def content_px(self):
        _, w, h = self.page_info()
        t, b, l, r = self.margins()
        mm = 96 / 25.4
        return max(60.0, (w - l - r) * mm), max(60.0, (h - t - b) * mm)

    def make_doc(self, device=None):
        d = self.ed.document().clone()
        d.setDocumentMargin(0)
        if device is not None:
            d.documentLayout().setPaintDevice(device)
        d.setPageSize(QSizeF(*self.content_px()))
        return d

    def update_pages(self):
        self.pages = max(1, self.make_doc().pageCount())
        self.update_stats(recount=False)

    def update_stats(self, *_, recount=True):
        self.ed.max_img_w = int(self.content_px()[0])
        t = self.ed.toPlainText()
        words = len(re.findall(r"[\u4e00-\u9fff]|[^\s\u4e00-\u9fff]+", t))
        n = self.pages
        self.stat.setText(f"{words} words · {len(t.replace(chr(10), ''))} characters · "
                          f"{n} page{'s' if n > 1 else ''} ({self.psize.currentText()})")
        if recount:
            self.timer.start()

    # ------------------------------------------------------------ 表格 / 图片
    def insert_table(self):
        d = QDialog(self)
        d.setWindowTitle("Insert table")
        form = QFormLayout(d)
        rows, cols = QSpinBox(), QSpinBox()
        rows.setRange(1, 200)
        rows.setValue(3)
        cols.setRange(1, 12)
        cols.setValue(3)
        hdr = QCheckBox("First row is header")
        hdr.setChecked(True)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        form.addRow("Rows", rows)
        form.addRow("Columns", cols)
        form.addRow(hdr)
        form.addRow(bb)
        if d.exec() != QDialog.Accepted:
            return
        tf = QTextTableFormat()
        tf.setBorder(1)
        tf.setBorderBrush(QColor("#6b7280"))
        tf.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
        tf.setCellPadding(5)
        tf.setCellSpacing(0)
        tf.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
        t = self.ed.textCursor().insertTable(rows.value(), cols.value(), tf)
        if hdr.isChecked():
            bold = QTextCharFormat()
            bold.setFontWeight(QFont.Weight.Bold)
            for c in range(cols.value()):
                cell = t.cellAt(0, c)
                cf = cell.format().toTableCellFormat()
                cf.setBackground(QColor("#e5e7eb"))
                cell.setFormat(cf)
                cell.firstCursorPosition().insertText(f"Header {c + 1}", bold)
        self.ed.setFocus()

    def table_op(self, op):
        cur = self.ed.textCursor()
        t = cur.currentTable()
        if not t:
            QMessageBox.information(self, "Table", "Place the cursor inside a table first.")
            return
        cell = t.cellAt(cur)
        if op == "row+":
            t.insertRows(cell.row() + 1, 1)
        elif op == "col+":
            t.insertColumns(cell.column() + 1, 1)
        elif op == "row-" and t.rows() > 1:
            t.removeRows(cell.row(), 1)
        elif op == "col-" and t.columns() > 1:
            t.removeColumns(cell.column(), 1)
        elif op == "merge":
            t.mergeCells(cur)
        elif op in ("del", "row-", "col-"):  # 只剩一行/一列时等同删除整个表格
            c = QTextCursor(self.ed.document())
            c.setPosition(t.firstPosition() - 1)
            c.setPosition(t.lastPosition() + 1, QTextCursor.KeepAnchor)
            c.removeSelectedText()
        self.ed.setFocus()

    def insert_image_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Insert image", "",
                                              "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)")
        if path:
            img = QImage(path)
            if img.isNull():
                QMessageBox.warning(self, "Image", "Cannot read this image.")
            else:
                self.ed.insert_image(img)
                self.ed.setFocus()

    def image_cursor(self):
        c = self.ed.textCursor()
        if c.hasSelection() and c.charFormat().isImageFormat():
            return c
        for move in (QTextCursor.NextCharacter, QTextCursor.PreviousCharacter):
            t = QTextCursor(c)
            t.clearSelection()
            if t.movePosition(move, QTextCursor.KeepAnchor) and t.hasSelection() \
                    and t.charFormat().isImageFormat():
                return t

    def resize_image(self, fit=False):
        c = self.image_cursor()
        if not c:
            QMessageBox.information(self, "Image", "Put the cursor right before/after an image, or select it.")
            return
        f = c.charFormat().toImageFormat()
        ratio = f.height() / f.width() if f.width() else 1
        maxw = int(self.content_px()[0])
        w = maxw
        if not fit:
            w, ok = QInputDialog.getInt(self, "Resize image", "Width (px, 96 dpi):", int(f.width()), 10, maxw)
            if not ok:
                return
        f.setWidth(w)
        f.setHeight(w * ratio)
        c.setCharFormat(f)

    # ------------------------------------------------------------ 导出
    def export_pdf(self, path):
        pid, W, H = self.page_info()
        t, b, l, r = self.margins()
        mm = 96 / 25.4
        w = QPdfWriter(path)
        w.setPageSize(QPageSize(pid))
        w.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
        w.setResolution(96)  # 与屏幕排版一致
        w.setTitle(os.path.splitext(os.path.basename(path))[0])
        doc = self.make_doc(w)
        cw, ch = self.content_px()
        p = QPainter(w)
        for i in range(max(1, doc.pageCount())):
            if i:
                w.newPage()
            p.save()
            p.translate(l * mm, t * mm - i * ch)
            doc.drawContents(p, QRectF(0, i * ch, cw, ch))
            p.restore()
            if self.pn_check.isChecked():  # 页码画在底部边距中央
                p.setFont(QFont(self.base_family, 9))
                p.setPen(QColor("#6b7280"))
                p.drawText(QRectF(l * mm, (H - b) * mm, cw, b * mm), Qt.AlignCenter, str(i + 1))
        p.end()
        del w

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save PDF", "document.pdf", "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            self.export_pdf(path)
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = Window()
    win.show()
    sys.exit(app.exec())
