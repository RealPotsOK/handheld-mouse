# Comparative local benchmark

Prepared 2026-10-09. Internal evidence aid; not an application part. Results come from `../tools/compare-consumption-state.mjs` using the actual compiler, reader and coverage function, with explicit baseline models.

## Workload and correctness

The fixed fixture has 10,000 canonical items, 94 shared queues, 82,500 shared memberships, and 5,243,227 uncompressed shared-artifact bytes. Queue positions and identities are stable. The traces use Normal descriptors to isolate sequential progress; the compiler also publishes Recent memberships, which the eager model materializes.

The three traces replay the same accepted origin events into an ID set, exact bitmap and eager per-queue interval model. Each checks coverage of every canonical item against a separate ground-truth handled set. There are zero false suppressions, zero lost handled proofs, and no emitted repeats in these retained-proof traces. They do not exceed the retention bound or model arbitrary out-of-order acknowledgements.

## Measured serialized state

Values below include compatibility metadata. JSON is measured UTF-8 data, not estimated database overhead.

| Trace | Handled items | Retained cursors | Cursor JSON | Eager-range JSON | ID-set JSON | Base64 bitmap JSON |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| sequential-common-prefix | 2000 | 2 | 167 B | 1,872 B | 10,120 B | 1,803 B |
| primary-queue-with-fragmented-target-occurrences | 2500 | 3 | 212 B | 175,059 B | 12,342 B | 1,803 B |
| many-queues-with-short-visits | 47 | 47 | 2,132 B | 6,157 B | 324 B | 1,803 B |

The fragmented trace is favorable to cursors; the short-visit trace is unfavorable to the deployed JSON representation. A compact ID set is substantially smaller there. Cursor count grows with visited segments/generations and is not a fixed count of topic names.

The eager range model marks every cataloged occurrence on a first canonical handling, merges adjacent intervals, and stores explicit endpoint pairs. A reader with fewer subscribed groups, a lazy policy, implicit prefix starts, or a more efficient compression format can have different costs. This is an implemented baseline, not an emulation of every newsreader.

## Benchmark-only binary encodings

All codecs include a common 40-byte namespace/epoch/revision/count header and are round-trip checked. Cursor records use two uint32 values. Range records use uint32 queue/count fields and uint32 endpoint pairs. ID records use uint32; a uint64 variant is also measured. The bitmap is a dense 10,000-bit payload. Record kind is supplied out of band to the decoder. These prototypes are not website storage or lower bounds over all possible encodings.

| Trace | Cursors | Ranges | uint32 IDs | uint64 IDs | Bitmap |
| --- | ---: | ---: | ---: | ---: | ---: |
| sequential-common-prefix | 56 B | 584 B | 8,040 B | 16,040 B | 1,290 B |
| primary-queue-with-fragmented-target-occurrences | 64 B | 140,824 B | 10,040 B | 20,040 B | 1,290 B |
| many-queues-with-short-visits | 416 B | 2,504 B | 228 B | 416 B | 1,290 B |

## State mutation work

A logical mutation is an in-memory endpoint, interval-membership or bit/set change. It is not a file write, transaction or HTTP request. All representations can batch persistence.

| Trace | Origin cursor mutations | Deferred cursor mutations during scan | Eager target occurrence mutations | Stored intervals |
| --- | ---: | ---: | ---: | ---: |
| sequential-common-prefix | 2,000 | 0 | 14,500 | 34 |
| primary-queue-with-fragmented-target-occurrences | 2,500 | 0 | 21,872 | 17,504 |
| many-queues-with-short-visits | 47 | 24 | 357 | 214 |

Origin events changed no other queue endpoints in all three traces. Deferred work remains: the short-visit trace includes covered-prefix absorption while scanning. Eventually traversing every queue can add many more target inspections and mutations.

## Lookup and artifact costs

Local timing is a warm all-canonical coverage pass, not latency to construct or deliver 100 fresh videos. Six passes are run, the first discarded, and the median of five reported. The comparisons do not time serialization, all compiler work, browser rendering, network or database execution. Baseline implementations and JavaScript runtime behavior affect the result.

| Trace | Cursor lookup | Range lookup | ID lookup | Bitmap lookup |
| --- | ---: | ---: | ---: | ---: |
| sequential-common-prefix | 10.216 ms | 1.349 ms | 0.407 ms | 0.178 ms |
| primary-queue-with-fragmented-target-occurrences | 8.51 ms | 3.137 ms | 0.286 ms | 0.096 ms |
| many-queues-with-short-visits | 10.586 ms | 1.805 ms | 0.221 ms | 0.108 ms |

These timings show additional cursor/location lookup work and do not support a universal CPU advantage. A modeled repository cache counts decoded-artifact misses and their uncompressed source bytes. It uses shared bundle/catalog requests and a 100-artifact bound; manifest/index bytes are excluded. The counters are not actual HTTP traffic or comparative traffic for the other state models.

| Trace | Artifact cache misses | Uncompressed artifact bytes | Entry inspections |
| --- | ---: | ---: | ---: |
| sequential-common-prefix | 42 | 975,286 | 2,000 |
| primary-queue-with-fragmented-target-occurrences | 203 | 4,830,072 | 2,500 |
| many-queues-with-short-visits | 59 | 490,722 | 71 |

## Additional verified cases

- Later publication allocates 24 queues and changes zero existing consumer records. A specified eager historical backfill would mark 12,186 occurrences; lazy range, ID and bitmap designs need not perform that backfill. A new first-position item blocks a thousand-entry queue despite 999 covered items following it, then accepted handling permits their absorption.
- The U/V/X/W/Y example screens X using A's committed proof while B stays at zero. It buffers U/V/W, continues to Y for a fourth unique candidate, rejects acknowledgement across the gap, and commits the verified prefix only after handling. A separate all-unhandled overlapping selection buffers each canonical item once.
- Compatible production MAX merge represents the union of 4,000 handled items through 5 retained endpoints, checked against every catalog item.
- A separate valid one-item-per-queue retention model begins with 600 proofs. Production bounded pruning retains 534 and loses 66 unique proofs, allowing repeats. An unhandled canonical item is not falsely covered.

## Architecture evidence and remaining measurement boundary

The focused public-route test rejects any D1 access even when the request carries a session cookie, and the sync-gate test verifies that new views do not require per-video remote writes. These are code/fixture assertions, not measured server CPU savings relative to a deployed alternative. Client execution and common caching can also be combined with other state representations.

Further comparisons can measure compressed/optimized representations, subscription-limited and lazy ranges, actual cold/warm browser decode and refill cost, HTTP compression, long-lived tiny queue generation, sync payloads across real delivery traces, and client/server execution using the same state model. No production measurements are invented.

## Reproduce

```sh
node --experimental-strip-types docs/patent/v1/canadian-application/tools/compare-consumption-state.mjs > docs/patent/v1/canadian-application/qa/comparative-evidence.txt
```

Recorded runtime: v24.19.0 on darwin/arm64. Source SHA-256 digests and full qualifications are in `../qa/comparative-evidence.json`. Byte and operation counts are deterministic; timings may change.
