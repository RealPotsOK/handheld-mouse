# GestureGame Canadian patent application

Working draft for review. Start with the [review copy](pdfs/review-copy.pdf) and the [filing plan](supporting/filing-plan.md). There are eight candidate claims focused on using independently clutched precision corrections to update a coarse motion mapping. The description also discloses a disturbance-compensation embodiment for a separate claim strategy discussion.

| Application part | Editable source | Review export |
| --- | --- | --- |
| Abstract | [Markdown](sources/abstract.md) | [PDF](pdfs/abstract.pdf) |
| Description | [Markdown](sources/description.md) | [PDF](pdfs/description.pdf) |
| Claims | [Markdown](sources/claims.md) | [PDF](pdfs/claims.pdf) |
| Drawings | [Python](tools/build_package.py) | [PDF](pdfs/drawings.pdf) |

The [raw disclosure](../raw/GestureGame_Documentation_Package_v1/) contains the technical baseline and proposed validation work. The [filing plan](supporting/filing-plan.md) records open decisions and the source map.

## Rebuild and check

From this directory, run the scripts with a Python environment containing ReportLab, pypdf, pdfplumber and Pillow. The verifier also uses Poppler's `pdftoppm`.

```sh
python tools/build_package.py
python tools/verify-package.py
```

The verifier compares source text with the PDF parts, checks pagination, text margins, font sizes and figure references, and renders the package to a temporary directory for visual review. Results are recorded in [verification.json](qa/verification.json).
