#!/usr/bin/env python3
"""Check and render the five patent PDFs; visual inspection remains required."""
from pathlib import Path
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess

import pdfplumber
from pypdf import PdfReader
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / 'sources'
PDFS = ROOT / 'pdfs'
SUPPORTING = ROOT / 'supporting'
RENDERS = Path('/tmp/ixrobotshow-patent-frontier-refill-qa')
PARTS = ['abstract', 'description', 'claims', 'drawings']
ALL = [*PARTS, 'review-copy']
REFS = [*range(100,123,2), *range(200,219,2), *range(300,317,2),
        *range(400,407,2), *range(500,511,2), *range(600,611,2),
        *range(700,713,2), *range(800,811,2), *range(900,915,2),
        *range(1000,1011,2), *range(1100,1115,2), *range(1200,1225,2)]


def main():
    record=json.loads((ROOT/'qa'/'verification.json').read_text())
    layout=[]
    sources=[]
    description_pages=len(PdfReader(PDFS/'description.pdf').pages)
    for part in PARTS:
        reader=PdfReader(PDFS/f'{part}.pdf')
        lines=[]
        for i,page in enumerate(reader.pages,1):
            page_lines=page.extract_text().splitlines()
            if part in ['description','claims']:
                expected=i+(description_pages if part=='claims' else 0)
                assert page_lines[0]==str(expected),(part,i,'page numbering')
                page_lines=page_lines[1:]
            lines.extend(page_lines)
        text=re.sub(r'\s+',' ', ' '.join(lines)).strip()
        if part!='drawings':
            for block in re.split(r'\n\s*\n',(SOURCES/f'{part}.md').read_text().strip()):
                block=re.sub(r'^#{1,3} ', '', block)
                block=re.sub(r'\s+',' ',block).strip()
                assert block in text,(part,block[:70])
            sources.append(part)
        with pdfplumber.open(PDFS/f'{part}.pdf') as pdf:
            for i,page in enumerate(pdf.pages,1):
                chars=page.chars
                bounds=(min(c['x0'] for c in chars),min(c['top'] for c in chars),
                        max(c['x1'] for c in chars),max(c['bottom'] for c in chars))
                ml,mt,mr,mb=((2.5,2.5,1.5,1) if part=='drawings' else (2.5,2,2,2))
                unit=72/2.54
                assert bounds[0]>=ml*unit-.1 and bounds[1]>=mt*unit-.1
                assert bounds[2]<=page.width-mr*unit+.1 and bounds[3]<=page.height-mb*unit+.1
                sizes=sorted({round(c['size'],2) for c in chars})
                assert min(sizes)>=(14 if part=='drawings' else 12)
                layout.append({'part':part,'page':i,'text_bounds_pt':[round(v,2) for v in bounds],
                               'font_sizes_pt':sizes})
    desc=(SOURCES/'description.md').read_text()
    draw_text=' '.join(p.extract_text() for p in PdfReader(PDFS/'drawings.pdf').pages)
    actual_refs={int(n) for n in re.findall(r'\b\d{3,4}\b',draw_text)}
    assert actual_refs==set(REFS),(actual_refs-set(REFS),set(REFS)-actual_refs)
    for ref in REFS:
        assert re.search(rf'\b{ref}\b',desc),ref
    para_count=record['description_paragraphs']
    for path in [SUPPORTING/'claim-support.md',SUPPORTING/'feed-disclosure-audit.md']:
        for ref in re.findall(r'\[(\d{4})\]',path.read_text()):
            assert 1<=int(ref)<=para_count,(path,ref)
    (ROOT/'qa'/'layout-checks.json').write_text(json.dumps(layout,indent=2)+'\n')
    RENDERS.mkdir(exist_ok=True)
    # Remove stale renders only, so shorter rebuilt parts cannot reuse old pages.
    for part in ALL:
        directory=RENDERS/part
        if directory.exists():
            for stale in directory.glob('page-*.png'):
                stale.unlink()
    cache=RENDERS/'cache';cache.mkdir(exist_ok=True)
    env={**os.environ,'XDG_CACHE_HOME':str(cache)}

    def render(part):
        directory=RENDERS/part;directory.mkdir(exist_ok=True)
        subprocess.run(['pdftoppm','-r','100','-png',str(PDFS/f'{part}.pdf'),
                        str(directory/'page')],check=True,env=env,
                       stdout=subprocess.PIPE,stderr=subprocess.PIPE)

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(render,ALL))
    review=sorted((RENDERS/'review-copy').glob('page-*.png'))
    parts=[p for name in PARTS for p in sorted((RENDERS/name).glob('page-*.png'))]
    assert len(review)==len(parts)+1
    for combined,part in zip(review[1:],parts):
        assert Image.open(combined).tobytes()==Image.open(part).tobytes(),(combined,part)
    for part,size,per_group,cols in [('drawings',(570,806),4,2),
                                   ('description',(350,495),6,3),
                                   ('claims',(450,637),4,2)]:
        files=sorted((RENDERS/part).glob('page-*.png'))
        for group in range(0,len(files),per_group):
            batch=files[group:group+per_group]
            rows=(len(batch)+cols-1)//cols
            sheet=Image.new('RGB',(cols*(size[0]+20),rows*(size[1]+35)),'#dddddd')
            drawing=ImageDraw.Draw(sheet)
            for i,path in enumerate(batch):
                im=Image.open(path).convert('RGB');im.thumbnail(size)
                x=(i%cols)*(size[0]+20)+10;y=(i//cols)*(size[1]+35)+25
                sheet.paste(im,(x,y));drawing.text((x,y-18),path.stem,fill='black')
            sheet.save(RENDERS/f'{part}-contact-{group//per_group+1}.png')
    record.update({'source_text_matches_pdf':sources,'reference_characters_verified':len(REFS),
                   'text_margin_and_font_checks_pages':len(layout),
                   'rendered_pages':len(review)+len(parts),
                   'review_matches_separate_part_renders':True,
                   'visual_review':'Pending inspection of these final renders'})
    record['pdf_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(PDFS.glob('*.pdf'))}
    scenario_log=(ROOT/'qa'/'feed-disclosure-scenarios.txt').read_text()
    assert scenario_log.count('PASS ')==5
    record['feed_disclosure_scenarios']={'passed':5,'log':'qa/feed-disclosure-scenarios.txt',
        'conjunction_status':'proposed data-model illustration, not shipped UI behavior'}
    comparison=json.loads((ROOT/'qa'/'comparative-evidence.json').read_text())
    assert len(comparison['scenarios'])==3
    for scenario in comparison['scenarios']:
        assert scenario['false_suppressions']==0 and scenario['handled_items_without_retained_proof']==0
        assert scenario['origin_target_cursor_mutations']==0
    assert comparison['new_queue']['consumer_records_changed_by_publication']==0
    assert comparison['prefetch_refill']['durable_target_cursor_before_handling']==0
    assert comparison['prefetch_refill']['pending_duplicate_copies']==0
    assert comparison['merge_retention']['exact_union_checked']
    assert comparison['merge_retention']['retention_model_lost_proofs']>0
    for path,digest in comparison['source_sha256'].items():
        assert hashlib.sha256((ROOT.parents[3]/path).read_bytes()).hexdigest()==digest,path
    values=[(s['state']['cursors']['json_bytes'],s['state']['ranges']['json_bytes'],
             s['state']['ids']['json_bytes'],s['state']['bitmap']['json_bytes']) for s in comparison['scenarios']]
    assert values==[(167,1872,10120,1803),(212,175059,12342,1803),(2132,6157,324,1803)],values
    record['comparative_evidence']={'scenarios':3,'log':'qa/comparative-evidence.json',
        'all_item_exactness_and_codec_roundtrips':'passed',
        'prefetch_refill_gap_pending_dedup_new_queue_MAX_retention':'passed'}
    (ROOT/'qa'/'verification.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps({key:record[key] for key in ['description_paragraphs','claims','drawing_sheets',
          'abstract_words','reference_characters_verified','rendered_pages','feed_disclosure_scenarios']},indent=2))
    print('Renders and contact sheets:',RENDERS)


if __name__=='__main__':
    main()
