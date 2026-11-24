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
TITLE = 'Systems and Methods for Deferred Cross-Queue Consumption Tracking Using Contiguous Prefix Cursors'
DRAWING_SHEETS = 12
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

    def box(self, x, y, w, h, lines, hatch=False):
        self.c.setLineWidth(1)
        self.c.rect(x, H-y-h, w, h)
        if hatch:
            # Small hatch strip preserves labels and indicates prefix coverage.
            self.c.setLineWidth(.7)
            for offset in range(0, int(w)-9, 9):
                self.c.line(x+offset, H-y-h, x+offset+9, H-y-h+9)
            self.c.setLineWidth(1)
        self.multiline(x, y, w, h, lines)

    def diamond(self, x, y, w, h, lines):
        p = self.c.beginPath()
        p.moveTo(x+w/2, H-y)
        p.lineTo(x+w, H-y-h/2)
        p.lineTo(x+w/2, H-y-h)
        p.lineTo(x, H-y-h/2)
        p.close()
        self.c.drawPath(p)
        self.multiline(x, y, w, h, lines)

    def line(self, points, dashed=False):
        self.c.setDash(4, 3) if dashed else self.c.setDash()
        p = self.c.beginPath()
        p.moveTo(points[0][0], H-points[0][1])
        for x, y in points[1:]:
            p.lineTo(x, H-y)
        self.c.drawPath(p)
        self.c.setDash()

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
    # FIG. 1: physical arrangement and shared/private storage separation.
    d.start(1)
    d.text(90, 130, '100', bold=True)
    d.box(195, 145, 210, 60, '102\nPUBLISHER')
    d.box(80, 250, 210, 85, '104 CATALOG\n106 QUEUES\n122 MANIFEST')
    d.box(340, 250, 200, 85, '108\nSHARED STORE')
    d.arrow([(250, 205), (185, 250)])
    d.arrow([(290, 292), (340, 292)])
    d.box(90, 410, 440, 210, '')
    d.text(310, 436, '110 CONSUMER DEVICE')
    d.box(105, 475, 125, 85, '112\nPROGRESS\nMEMORY')
    d.box(255, 475, 115, 85, '114\nFRONTIER\nPROCESSOR')
    d.box(385, 475, 135, 85, '116\nPRESENTATION\nCONTROL')
    d.arrow([(440, 335), (440, 410)])
    d.arrow([(230, 517), (255, 517)])
    d.arrow([(370, 517), (385, 517)])
    d.box(100, 690, 180, 70, '118\nSYNC SERVICE')
    d.box(345, 690, 180, 70, '120\nBACKUP STORE')
    d.arrow([(190, 620), (190, 690)])
    d.arrow([(280, 725), (345, 725)])
    d.end()

    # FIG. 2: shared locations and scalar consumer state.
    d.start(2)
    d.box(85, 125, 455, 240, '')
    d.text(312, 153, '200 CATALOG ENTRY')
    d.box(110, 175, 405, 50, '202 CANONICAL IDENTIFIER: x')
    d.box(110, 250, 405, 95, '204 LOCATION SET\n(A, 1)\n(B, 2)')
    d.text(312, 419, '206 QUEUE RECORDS')
    d.box(100, 445, 430, 155, '')
    d.text(140, 470, '208')
    d.text(348, 470, '210')
    d.line([(180, 445), (180, 600)])
    d.line([(100, 487), (530, 487)])
    d.line([(100, 544), (530, 544)])
    d.text(140, 522, 'A')
    d.text(348, 522, '1:x    2:y    3:z')
    d.text(140, 579, 'B')
    d.text(348, 579, '1:w    2:x    3:z')
    d.box(100, 635, 430, 120, '212 CURSOR MAP\n214 C(A) = 1; C(B) = 0\n216 NAMESPACE, EPOCH\n218 (1, 1), (2, 0)')
    d.end()

    # FIG. 3: deferred cross-queue operation at the next target position.
    d.start(3)
    for y, text in [(120, '300 ACCEPT\nORIGIN HANDLING'),
                    (185, '302 ADVANCE\nORIGIN CURSOR'),
                    (250, '304 LEAVE OTHER\nCURSORS UNCHANGED'),
                    (335, '306 READ NEXT\nTARGET POSITION'),
                    (400, '308 RESOLVE\nSHARED LOCATIONS')]:
        d.box(180, y, 240, 50, text)
    for a, b in [(170, 185), (235, 250), (300, 335), (385, 400), (450, 465)]:
        d.arrow([(300, a), (300, b)])
    d.diamond(190, 465, 220, 80, '310\nCOVERED?')
    d.box(85, 590, 205, 65, '312 ADVANCE\nTARGET CURSOR')
    d.box(335, 590, 205, 65, '314 PRESENT\nUNHANDLED ITEM')
    d.arrow([(190, 505), (187, 505), (187, 590)])
    d.text(149, 548, 'YES')
    d.arrow([(410, 505), (437, 505), (437, 590)])
    d.text(464, 548, 'NO')
    d.arrow([(85, 622), (78, 622), (78, 360), (180, 360)])
    d.box(335, 700, 205, 50, '316 WAIT FOR\nHANDLING EVENT')
    d.arrow([(437, 655), (437, 700)])
    d.end()

    # FIG. 4: an uncovered gap cannot be crossed to a later duplicate.
    d.start(4)
    d.text(95, 155, '400 A', align='left')
    for i, v in enumerate(['1:x', '2:y', '3:z']):
        d.box(160+90*i, 175, 90, 50, v, hatch=i==0)
    d.text(295, 253, 'C(A) = 1')
    d.text(95, 290, '402 B', align='left')
    for i, v in enumerate(['1:w', '2:x', '3:z']):
        d.box(160+90*i, 310, 90, 50, v)
    d.line([(160, 300), (160, 370)], dashed=True)
    d.text(127, 345, '404')
    d.text(295, 389, 'C(B) = 0')
    d.text(295, 447, 'AFTER w HANDLED')
    for i, v in enumerate(['1:w', '2:x', '3:z']):
        d.box(160+90*i, 470, 90, 50, v, hatch=i==0)
    d.line([(250, 460), (250, 530)], dashed=True)
    d.text(295, 548, 'C(B) = 1')
    d.text(295, 617, 'AFTER x ABSORBED')
    for i, v in enumerate(['1:w', '2:x', '3:z']):
        d.box(160+90*i, 640, 90, 50, v, hatch=i<2)
    d.line([(340, 630), (340, 700)], dashed=True)
    d.text(490, 712, '406')
    d.arrow([(467, 706), (340, 706), (340, 690)])
    d.text(295, 723, 'C(B) = 2; z REMAINS UNHANDLED')
    d.end()

    # FIG. 5: candidate scanning does not establish durable progress.
    d.start(5)
    d.box(80, 155, 210, 95, '500 DISPOSABLE\nSCAN STATE')
    d.box(335, 155, 205, 95, '502 PENDING\nCANDIDATES')
    d.box(145, 345, 300, 95, '504 ORIGIN RECEIPT\nSESSION | QUEUE\nPOSITION | ITEM KEY')
    d.arrow([(185, 250), (245, 345)])
    d.arrow([(437, 250), (355, 345)])
    d.box(145, 495, 300, 60, '506 VALIDATE\nSESSION AND ORIGIN')
    d.arrow([(295, 440), (295, 495)])
    d.box(145, 595, 300, 60, '508 VERIFY\nINTERVENING POSITIONS')
    d.arrow([(295, 555), (295, 595)])
    d.box(145, 700, 300, 50, '510 DURABLE\nCURSOR COMMIT')
    d.arrow([(295, 655), (295, 700)])
    d.end()

    # FIG. 6: immutable artifacts precede activation of their manifest.
    d.start(6)
    rows = [(130, '600 BUILD\nSTABLE LEDGER'),
            (230, '602 GENERATE\nCOMPATIBLE ARTIFACTS'),
            (330, '604 UPLOAD\nREFERENCED ARTIFACTS'),
            (430, '606 ACTIVATE\nMANIFEST LAST'),
            (565, '608 PIN\nREADER SNAPSHOT'),
            (675, '610 RETRIEVE\nCOMPATIBLE ARTIFACTS')]
    for y, text in rows:
        d.box(160, y, 280, 60, text)
    for (y1, _), (y2, _) in zip(rows, rows[1:]):
        d.arrow([(300, y1+60), (300, y2)])
    d.end()

    # FIG. 7: compatible MAX, conditional write, and reset protection.
    d.start(7)
    d.box(80, 140, 210, 115, '700 DEVICE MAP\nNAMESPACE, EPOCH\nA:3, B:1')
    d.box(330, 140, 210, 115, '702 DEVICE MAP\nNAMESPACE, EPOCH\nA:1, B:2')
    d.arrow([(185, 255), (185, 295), (285, 295), (285, 330)])
    d.arrow([(435, 255), (435, 295), (285, 295)])
    d.diamond(175, 330, 220, 95, '704\nCOMPATIBLE?')
    d.box(430, 330, 110, 95, '712\nREJECT\nMAP')
    d.arrow([(395, 377), (430, 377)])
    d.text(412, 353, 'NO')
    d.box(165, 490, 240, 85, '706 MAX\nA:3, B:2')
    d.arrow([(285, 425), (285, 490)])
    d.text(318, 459, 'YES')
    d.box(155, 620, 260, 65, '708 CONDITIONAL\nBACKUP WRITE')
    d.arrow([(285, 575), (285, 620)])
    d.box(85, 720, 280, 50, '710 RESET\nNEW EPOCH, EMPTY MAP')
    d.arrow([(210, 720), (210, 685)])
    d.end()

    # FIG. 8: safe retirement is sequential, never circular.
    d.start(8)
    d.box(165, 130, 270, 60, '800 SELECT\nRETIREMENT CANDIDATE r')
    d.box(165, 235, 270, 65, '802 ENUMERATE\nITEMS IN PREFIX OF r')
    d.arrow([(300, 190), (300, 235)])
    d.diamond(145, 345, 310, 100, '804 EVERY ITEM\nCOVERED WITHOUT r?')
    d.arrow([(300, 300), (300, 345)])
    d.box(85, 520, 205, 65, '806 REMOVE r')
    d.box(335, 520, 205, 65, '808 RETAIN r')
    d.arrow([(145, 395), (125, 395), (125, 520)])
    d.text(100, 459, 'YES')
    d.arrow([(455, 395), (490, 395), (490, 520)])
    d.text(517, 459, 'NO')
    d.box(165, 675, 270, 65, '810 REPEAT WITH\nCURRENT REMAINING MAP')
    d.arrow([(187, 585), (187, 625), (270, 625), (270, 675)])
    d.arrow([(437, 585), (437, 625), (330, 625), (330, 675)])
    d.arrow([(165, 707), (78, 707), (78, 160), (165, 160)])
    d.end()

    # FIG. 9: complete source/topic queues and a separate conjunction prefix.
    d.start(9)
    d.box(155, 125, 290, 60, '900 SOURCE AND FORMAT\nPARTITIONS')
    d.box(80, 245, 210, 65, '902 TOPIC UNION\nA OR B')
    d.box(330, 245, 210, 65, '904 EMPTY TOPICS\nSELECT All')
    d.arrow([(300, 185), (300, 215), (185, 215), (185, 245)])
    d.arrow([(300, 215), (435, 215), (435, 245)])
    d.box(155, 365, 290, 60, '906 COMPLETE\nELIGIBLE QUEUES')
    d.arrow([(185, 310), (185, 340), (300, 340), (300, 365)])
    d.line([(435, 310), (435, 340), (300, 340)])
    d.box(155, 480, 290, 60, '908 COVERAGE AND\nRESERVATION CHECK')
    d.arrow([(300, 425), (300, 480)])
    d.box(80, 600, 210, 65, '910 BROADER A QUEUE\n1:u | 2:v')
    d.box(330, 600, 210, 65, '912 A AND B QUEUE\n1:v')
    d.text(185, 700, 'C(A)=2 IS UNSAFE')
    d.text(185, 725, 'u REMAINS UNHANDLED')
    d.box(330, 705, 210, 50, '914 SEPARATE PREFIX\nC(A AND B)=1')
    d.arrow([(435, 665), (435, 705)])
    d.end()

    # FIG. 10: append versus new membership; the clocks are distinct.
    d.start(10)
    d.text(300, 150, '1000 EXISTING NORMAL A')
    for i, v in enumerate(['1:x', '2:y', '3:z']):
        d.box(145+105*i, 175, 105, 50, v, hatch=i==0)
    d.text(240, 260, '1006 C(A)=1')
    d.text(465, 260, '1002')
    d.arrow([(455, 250), (408, 225)])
    d.text(300, 345, '1004 NEW PRIORITY B')
    for i,v in enumerate(['1:z','2:x']):
        d.box(195+105*i, 375, 105, 50, v)
    d.text(300, 455, 'C(B)=0')
    d.text(300, 495, 'z UNSEEN; x COVERED')
    d.box(80, 590, 210, 125, '1008 RECENT BATCH\nFIRST PUBLICATION\nWINDOW')
    d.box(330, 590, 210, 125, '1010 PRIORITY\nONE-TIME ADMISSION\nNO LIVE REORDERING')
    d.end()

    # FIG. 11: exhaustion is gated; new snapshots return to unseen discovery.
    d.start(11)
    d.box(180, 120, 230, 50, '1100 SELECTED\nDISCOVERY')
    d.diamond(185, 190, 220, 70, '1102\nPENDING?')
    d.arrow([(295, 170), (295, 190)])
    d.arrow([(185, 225), (105, 225), (105, 145), (180, 145)])
    d.text(135, 213, 'YES')
    d.box(180, 300, 230, 50, '1104 MATCHING\nIF NEEDED')
    d.arrow([(295, 260), (295, 300)])
    d.text(328, 282, 'NO')
    d.box(180, 380, 230, 50, '1106 EXPLORE\nIF NEEDED')
    d.arrow([(295, 350), (295, 380)])
    d.diamond(185, 460, 220, 70, '1108\nEXHAUSTED?')
    d.arrow([(295, 430), (295, 460)])
    d.arrow([(185, 495), (105, 495), (105, 405), (180, 405)])
    d.text(135, 485, 'NO')
    d.box(180, 580, 230, 50, '1110 REPLAY\nNO CURSOR WRITES')
    d.arrow([(295, 530), (295, 580)])
    d.text(328, 556, 'YES')
    d.diamond(195, 690, 200, 70, '1112\nNEW REVISION?')
    d.arrow([(295, 630), (295, 690)])
    d.box(445, 655, 95, 90, '1114\nREBUILD\nREADER\nRETAIN C')
    d.arrow([(395, 725), (445, 725)])
    d.text(420, 709, 'YES')
    d.arrow([(195, 725), (78, 725), (78, 605), (180, 605)])
    d.text(135, 711, 'NO')
    d.arrow([(492, 655), (550, 655), (550, 145), (410, 145)])
    d.end()

    # FIG. 12: screening/refill and durable acknowledgement are separate paths.
    d.start(12)
    d.box(155, 125, 290, 50, '1200 COMPATIBLE\nSHARED ARTIFACTS')
    d.box(80, 215, 210, 65, '1202 LOCAL\nPREFIX ENDPOINTS C')
    d.box(330, 215, 210, 65, '1204 SCAN S\nNEXT max(S,C) + 1')
    d.arrow([(300, 175), (300, 195), (435, 195), (435, 215)])
    d.arrow([(290, 247), (330, 247)])
    d.diamond(185, 325, 230, 80, '1206 COVERED\nOR RESERVED?')
    d.arrow([(435, 280), (435, 310), (300, 310), (300, 325)])
    d.box(80, 440, 210, 50, '1208 EXCLUDE\nFROM BUFFER')
    d.box(330, 440, 210, 50, '1210 RESERVE\nUNIQUE CANDIDATE')
    d.arrow([(185, 365), (160, 365), (160, 440)])
    d.text(125, 408, 'YES')
    d.arrow([(415, 365), (445, 365), (445, 440)])
    d.text(480, 408, 'NO')
    d.diamond(205, 530, 190, 75, '1212 TARGET\nOR STOP?')
    d.arrow([(185, 490), (185, 515), (300, 515), (300, 530)])
    d.line([(435, 490), (435, 515), (300, 515)])
    d.box(435, 530, 105, 75, '1214\nRETURN /\nPAUSE')
    d.arrow([(395, 567), (435, 567)])
    d.text(415, 548, 'YES')
    d.box(80, 530, 100, 75, '1216\nREAD\nMORE')
    d.arrow([(205, 567), (180, 567)])
    d.text(193, 548, 'NO')
    d.arrow([(80, 567), (74, 567), (74, 195), (345, 195), (345, 215)])
    d.text(305, 641, 'SEPARATE COMMIT PATH', bold=True)
    d.box(80, 665, 140, 60, '1218 ACCEPT\nHANDLING')
    d.box(245, 665, 145, 60, '1220 VERIFY\nGAPS')
    d.box(415, 665, 125, 60, '1222 COMMIT\nPREFIX')
    d.arrow([(220, 695), (245, 695)])
    d.arrow([(390, 695), (415, 695)])
    d.box(140, 745, 260, 30, '1224 BATCH BACKUP')
    d.arrow([(478, 725), (478, 760), (400, 760)])
    d.end()
    d.save()


def build_cover(output, counts):
    doc = BaseDocTemplate(str(output), pagesize=A4, leftMargin=2.5*cm,
                          rightMargin=2*cm, topMargin=2.5*cm, bottomMargin=2*cm)
    frame = Frame(doc.leftMargin, doc.bottomMargin, W-doc.leftMargin-doc.rightMargin,
                  H-doc.topMargin-doc.bottomMargin, leftPadding=0, rightPadding=0)
    doc.addPageTemplates(PageTemplate(id='Cover', frames=[frame]))
    large = ParagraphStyle('CoverTitle', parent=HEADING, fontSize=19, leading=27,
                           spaceAfter=28, spaceBefore=18)
    items = [Paragraph('CANADIAN PATENT APPLICATION DRAFT', HEADING),
             Paragraph(escape(TITLE), large),
             Paragraph('Complete review copy | Prepared 9 October 2026', BODY),
             Spacer(1, 22),
             Paragraph('Status: drafted; not filed.', HEADING),
             Paragraph('Inventor and applicant legal names, addresses, entitlement, and any priority information remain to be confirmed in the filing worksheet.', BODY),
             Spacer(1, 18),
             Paragraph('Included application parts', HEADING),
             Paragraph(f'Abstract; description ({counts["description"]} pages); 20 claims ({counts["claims"]} pages); {DRAWING_SHEETS} drawing sheets.', BODY),
             Paragraph('This combined copy is for review. The separate abstract, description, claims, and drawings exports are the proposed upload parts. The present cover and the internal review worksheets are not application parts.', BODY),
             Spacer(1, 18),
             Paragraph('Review focus', HEADING),
             Paragraph('Prefix-only durable consumption state; cross-queue proof reuse; speculative screening with gap-safe commitment; pending deduplication; client-controlled refill from shared artifacts; compatible new queues and batched progress backup.', BODY),
             Paragraph('Compiled topic conjunctions, new frozen exact-sort batches, and safe retirement are proposed variants. Packed codecs are benchmark-only prototypes; website persistence remains JSON. Comparative results include unfavorable workloads and are local synthetic evidence. No patentability or grant conclusion is asserted.', BODY)]
    doc.build(items)


def verify():
    paragraphs = re.findall(r'^\[(\d{4})\]', (SOURCES/'description.md').read_text(), re.M)
    assert [int(p) for p in paragraphs] == list(range(1, len(paragraphs)+1))
    claims = re.findall(r'^(\d+)\. (.+)$', (SOURCES/'claims.md').read_text(), re.M)
    assert [int(n) for n, _ in claims] == list(range(1, 21))
    for n, text in claims:
        assert text.endswith('.') and text.count('.') == 1, f'Claim {n} must be one sentence'
        for ref in re.findall(r'claim (\d+)', text):
            assert 1 <= int(ref) < int(n), (n, ref)
    abstract = re.sub(r'^# ABSTRACT\s*', '', (SOURCES/'abstract.md').read_text()).strip()
    words = len(abstract.split())
    assert words <= 150, words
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
            assert all(re.search(rf'\b{n}\. ', text) for n in range(1, 21))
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
    claim_pages = build_text('claims.md', PDFS/'claims.pdf', start=description_pages+1)
    build_text('abstract.md', PDFS/'abstract.pdf', numbered=False)
    build_drawings(PDFS/'drawings.pdf')
    with TemporaryDirectory(prefix='ixrobotshow-patent-') as temp:
        cover = Path(temp)/'cover.pdf'
        build_cover(cover, {'description': description_pages, 'claims': claim_pages})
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
