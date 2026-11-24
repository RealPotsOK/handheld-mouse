# Evidence and prior-art notes

Prepared 2026-10-09. Internal assessment, not application text, an exhaustive search, or an opinion that a patent will be granted. Earlier assessment PDFs are research inputs; the verified source disclosures and repository behavior govern this draft.

## Innovation position

The strongest proposed distinction is the combination of stable shared item locations, a consumer map of fully handled continuous prefixes, an origin handling update that leaves other occurrence cursors unchanged, and later absorption of the occurrence only as the target frontier reaches it and obtains a covering witness from another queue. No sparse consumer-specific distant occurrence mark or persistent per-item consumption lookup is needed for that operation.

Individual ingredients are established. Deferred updates alone are insufficient: Gnus propagates marks on group exit, and Mozilla's historical discussion proposes destination-time checking. Newsclip combines a last-processed value with read lists/bitmaps in its inspected .newsrc path. The distinction must concern the complete prefix-only consumption representation, absent sparse occurrence marks, and justified consecutive commitment. A naive conversion of ranges to a high-water cursor can cross unhandled gaps, but demonstrating that faulty conversion does not by itself establish non-obviousness.

The supplied architectural notes correctly separate early buffer suppression from durable commitment. The current reader scans at `max(scan, cursor) + 1`, and can suppress a covered occurrence before a preceding pending gap is handled. The revised core claims permit verified-run commitment, while claims 4, 8, 17 and 18 develop speculative scan state, pending uniqueness, replenishment, and work limits. Claims do not require every candidate to be generated at exactly `cursor + 1`.

## Verified sources and material risks

| Source | Relevant disclosure | Implication |
| --- | --- | --- |
| [RFC 1036, section 2.2.13](https://datatracker.ietf.org/doc/html/rfc1036#section-2.2.13) and [RFC 5536, section 3.2.14](https://datatracker.ietf.org/doc/html/rfc5536#section-3.2.14) | Xref associates an article with group/number locations and supports avoiding repeated processing | Multiple canonical locations and cross-queue duplicate knowledge are not the novelty position |
| [Gnus cross-post handling](https://www.gnus.org/manual/gnus_58.html), [Gnus information model](https://www.gnus.org/manual/big-gnus.html), and [duplicate suppression](https://www.gnu.org/software/emacs/manual/html_node/gnus/Duplicate-Suppression.html) | Cross-reference read marking on summary/group exit, read ranges, optional Message-ID cache | Do not claim all earlier methods eagerly update on every item event, or confuse sparse ranges with continuous prefixes |
| [Newsclip source, December 1989](https://mirrors.nycbug.org/pub/The_Unix_Archive/Unix_Usenet/comp.sources.misc/1989-December/000365.html) | Last-processed value, read-list/bitmap conversions and crosspost marking in the inspected .newsrc path | Do not claim earlier systems lacked both sequential progress and Xref; alternate modes remain unaudited |
| [Mozilla Bug 43278, comment 32](https://bugzilla.mozilla.org/show_bug.cgi?id=43278#c32) | Destination-time checking proposed at crossposted-header download | Later checking alone is not the distinction; compare durable state and commitment rules |
| [Apache KafkaConsumer API](https://kafka.apache.org/41/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html) | Separate retrieval position and committed offset for ordered partitions | Scalar progress and scan/commit separation are established; combine-with-cross-reference obviousness is significant |
| [CN108133031B](https://patents.google.com/patent/CN108133031B/en) and its 2018 A publication | Per-user Redis Bloom state and iterative candidate filtering/replenishment | Refill alone is established; compare exact prefix coverage and shared client architecture rather than infer branches from inconsistent translation |
| [WO 2004/075466 A2](https://patents.google.com/patent/WO2004075466A2/en) | Category last-read progress for individualized information delivery | Broad category progress or state reduction claims would be vulnerable |
| [US 8,849,958 B2](https://patents.google.com/patent/US8849958B2/en) | Previously played determination and replacement in a topic stream | Suppressing already played content is established; focus on state and update mechanics |
| [US 8,868,481 B2](https://patents.google.com/patent/US8868481B2/en) | Same target video and ordering relationships across playlists | Multi-playlist membership alone is not a defensible novelty claim |

The source/operation correspondence and remaining search boundary are recorded in `prior-art-operation-matrix.md`. Reviewed passages did not establish the complete claimed arrangement in one disclosure. This is a limited finding, not proof of novelty; neither report's risk ratings are adopted as probabilities. Earlier publications, code, or claims could still disclose it. Worldwide public information matters to Canadian novelty and obviousness. [Patent Act section 28.2](https://laws-lois.justice.gc.ca/eng/acts/P-4/section-28.2.html), [section 28.3](https://laws-lois.justice.gc.ca/eng/acts/P-4/section-28.3.html).

For Canadian software-related subject matter, the March 2026 notice addresses whether computer operation is improved and warns that merely naming a computer may be insufficient. The draft therefore describes actual shared storage, cursor memory, comparisons, writes, and batched synchronization rather than relying on a recommendation benefit or on a storage-medium preamble alone. Whether that meets the legal standard remains open. [CIPO March 2026 practice notice](https://ised-isde.canada.ca/site/canadian-intellectual-property-office/en/march-2026-practice-notice-patentable-subject-matter-under-patent-act).

No Canadian national-phase status or live-claim freedom-to-operate analysis was performed for the cited patent families. A patentability search and a freedom-to-operate assessment ask different questions.

## Implementation evidence

The prior review's focused command passed 21 tests:

```sh
node --experimental-strip-types --test tests/feed.test.ts tests/feed-backup.test.ts tests/feed-client.test.ts tests/bot/feed.test.ts
```

The same command was rerun for this revision; the latest output is in `../qa/feed-evidence.txt`. An earlier run reported 3,445 ms for the 10,000-item compilation-plus-playback model; durations vary and the log records the current run. This is local verification, not an examination result. Repository-wide checks recorded in `docs/reviews/SHARED_FEED_VERIFICATION.md` are earlier project verification and were not rerun for these document changes.

| Observation | Interpretation / limit |
| --- | --- |
| 10,000 generated items; 104 queues; 55 cursor keys; 2,552 serialized cursor-map bytes | One fixture consumed all items across filter/layer changes without repeats or false suppression; it stayed below the retirement bound |
| Approximately 5,227 KiB shared artifacts | Shared global storage, not a per-consumer cost and not measured bytes downloaded by each browser |
| The reported duration includes compilation plus simulated playback | Not a standalone compiler, browser latency, CDN, Worker, or production load result; see the log for run-specific time |
| Prefetch, stale origin, and unhandled gap checks | Guard against recording unseen buffered entries as handled |
| Stable append/priority memberships and expired Recent locations | Protect the meaning of retained cursors across compatible publication |
| Ownership, revision conflict, and reset checks | Protect backup identity and stale-reset handling; simultaneous offline presentation can still repeat |
| Public-read fixture throws on any D1 access | Verifies the public route does not require personalized database work; does not measure database CPU savings |

The current bounded map loses suppression proof when keys are discarded. MAX followed by insertion-order pruning is not generally commutative or associative. The draft makes the algebraic statement only for compatible unpruned maps. Proof-preserving retirement in claim 14 is proposed, not existing website behavior.

The feed-method enrichment adds five verified disclosure scenario groups in `../qa/feed-disclosure-scenarios.txt`, with the reproducible script `../tools/verify-feed-disclosures.mjs`. They check implemented Boolean selection, late new admissions, later priority locations, stability under score changes, and segment scheduling. The conjunction example tests a proposed shared-location model with the production coverage predicate and is not evidence of an implemented topic AND filter. Details and code correspondence are in `feed-disclosure-audit.md`; general filtering and ordering are not asserted as novel on their own.

## Unsupported estimates excluded from the application

The percentages and database speed ranges in `../compare.md` are estimates, not controlled measurements. A dense 10,000-item bitmap requires 1,250 raw bytes, less than this fixture's JSON cursor map before other metadata; this prevents a blanket claim that cursor maps always use fewer bytes. Comparing a hypothetical list of 5,000 64-bit identifiers (40,000 raw bytes) with 2,552 JSON bytes would also mix workload and representation assumptions.

Fifty-five fixed records each containing two 32-bit integers would have a 440-byte payload, excluding namespace, epoch, revision, framing, and other metadata. That old figure remains an estimate for the earlier fixture. The new comparative harness implements and round-trip checks prototype binary codecs with explicit overhead; these are not website persistence formats. CDN distribution can also be used by item sets or bitmaps, so all avoided backend reads cannot be attributed solely to the cursor algorithm.

## Comparative evidence added in this revision

`../tools/compare-consumption-state.mjs` uses the actual compiler, reader and coverage predicate for three synthetic traces and replays the same accepted events into eager range, item-set and exact bitmap models. It also verifies later queue publication and gap safety, buffered suppression/refill, pending canonical uniqueness, compatible MAX union, codec round trips, and loss of proof under bounded retirement. Results, runtime information and source SHA-256 digests are in `../qa/comparative-evidence.json`; `comparative-benchmark.md` explains the comparisons.

In the fragmented trace, 2,500 handled items used three endpoints, 212 bytes of JSON including epoch/revision fields, versus 17,504 intervals and 175,059 bytes in the specified eager range model. Origin handling mutated no other queue endpoints. The range policy marked every shared occurrence, not just a subset of subscriptions, and may overstate costs of readers using a different policy.

The short-visit trace is unfavorable to JSON cursors: forty-seven items through forty-seven queues used 2,132 bytes of endpoint state, compared with 324 bytes for an item set and 1,803 for a base64 bitmap. Warm canonical coverage checks were faster for the simpler item-set and bitmap models in this run. This is a state/write optimization and a work-allocation choice, not a universal CPU advantage.

The fixture's shared artifacts occupied 5,243,227 uncompressed bytes. Logical cache misses and source bytes are recorded separately from personalized state; they are not actual compressed HTTP traffic. Logical mutations are not disk transactions. No production Worker, browser, CDN or database latency benchmark was performed. The exact traces retain proof; the separate retention model loses sixty-six unique proofs, confirming that bounded pruning can allow repeats.

## Further evidence that would strengthen examination arguments

The implemented local comparisons cover exact state, logical mutations, lookup timing, simulated artifact caching, later membership and retention conditions. Further work can add compressed bitmaps, optimized/lazy range implementations, actual browser parsing and full refill latency, real compressed HTTP traffic, long-lived Recent-generation growth, and multi-device delivery traces. Hold representation and deployment architecture apart: compare state models under the same client architecture, and separately compare client versus server execution with the same state model. Batching can benefit all representations. No unperformed production measurements are included in the application.
