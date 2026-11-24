# Patent materials — v1

Version **v1** was organized on 2026-10-09 from the current draft and research files. The application text and all PDF contents are preserved; navigation and tool paths were updated for this location.

The current Canadian application draft is in [canadian-application](canadian-application/README.md). It contains 124 numbered description paragraphs, 20 claims, a 134-word abstract, twelve drawings, separate PDF application parts, and a combined review copy. The revision develops prefix-only durable state, speculative buffering, client-controlled refill, pending deduplication, compatible new queues, Boolean selection, and stable ordering/new-content mechanisms.

The original PDFs and comparisons are retained in [raw](raw/README.md). The application subfolder includes an operation-level prior-art matrix and reproducible comparative benchmark with favorable and unfavorable workloads. Evidence notes distinguish verified behavior, models and proposed alternatives. Inventor and applicant details still need to be completed; nothing has been filed.

| Folder or file | Purpose |
| --- | --- |
| [canadian-application](canadian-application/README.md) | Editable application sources, separate PDF parts, combined review copy and supporting analyses |
| [canadian-application/sources](canadian-application/sources/) | Description, claims and abstract in editable Markdown |
| [canadian-application/pdfs](canadian-application/pdfs/) | Separate application exports and the combined review copy |
| [canadian-application/supporting](canadian-application/supporting/) | Filing worksheet, claim support, implementation audit, prior-art analyses and benchmark summary |
| [canadian-application/tools](canadian-application/tools/) | PDF rebuild, document verification, feed scenario and benchmark scripts |
| [canadian-application/qa](canadian-application/qa/) | Recorded benchmark/test evidence, layout checks and verification results |
| [raw](raw/README.md) | Original disclosure, prior-art research, comparisons and earlier design notes |
| [version-manifest.json](version-manifest.json) | File inventory and SHA-256 hashes for the organized v1 baseline |

The earlier `_v2` and `_v3` filenames within `raw/` identify historical design notes; they are inputs to this v1 patent package. Rebuild commands in the application guide are run from the project root. QA scripts use the live project implementation, with its recorded source hashes available in the comparative evidence. Return to the [version index](../README.md) for later package versions.
