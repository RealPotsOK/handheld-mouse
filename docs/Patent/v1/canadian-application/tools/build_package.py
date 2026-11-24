#!/usr/bin/env python3
"""Rebuild the editable Canadian patent draft and its black-and-white drawings."""
from __future__ import annotations

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape

from pypdf import PdfReader, PdfWriter
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / 'sources'
PDFS = ROOT / 'pdfs'
QA = ROOT / 'qa'
TITLE = (SOURCES / 'description.md').read_text().splitlines()[0].removeprefix('# ')
DRAWING_SHEETS = 3
W, H = A4
BODY = ParagraphStyle('Body', fontName='Times-Roman', fontSize=12, leading=18,
                      alignment=TA_LEFT, spaceAfter=6, allowWidows=0,
                      allowOrphans=0, splitLongWords=0)
HEADING = ParagraphStyle('Heading', parent=BODY, fontName='Times-Bold',
                         spaceBefore=12, spaceAfter=12, keepWithNext=True)
TITLE_STYLE = ParagraphStyle('Title', parent=HEADING, alignment=TA_CENTER,
                             fontSize=12, leading=18, spaceBefore=0, spaceAfter=24)


def source_blocks(name):
    return re.split(r'\n\s*\n', (SOURCES / name).read_text().strip())


def build_text(name, output, start=1, numbered=True):
    doc = BaseDocTemplate(str(output), pagesize=A4, leftMargin=2.5*cm,
                          rightMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
                          title=TITLE, author='', pageCompression=1)
    # The page number and all main text are inside the printable area.
    frame = Frame(doc.leftMargin, doc.bottomMargin, W-doc.leftMargin-doc.rightMargin,
                  H-doc.topMargin-doc.bottomMargin-28, leftPadding=0,
                  rightPadding=0, topPadding=0, bottomPadding=0)

    def decorate(c, d):
        if numbered:
            c.saveState()
            c.setFont('Times-Roman', 12)
            c.drawCentredString(W/2, H-2*cm-14, str(start+d.page-1))
            c.restoreState()

    doc.addPageTemplates(PageTemplate(id='Text', frames=[frame], onPage=decorate))
    story = []
    for block in source_blocks(name):
        if block.startswith('# '):
            story.append(Paragraph(escape(block[2:]), TITLE_STYLE))
        elif block.startswith('## '):
            story.append(Paragraph(escape(block[3:]), HEADING))
        elif block.startswith('### '):
            story.append(Paragraph(escape(block[4:]), HEADING))
        else:
            story.append(Paragraph(escape(' '.join(block.splitlines())), BODY))
    doc.build(story)
    return len(PdfReader(output).pages)


class Drawing:
    """Top-origin coordinates; reference characters are at least 14 points."""
    def __init__(self, output):
        self.c = canvas.Canvas(str(output), pagesize=A4, pageCompression=1)
        self.c.setTitle(TITLE + ' - Drawings')
        self.c.setAuthor('')

    def text(self, x, y, value, size=14, bold=False, align='center'):
        self.c.setFont('Helvetica-Bold' if bold else 'Helvetica', size)
        method = {'center': self.c.drawCentredString, 'left': self.c.drawString,
                  'right': self.c.drawRightString}[align]
        method(x, H-y, value)

    def multiline(self, x, y, w, h, lines):
        values = lines.split('\n')
        # Baselines centered, accounting for the cap-height of Helvetica.
        first = y+h/2-(len(values)-1)*9+5
        for i, line in enumerate(values):
            assert self.c.stringWidth(line, 'Helvetica', 14) <= w-12, (line, w)
            self.text(x+w/2, first+18*i, line)

    def box(self, x, y, w, h, lines):
        self.c.rect(x, H-y-h, w, h)
        self.multiline(x, y, w, h, lines)

    def line(self, points):
        path = self.c.beginPath()
        path.moveTo(points[0][0], H-points[0][1])
        for x, y in points[1:]:
            path.lineTo(x, H-y)
        self.c.drawPath(path)

    def arrow(self, points):
        self.line(points)
        x1, y1 = points[-2]
        x2, y2 = points[-1]
        dx, dy = x2-x1, y2-y1
        mag = (dx*dx+dy*dy)**.5
        ux, uy = dx/mag, dy/mag
        p = self.c.beginPath()
        p.moveTo(x2, H-y2)
        p.lineTo(x2-8*ux+3*uy, H-(y2-8*uy-3*ux))
        p.lineTo(x2-8*ux-3*uy, H-(y2-8*uy+3*ux))
        p.close()
        self.c.drawPath(p, stroke=1, fill=1)

    def start(self, n):
        self.c.setLineWidth(1)
        self.text(W/2, 97, f'FIG. {n}', bold=True)
        self.text(W/2, 790, f'{n}/{DRAWING_SHEETS}')

    def end(self):
        self.c.showPage()

    def save(self):
        self.c.save()


def build_drawings(output):
    d = Drawing(output)
    d.start(1)
    for x, label in [(83, 'Optical estimator\n110'), (231, 'Inertial controller\n120'),
                     (379, 'Clutch inputs\n130')]:
        d.box(x, 145, 132, 65, label)
        center = x + 66
        d.arrow([(center, 210), (center, 260)])
    d.box(83, 260, 428, 65, 'Command coordinator 140')
    d.box(96, 380, 160, 65, 'Output interface 150')
    d.box(321, 380, 170, 65, 'Recorder 160')
    d.arrow([(176, 325), (176, 380)])
    d.arrow([(406, 325), (406, 380)])
    d.arrow([(256, 412), (321, 412)])
    d.box(321, 498, 170, 65, 'Learning processor 170')
    d.arrow([(406, 445), (406, 498)])
    d.box(321, 616, 170, 65, 'Model store 180')
    d.arrow([(406, 563), (406, 616)])
    d.arrow([(321, 649), (83, 649), (83, 343), (120, 343), (120, 325)])
    d.end()

    flows = [
        [(210, 'Record coarse motion'), (220, 'Record attributed correction'),
         (230, 'Qualify episode'), (240, 'Fit candidate mapping'),
         (250, 'Validate and promote if accepted')],
        [(310, 'Qualify identification window'), (320, 'Estimate and validate transfer'),
         (330, 'Compensate authorized input'), (340, 'Emit application command')],
    ]
    for figure, steps in enumerate(flows, 2):
        d.start(figure)
        for index, (reference, label) in enumerate(steps):
            y = 150 + index * 120
            d.box(137, y, 321, 65, f'{label}\n{reference}')
            if index + 1 < len(steps):
                d.arrow([(297.5, y+65), (297.5, y+120)])
        d.end()
    d.save()


def build_cover(output):
    doc = BaseDocTemplate(str(output), pagesize=A4, leftMargin=2.5*cm,
                          rightMargin=2*cm, topMargin=2.5*cm, bottomMargin=2*cm)
    frame = Frame(doc.leftMargin, doc.bottomMargin, W-doc.leftMargin-doc.rightMargin,
                  H-doc.topMargin-doc.bottomMargin, leftPadding=0, rightPadding=0)
    doc.addPageTemplates(PageTemplate(id='Cover', frames=[frame]))
    large = ParagraphStyle('CoverTitle', parent=HEADING, fontSize=19, leading=27,
                           spaceAfter=28, spaceBefore=18)
    items = [Paragraph('CANADIAN PATENT APPLICATION DRAFT', HEADING),
             Paragraph(escape(TITLE), large),
             Paragraph('Working draft for review', BODY),
             Spacer(1, 22),
             Paragraph('Includes the abstract, description, claims and drawings.', BODY),
             Paragraph('Inventorship, ownership, disclosure dates and claim scope are pending review.', BODY)]
    doc.build(items)


def verify():
    paragraphs = re.findall(r'^\[(\d{4})\]', (SOURCES/'description.md').read_text(), re.M)
    assert [int(p) for p in paragraphs] == list(range(1, len(paragraphs)+1))
    claims = re.findall(r'^(\d+)\. (.+)$', (SOURCES/'claims.md').read_text(), re.M)
    assert [int(n) for n, _ in claims] == list(range(1, len(claims)+1))
    assert paragraphs and claims
    for n, text in claims:
        assert text.endswith('.') and text.count('.') == 1, f'Claim {n} must be one sentence'
        for ref in re.findall(r'claim (\d+)', text):
            assert 1 <= int(ref) < int(n), (n, ref)
    abstract = re.sub(r'^# ABSTRACT\s*', '', (SOURCES/'abstract.md').read_text()).strip()
    words = len(abstract.split())
    assert 0 < words <= 150, words
    result = {'abstract_words': words, 'description_paragraphs': len(paragraphs),
              'claims': len(claims), 'drawing_sheets': DRAWING_SHEETS, 'outputs': {}}
    for name in ('abstract', 'description', 'claims', 'drawings', 'review-copy'):
        reader = PdfReader(PDFS/f'{name}.pdf')
        text = '\n'.join(p.extract_text() or '' for p in reader.pages)
        assert '\ufffd' not in text and '\u25a0' not in text
        assert all(abs(float(p.mediabox.width)-W)<1 and abs(float(p.mediabox.height)-H)<1
                   for p in reader.pages)
        result['outputs'][name] = {'pages': len(reader.pages),
                                    'bytes': (PDFS/f'{name}.pdf').stat().st_size}
        if name == 'description':
            assert all(f'[{n:04}]' in text for n in range(1, len(paragraphs)+1))
        if name == 'claims':
            assert all(re.search(rf'\b{n}\. ', text) for n in range(1, len(claims)+1))
        if name == 'drawings':
            assert len(reader.pages) == DRAWING_SHEETS
            for i, p in enumerate(reader.pages, 1):
                assert f'FIG. {i}' in p.extract_text()
    QA.mkdir(exist_ok=True)
    (QA/'verification.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))


def main():
    PDFS.mkdir(exist_ok=True)
    description_pages = build_text('description.md', PDFS/'description.pdf')
    build_text('claims.md', PDFS/'claims.pdf', start=description_pages+1)
    build_text('abstract.md', PDFS/'abstract.pdf', numbered=False)
    build_drawings(PDFS/'drawings.pdf')
    with TemporaryDirectory(prefix='gesturegame-patent-') as temp:
        cover = Path(temp)/'cover.pdf'
        build_cover(cover)
        writer = PdfWriter()
        for path, bookmark in [(cover, 'Draft review cover'),
                               (PDFS/'abstract.pdf', 'Abstract'),
                               (PDFS/'description.pdf', 'Description'),
                               (PDFS/'claims.pdf', 'Claims'),
                               (PDFS/'drawings.pdf', 'Drawings')]:
            writer.append(str(path), outline_item=bookmark)
        writer.add_metadata({'/Title': TITLE+' - Draft Review Copy', '/Author': '',
                             '/Subject': 'Canadian application draft; not filed'})
        with (PDFS/'review-copy.pdf').open('wb') as stream:
            writer.write(stream)
    verify()


if __name__ == '__main__':
    main()
