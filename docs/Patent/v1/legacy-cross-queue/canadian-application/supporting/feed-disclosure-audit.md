# Feed-method disclosure audit

Enriched on 2026-10-09 after checking the actual website implementation. This is an internal correspondence record, not an additional application part or a conclusion that every feature listed is novel.

## What deserved fuller disclosure

| Issue | Verified website behavior | Disclosure |
| --- | --- | --- |
| AND/OR | Source selection AND topic union; matching any selected tag; no selected tags means All; mutually exclusive provider/format partitions | [0072]-[0076], FIG. 9, claim 11 |
| Additional topic AND | Not implemented as a current topic-selection mode; runtime item filtering could hide a gap in a broader queue | Counterexample [0077]; proposed compiled conjunction [0078]-[0081], FIG. 9, claim 15 |
| new / For You | Normal/Recent/High blend with 12/5/3 layer opportunities, fallback, family rotation; no global newest-first promise | [0083]-[0086], claim 12 |
| Recent | Frozen new-admission batches; window uses batch publication time; expired locations still prove handling | [0084], [0087], [0091], FIG. 10 |
| top / Community picks | First publisher observation of active threshold eligibility, one-time admission; no live descending score sort | [0088]-[0090], FIG. 10, claim 12 |
| Segment ordering | Newest available family segment preferred; Recent equal-time segments use ascending identifiers, Normal/High descending identifiers; each has an independent cursor | [0085]-[0086], [0093] |
| New canonical item | Prior ledger determines freshness; append or allocate another segment; old cursors do not cover its new position | [0091]-[0093], FIG. 10, claim 6 |
| New location of an existing item | Later High admission adds a location to the same canonical key; prior handling can suppress the later occurrence | [0090], [0094], claim 9; core claims clarified to permit later assigned locations |
| Filter changes | Replace reader and transient state; retain progress; reject obsolete origins and in-flight generation responses | [0082], [0096] |
| New snapshot during replay or terminal discovery | Periodic/foreground revision check; refresh at a transition boundary; rebuild with retained progress | [0095]-[0096], FIG. 11 |
| Exhaustion | Pending reserved candidates gate transitions; a work-budget limit, partial empty page, or error is not exhaustion | [0097]-[0099], FIG. 11 |
| Replay | Last resort after unseen phases; shared Normal keys; ephemeral shuffle; playable/disabled checks; no cursor writes | [0100], FIG. 11 |
| Feed history | Reconstruct represented handled entries from shared catalog and cursors; newest ledger-key order; no actual viewing timeline | [0101] |
| Moderation and restore | Mutable overlay leaves ordinals unchanged; passed restored positions are not automatically rewound | [0044], [0102] |
| Mutable admission attributes | Submitted fields are immutable; score and overlay updates do not reshuffle existing queue positions | [0103] |
| Canonical equivalence | URL normalization and submission deduplication precede publisher key assignment; cross-provider reuploads are not automatically equivalent | [0104] |
| Bundles and chunks | A shared file may contain multiple logical queues or catalog entries; file retrieval does not imply handling any position | [0105] |
| Buffered early suppression | Scan at `max(scan,cursor)+1`; omit a covered later occurrence even while its acknowledgement fails on an earlier pending gap | [0038]-[0040], [0107]-[0109], claims 1, 4 and 5 |
| Pending canonical uniqueness | Disposable reservation map avoids buffering several unhandled occurrences of the same key; reservation is not consumption proof | [0108]-[0110], FIG. 12, claims 8, 17 and 18 |
| Frontend replenishment | Reader fills a target-sized output page through shared queue bundles and catalog chunks; cached continuation need not perform another network fetch | [0110]-[0114], FIG. 12, claims 8 and 17 |
| New queue without eager user backfill | Later compatible publication changes shared memberships and starts absent queue progress at zero; existing proof is reused when traversed | [0115], [0123], claim 9 |

## Code anchors

- `packages/shared/feed/compiler.ts`: `partitionFor`, fresh-record detection and batch-only sorting, `add`, sealed Recent batches, one-time High admission, historical catalog locations, active Recent indexes.
- `packages/shared/feed/reader.ts`: queue selection, mode schedules, descriptor tie ordering, family rotation, disposable scan and reservations, gap checks, and origin validation.
- `packages/shared/feed/discovery.ts`: selected/matching/explore phases, `pendingCount` gates, work continuation, and replay exhaustion checks.
- `apps/website/src/feed/client.ts`: source/format partition selection, pinned artifacts, Normal-key replay pools, public shared requests, and history reconstruction adapter.
- `apps/website/src/channel.ts` and `FilterPanel.tsx`: `new` is shown as For You; multiple topics are described as any selected tag; Recent and Community picks labels match admission policies.
- `apps/website/src/ImmersiveFeed.tsx`: generation/session replacement, old-reader acknowledgement guard, boundary-time buffered coverage recheck, manifest revision check, episode identity, manual/archive separation.
- `packages/shared/feed/historyPager.ts` and `replay.ts`: bounded history scanning and read-only replay state.
- `apps/website/worker/index.ts` and `docs/plans/SHARED_FEED.md`: immutable submitted fields, moderation overlay, and restore semantics.

An archive/search request uses its own `sort: 'new'` API route and does not provide automatic cursor proof. Its presentation ordering must not be confused with the automatic For You blend. The history view likewise orders by ledger key, not by a stored viewing timestamp.

## Why these details matter to the method

The interaction with the prefix invariant is the point to disclose. General AND/OR filters and sorting modes do not establish novelty by themselves. Selection must not hide an untreated position and then claim a continuous handled prefix. Scheduling may reorder which queue is visited, but it must not reinterpret positions already covered by a cursor. A new queue or later location must remain compatible with the canonical identity and its old proof.

The counterexample uses topic-A queue [u, v], where u is A-only and v has A and B. Filtering to A AND B and recording C(A)=2 after v would falsely suppress u on a later broader selection. A separate conjunction queue [v] with its own cursor avoids that error; shared locations allow later duplicate absorption in either direction. This extension is described concretely but is not represented as already shipped.

Exact continuously changing score order cannot reuse old ordinal meanings. A newly frozen rank batch is described as a proposed alternative with added shared memberships and cursor costs. No assertion is made that the current website supplies live ranking or arbitrary globally sorted playback.

## Verification of the added examples

`../tools/verify-feed-disclosures.mjs` passed five scenario groups using the real compiler, reader, and coverage function. The groups check source AND topic OR and empty All selection; late older-timestamp appends and publication-clock Recent batches; later priority membership, a preceding unhandled gap, falling scores, and catalog revisions; segment versus internal ordering; and the proposed conjunction example. The segment-order check supplies a Normal-only descriptor subset to isolate that layer's behavior; it does not claim a new Normal-only interface control. The conjunction case is a synthetic shared-location model, not a shipped topic AND implementation.

Output is retained in `../qa/feed-disclosure-scenarios.txt`. These checks supplement the earlier 21-test feed evidence; the unchanged website was not rebuilt or redeployed for this document update. PDF source matching, page numbers, margins, font sizes, drawing references, and render consistency are checked by `../tools/verify-package.py`; visual inspection follows rendering.

## Draft changes

The application now has 124 description paragraphs and twelve figures, with 20 claims. The independent claims explicitly describe durable prefix-only state and verified consecutive commitment while allowing speculative screening. Claims 8, 17 and 18 develop the shared-artifact client architecture and pending/refill rules; claim 9 develops new-queue reuse without eager historical user marks. Boolean, sorting, conjunction and publication disclosures are retained. Packed encodings in the new comparative harness are prototype evidence rather than website persistence formats.

`../tools/compare-consumption-state.mjs` checks three comparative traces with the actual reader/compiler plus explicit exact baselines, the supplied U/V/X/W buffered example and continuation to Y, pending duplicates across queues, later High publication, compatible MAX union, and loss of proof under bounded retirement. `comparative-benchmark.md` and `../qa/comparative-evidence.json` record measured sizes, logical operations, local timing, artifact-cache counters and their limits. These checks do not assert a production speed or bandwidth improvement.

Implemented features and proposed alternatives remain separate in `claim-support.md`. Inventor review is still required for the actual conception and inclusion of proposed conjunction, exact-sort batch, safe-retirement, and encoding alternatives. No website code was changed by this enrichment.
