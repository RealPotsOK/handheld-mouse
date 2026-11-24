# Prior-art operation matrix

Prepared 2026-10-09 for internal drafting. This is a limited source comparison, not an exhaustive novelty search or a freedom-to-operate opinion. A feature not established in an inspected passage may exist elsewhere. The two newly supplied assessments and the pasted architectural notes are research inputs; their novelty conclusions and numerical risk ratings are not adopted as facts.

## Verified source record

| Record | Inspected source / location | What the evidence supports | Limit |
| --- | --- | --- | --- |
| X1 | [RFC 1036, section 2.2.13](https://www.rfc-editor.org/rfc/rfc1036.html#section-2.2.13), December 1987 | One article has group/article-number locations | Format and intended use, not a complete consumer-state algorithm |
| X2 | [RFC 5536, section 3.2.14](https://www.rfc-editor.org/rfc/rfc5536.html#section-3.2.14), November 2009 | Xref locations are used to avoid processing crossposts repeatedly | Does not specify prefix-only durable user state |
| G1 | [Gnus group exit](https://gnus.org/manual/gnus_58.html), [ranges](https://www.gnu.org/software/emacs/manual/html_node/gnus/Ranges.html), [duplicate suppression](https://www.gnu.org/software/emacs/manual/html_node/gnus/Duplicate-Suppression.html) | Group-exit crosspost marking, read ranges, and an optional Message-ID cache | Current manuals alone do not fix every historical implementation date; batching is not immediate physical persistence |
| N1 | [Newsclip 1.1, part 8, nrc.c](https://mirrors.nycbug.org/pub/The_Unix_Archive/Unix_Usenet/comp.sources.misc/1989-December/000365.html), archive dated 20 December 1989 | `read_las` loads a last-processed value; `do_newsrc` traverses article positions and updates it; `kill_xrefs` sets other groups' bits and converts them to read lists | Inspected .newsrc path uses ranges/bitmaps alongside the last-processed value; all fifteen parts and alternate modes have not been audited |
| M1 | [Mozilla Bug 43278, comment 32](https://bugzilla.mozilla.org/show_bug.cgi?id=43278#c32), historical public discussion | Proposes checking other subscribed groups when a crossposted header is downloaded and updating read status; also discusses a global Message-ID index | A public proposal is relevant evidence even without proof of shipping; it does not establish the claimed prefix-only structure |
| K1 | [Apache KafkaConsumer API](https://kafka.apache.org/41/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html), position/committed-position explanation | Separate retrieved and committed positions, ordered-partition offsets, and controlled commits | Does not itself supply canonical cross-partition equivalence and cursor-witness transfer; offsets are not necessarily dense ordinals |
| B1 | [CN108133031A](https://patents.google.com/patent/CN108133031A/en), published 8 June 2018; [CN108133031B](https://patents.google.com/patent/CN108133031B/en), published 29 January 2021, candidate iteration and consumption-event passages | User-associated Redis Bloom-filter state, candidate iteration with count/work conditions, and later consumption-event processing | The English machine translation has inconsistent branch wording; it is not relied on for exact branch semantics or live legal status |

## Operations compared with the claimed combination

| Mechanism | Shared occurrence locations | Durable user representation | Later destination checking | Gap-safe transfer from another prefix | Pending uniqueness and shared-data refill |
| --- | --- | --- | --- | --- | --- |
| RFC Xref | Explicit | Not prescribed | Duplicate use contemplated | Not established in inspected sections | Not established |
| Gnus reviewed documentation | Explicit Xref path | Read ranges; optional ID cache | Duplicate handling exists | Exact prefix-only transfer not established | Client processing exists; exact arrangement not established |
| Newsclip inspected .newsrc path | Xref | Last-processed value plus read lists/bitmaps | Sequential filtering exists | `kill_xrefs` materializes other-group read state; exact claimed alternative not established | Not established in this inspected path |
| Mozilla comment 32 | Xref/crosspost references | Other-group read status or global ID state | Expressly proposed at header download | One-prefix-only representation and consecutive proof transfer not established | Not established in this comment |
| Kafka consumer | Partition coordinates | Retrieved/committed offsets | Partition retrieval | No native canonical cross-partition witness established | Consumer polling exists; exact content-overlap arrangement not established |
| Redis/Bloom recommendation patent | Canonical video identity; ordered cross-locations not established | Per-user membership filters | Candidate iteration | Not established | Recommendation-service iteration; not the claimed client/local-prefix arrangement |
| Current draft | Canonical shared queue/ordinal pairs | Single committed prefix endpoint per represented queue; no sparse consumption exceptions | Can screen speculatively before commitment | Verify every included position; another endpoint proves the target item | Disposable reservations; client continues cached portions or retrieves shared artifacts; commitment remains separate |

Bloom membership alone is probabilistic: a positive result is not an exact proof that an item was handled. A Bloom design needs its own accuracy policy or verification. It is relevant prior art but is not substituted for an exact baseline in the comparative correctness tests.

## Consequences for claim drafting

Claims 1, 16 and 20 require the coordinated state structure and transitions. They do not rely on crossposting, a scalar offset, deferred work, client execution, or refill as individually novel features. An origin event leaves other occurrence endpoints unchanged and creates no sparse consumption exception; a later target incorporation is justified by another endpoint and all intervening positions. The state limitation is scoped to the consumption representation used for coverage, permitting unrelated preferences or voting data.

Claims 4 and 5 preserve buffering and verified-run commitment. Candidate generation is not restricted to the next committed position: the actual reader scans at `max(scan, cursor) + 1`. A covered item can be removed from the buffer beyond a still-unhandled gap, while its target cursor remains unchanged. A reservation is pending work, never handling proof.

Claims 8, 17 and 18 provide narrower architecture and refill limitations. Additional inspection may read a cached bundle rather than issue another HTTP request. The current website retrieves queue bundles and catalog chunks; independently paginated queues are an enabled alternative. The claims do not require a backend with no account services at all: candidate responses are shared and their coverage/refill operations need no personalized consumption-history query or per-item consumption write.

Claim 9 covers compatible new queues without eager historical consumer-state materialization. Updated shared memberships are still required. Older pinned catalogs can lack newly added witnesses. Some range/ID/bitmap architectures can also avoid eager backfill, so zero migration alone is not claimed as a unique distinction.

## Remaining search boundary and obviousness issue

No inspected passage establishes the complete claimed arrangement, but this limited finding is not proof of novelty. Newsclip's alternate modes, historical rn/trn/nn/tin/knews/Gnus source, cross-folder readers, RSS systems, and overlapping checkpointed streams remain relevant search targets. A reliable search must inspect data structures and update paths, not only labels or manuals.

An obviousness argument could combine Xref locations, scalar stream commits, destination-time status checking, and known client filtering/refill. Demonstrating that a naive jump over an unseen gap is wrong does not by itself show that the correct deferred solution was inventive. The draft identifies the actual constraint interaction and resource allocation, while leaving the legal conclusion open. [Patent Act section 28.3](https://laws-lois.justice.gc.ca/eng/acts/P-4/section-28.3.html).

For subject matter, describe actual shared storage, local memory structures, comparisons, commits, and synchronization. Computer-operation improvements are considered under [CIPO's March 2026 notice](https://www.ised-isde.canada.ca/site/canadian-intellectual-property-office/en/march-2026-practice-notice-patentable-subject-matter-under-patent-act); adding a computer or reporting a benefit does not automatically establish eligibility, novelty, or non-obviousness.
