# Claim support and implementation correspondence

Internal review aid; not an application part. Paragraph references are to [the description](../sources/description.md). “Implemented” means present in the inspected repository, not verified production deployment or a conclusion about inventorship. Alternative embodiments need inventor confirmation before filing.

| Claim | Disclosure support | Correspondence / qualification |
| --- | --- | --- |
| 1 | [0007]-[0009], [0021]-[0036], [0107]-[0109] | Explicit prefix-only durable consumption representation; source-only event update, shared covering witness and verified consecutive commitment; actual buffered reader is allowed |
| 2 | [0029]-[0032] | Repeated covered-entry traversal in `reader.ts`; gap checks prevent false advancement |
| 3 | [0031], [0040] | Run endpoint commitment is described as an equivalent batching variant; acknowledgement validates intervening positions |
| 4 | [0038]-[0041], [0108]-[0109] | Actual `max(scan,cursor)+1` scanning beyond pending gaps; origin session/key/queue validation; no durable commitment from screening alone |
| 5 | [0027], [0038]-[0040] | Intervening coverage verification; this narrower claim excludes relying on an administrative bypass for an intervening position |
| 6 | [0022]-[0023], [0047]-[0049] | Append-only existing positions, segment allocation, and frozen Recent batches in `compiler.ts` |
| 7 | [0051]-[0055] | Compatible artifacts, content addresses, manifest pinning; activation-last publisher workflow in `apps/bot/server/feedPublisher.ts` |
| 8 | [0010], [0018]-[0020], [0038], [0054], [0098], [0108]-[0114] | Client coverage, temporary pending deduplication and target-sized page screening; continue cached entries or retrieve shared artifacts; public-read test rejects D1; no per-item remote consumption write required for these operations |
| 9 | [0051]-[0055], [0091]-[0096], [0115], [0123] | Compatible later High queue locations and initial zero endpoint without eager user-history backfill; tested publication leaves the old consumer map unchanged; shared metadata still changes; append-only behavior remains in claim 6 |
| 10 | [0037], [0056]-[0061] | MAX merge, CAS revision, owner/reset checks in `types.ts`, `history.ts`, and `apps/website/worker/watchProgress.ts`; maximum algebra describes unpruned operation only |
| 11 | [0045]-[0046], [0072]-[0077], [0082] | Explicit source AND topic OR; empty topic selection uses All; exclusive format partitions avoid hidden gaps; current implementation |
| 12 | [0047]-[0049], [0083]-[0090], [0091]-[0094] | Normal/Recent/High admission, publication clock, mode scheduling, and independent segment progress; new is For You, not a global descending sort |
| 13 | [0042]-[0044] | Handling callbacks and guarded player events in `apps/website/src/ImmersiveFeed.tsx`; receipt validation in reader; deliberate handling differs from full viewing |
| 14 | [0062]-[0064] | Proposed proof-preserving sequential retirement algorithm; NOT implemented by `boundedCursors`; current implementation drops proof and can repeat |
| 15 | [0046], [0077]-[0081] | Proposed compiled topic conjunction with independent prefix and shared canonical memberships; NOT a currently available topic AND UI/filter |
| 16 | [0018]-[0020], [0021]-[0036], [0071], [0107]-[0109] | Physical system expression of prefix-only coverage, origin-only update, and verified-run transfer |
| 17 | [0010], [0018]-[0020], [0051]-[0054], [0108]-[0114] | Shared publisher/distribution/client arrangement; disposable unique buffer and local replenishment decision; no history-personalized candidate response |
| 18 | [0038]-[0041], [0098], [0111]-[0113] | Receipt validation, separate transient state, bounded work, and exhaustion/error distinctions; a pending candidate never establishes consumption |
| 19 | [0056]-[0061] | Backup and reset implementation; pruning is disclosed separately |
| 20 | [0018]-[0020], [0021]-[0036], [0071], [0107]-[0109] | Storage-medium expression of the same prefix-only, verified-run mechanism; category alone does not establish eligibility |

## Independent claim construction decisions

Claim 1 includes origin handling and later proof transfer, with the consumer-specific durable coverage representation expressly limited to prefix endpoints rather than sparse future exceptions. It requires another queue's witness and verification of a consecutive sequence beginning immediately after the committed endpoint. This permits one-position advancement and atomic commitment of a verified run; it does not require every generated candidate to be at the durable frontier. Absence of persistent per-item consumption lookup concerns this coverage operation, permitting unrelated voting, preferences, or analytics records.

Claims 16 and 20 express the same core temporal mechanism as a system and a storage medium. They are not independent inventions based merely on caching, recommendation weights, or formatting. Claim 14 adds an optional, fully described retention rule; it does not make the existing bounded implementation exact.

The revision keeps 20 claims. Claims 8 and 17 add client-controlled pending deduplication and replenishment using reusable artifacts; claim 18 adds bounded work and exhaustion distinctions. Claim 9 now specifically covers a compatible newly allocated queue, initial zero progress, and reuse of old prefix proof without eager user-history backfill. Claims 11, 12 and 15 preserve Boolean selection, stable admission/scheduling, and the proposed conjunction alternative. Packed encoding remains enabled in [0065], with benchmark-only codec measurements in [0122]. None of these features is asserted to be independently novel merely because it uses client execution, filtering, sorting, or caching.

FIG. 12 and [0107]-[0115] develop the supplied buffered architectural example. [0116]-[0123] state resource limits and reproducible comparative observations. The core remains independent of a particular website, display threshold, score, CDN provider, or target feed size. Shared-response/refill claims provide narrower architecture fallbacks rather than making that architecture mandatory in every independent claim.

## Points for inventor review

The claimed combination is narrower than “compact tracking of previously watched content.” A competitor retaining item sets, sparse ranges, immediate cross-location marks, or a materially different transfer process may fall outside particular claims. Conversely, overbroad claims risk the established cross-reference and progress literature. Further prior-art searching and examination may require narrowing; retain the detailed embodiments so any amendment remains supported by the original disclosure.

Confirm all algorithmic alternatives and their inventorship. Do not add unsupported features after filing or silently label newly proposed mechanisms as tested implementation.
