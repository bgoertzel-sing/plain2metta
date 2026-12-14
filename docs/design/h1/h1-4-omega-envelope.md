# H1.4 Omega Code envelope note (from PDF §8)

Source: `plain2metta-hive_v3.pdf` §8 ("Relation to the Omega Code architecture", pp. 21-23).
This note only maps what §8 says onto the H1 artifacts in this repo. Anything §8 does not specify is
listed as a hole. Nothing is invented. No code changes; this note is design only.

## 1. Stage that applies now
§8.6: "near term, hash-anchoring only — Plain2Metta artifacts carry ledger-compatible signed envelopes
and the receipt schemas are aligned on paper". Medium and long term (shared schemas and normalizer,
running as an OmegaHive workload, a single AtomSpace evidence ontology) are out of scope for H1.
§8.6 also says convergence "should nonetheless not be rushed" because the broker and ledger are at
"specified" maturity.

## 2. Mapping, artifact by artifact
| H1 artifact | Content address today | Omega Code counterpart | §8 citation |
|---|---|---|---|
| interpretation trace (`plain2metta-interpretation-trace`) | `trace_id` = sha256 of canonical JSON | entry in the immutable artifact store, hash anchored in the global signed ledger | §8.3: "an interpretation trace or a G-verdict receives the same signed-envelope treatment as any executed Effect" |
| interpretation receipt (`plain2metta-interpretation-receipt/v1`) | `receipt_id`, with `trace_ref`, `reading_hash`, `policy_ref` | signed receipt in the evidence plane | §8.6: "receipt schemas are aligned on paper"; §8.1: broker "decides, executes, and signs" |
| question receipt (`plain2metta-question-receipt/v1`) | carries `trace_ref`, status, budget | governor budget discipline / receipts | §8.4: the governor supplies "budgets, oscillation control when a late human answer triggers cascading re-interpretation" |
| policy table (`interpretation_policy_v1.json`) | `policy_id` hash plus version | "which seats, under which policy versions, with which signed receipts" | §8.6 |
| late-answer invalidation (`late_reopened`, transitive `invalidated`) | — | governor oscillation control | §8.4 |
| artifact spine (local store) | content-addressed, append-only | evidence plane: "authoritative over derived views" | §8.3 |
| interpretation hive roles | (not yet built in H1) | cognitive plane proposes, broker signs; meta-disagreement -> Deliberation Room; Governor = relevance governor | §8.3, §8.1 |

Trust-plane rule (§8.1): everything that reasons "can only propose". So H1 producers (`build_receipt`,
`dispatch`, `intake`) emit unsigned proposals. Signing belongs to the broker. This matches the h1-2-policy.md
§7 open item: storage and chaining are the broker's job.

## 3. Holes (§8 does not specify these)
1. **Envelope format.** §8 says "ledger-compatible signed envelopes" but gives no fields, no signature
   algorithm and no key holder. Appendix A does not fill this in: A.4.2(f) only asks for alignment "with the Omega Code signed-envelope format (Section 8)" and defines no fields.
2. **Which hash.** H1 uses `sha256:` over canonical JSON. §8 does not name the ledger's hash or its canonicalization.
3. **What gets anchored, and how.** §8.3 names traces and G-verdicts. §8.6 names "signed receipts" and "policy versions" in the evidence chain (see the rows above). §8 does not say whether receipts and policy tables are hash-anchored as separate artifacts or only reached through a trace. Anchoring each one separately is an assumption.
4. **Ordering and chaining.** The "global signed causal ledger" (§8.1) implies causal order, but §8 gives no parent-link field. H1 receipts are not chained (h1-2-policy.md §7).
5. **Signer identity.** The broker signs (§8.1), but §8 does not say how a Plain2Metta producer identity (`proposed_by`, `answered_by`) maps to seats.
6. **G-verdict acceptance splice** (§8.5 ReadyForReview -> Accepted). This is out of H1 scope: H1 produces no G-vectors.
7. **Interpretation packs** (§8.3: certification, expiry, revocation; pack-level false-confidence metric). There is no H1 artifact for these yet.
8. **Joint interface note.** §8.6 asks for "a short joint interface note before either side hardens schemas". This document is the Plain2Metta half only. The Omega Code half and sign-off are open.

## 4. Consequence for H1 schemas (no change made)
Every H1 artifact already has a stable content hash and explicit cross-references (`trace_ref`,
`reading_hash`, `policy_ref`). So per §8.6 the near-term step is to wrap the artifacts, not change them.
Holes 1-4 must be resolved, by Appendix A or the joint note, before any envelope code is written.
