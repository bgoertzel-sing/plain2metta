# H2.4: attack plan for the trace join and the interpreter harness

Committed before any H2.4 test exists. Question: is there an input for which the join hides or
misreports a disagreement, or for which the harness accepts a bad reply or changes a good one?

## 1. Where the expected results come from

Expected results are taken from `h2-1-join.md` (cited as J§), `h2-2-harness.md` (H§) and the frozen
H1 notes (`h1-1-traces.md`, `h1-2-policy.md`). When this plan was written, its author had read those
notes, the H1 validator, the two builders' test files (to avoid repeating them, and for the call
signatures) and the reviews of both parts. `trace_join.py` and the `interpreter_*.py` files had
not been opened.

The reviews describe what the code does in a few cases. Those cases are marked **R**. Their expected
result is still the one the note gives, also where the review reports something else.

Verdicts used later:

- **holds**: the result is the expected one.
- **finding**: the note promises something else. The test stays in as an expected failure.
- **open question**: the note is silent or contradicts itself. The test records present behaviour
  and is not counted as a defect. Marked **Q** below when that is known in advance.

If an expected result turns out to be a misreading of the note, the correction is listed in the
results section. This table is not silently edited.

## 2. What the join promises, and how each promise could fail

| promise | source | how it could fail |
|---|---|---|
| JP1 every move of each input appears exactly once | J§4 | duplicates collapse; ambiguous moves vanish |
| JP2 `agreed` only with no difference at all | J§3 | a compared field is skipped or normalised first |
| JP3 every difference is listed with its level; a structural one never becomes `wording_only` | J§3 | wrong level; entries compared as sets |
| JP4 swapped inputs give the same bytes | J§1 | order-dependent pairing or ledger comparison |
| JP5 pairing stays in one clause; passes 2 and 3 need exactly one candidate; the rest is reported | J§2 | a guess; pairing across lines |
| JP6 `move_id` is never compared; dependencies are compared through the pairing | J§1, J§3 | ids decide which duplicates are paired |
| JP7 ledger differences reach the pairs that use the term | J§5 | term matched by prefix; flag missing |
| JP8 coverage names clauses and lines no span touches | J§4 | off by one at a line end; characters counted for bytes |
| JP9 `wording_only` never counts as agreement | J§3, J§4 | counted in `agreed_moves` |

## 3. Join cases

| case | promise | input | expected from the note |
|---|---|---|---|
| J1 **R** | JP6 | two content-identical moves with different dependencies; the other side is the same trace with its ids renamed so that their order reverses | all pairs `agreed`, because `move_id` is never compared. J§2 also breaks ties by `move_id`, which conflicts |
| J2 | JP1, JP5 | one hole against two with the same question, one of them identical to it | the identical two are `agreed` (pass 1); the third is unaligned, `no_counterpart` |
| J3 **R** | JP1, JP5 | one hole against two with the same question and span, neither identical to it | nothing is paired; all three unaligned, `ambiguous` |
| J4 | JP3 | same anchor, overlapping spans that differ in their end | paired on `anchor`; `span` is structural; not `wording_only` |
| J5 | JP3 | same class on one line, touching spans [s,m) and [m,e) | never `agreed`; if paired, `span` is structural |
| J6 | JP8 | a span that ends exactly where the next line starts | the next line is still reported as untouched |
| J7 | JP2, JP8 | multibyte text before and inside the spans; one span one character shorter | self-join agrees everywhere; the short span gives a structural `span` difference in bytes; coverage names the right line |
| J8 | JP2, JP3 | a question in composed against decomposed Unicode (é as one or two code points) | `divergent`, level `text`: only case and whitespace are `surface` |
| J9 | JP3, JP9 | a human answer changed from "yes" to "no" | `divergent`, level `text`, `wording_only`, not in `agreed_moves`. **Q**: should an opposite answer carry that name? |
| J10 | JP3, JP9 | a scope changed only in case, with another meaning ("10 mW", "10 MW") | `divergent`, level `surface`, `wording_only`, not in `agreed_moves` |
| J11 | JP3 | `world` changed from closed to open, everything else equal | structural, not `wording_only` |
| J12 | JP3 | a text list with one entry repeated on one side | "a list entry only one side has": structural, not `surface` and not `agreed` |
| J13 | JP6 | equal moves on both sides that depend on holes left `ambiguous` | the dependents are not `agreed`: a dependency on an unaligned move is a difference |
| J14 | JP6 | a move whose dependency is paired but `divergent` | the dependent stays `agreed` (J§3). **Q**: nothing says that its basis is disputed |
| J15 | JP5 | a line without a marker: different labels on the same line, then the same label on different lines | first: paired. Second: not paired |
| J16 | JP7 | the definition of `:Task:` changes; one move uses `:Task:`, another only `:TaskList:` | only the first has `Task` in `changed_terms` |
| J17 | JP4 | traces swapped while ledgers differ, duplicates are ambiguous and sinks differ | the same bytes |
| J18 | JP8 | a clause touched by one side only | listed for the other side, and not in the list for both together |
| J19 | JP2 | same bytes, different `source.path` | joined, and no path in the output (J§4) |

## 4. What the harness promises, and how each promise could fail

| promise | source | how it could fail |
|---|---|---|
| HP1 each bad reply gets the refusal kind named in the table | H§4 | wrong label; first failure not reported |
| HP2 nothing is repaired, defaulted, trimmed or dropped | H§4 | one of two repeated keys is dropped; a text block is ignored |
| HP3 a quote is exactly `source[start:end)` | H§3 | Unicode normalised; characters counted for bytes |
| HP4 every failure is a named refusal, never a crash | H§4, H§6 | an exception from parsing, hashing or encoding |
| HP5 bounds hold; missing or malformed usage is refused | H§6 | negative or non-integer counts pass |
| HP6 only source bytes, family and constants reach the prompt; `system` is constant | H§2 | document text escapes its field |
| HP7 a good reply comes back unchanged | H§4 | fields altered between reply and trace |

## 5. Harness cases

| case | promise | input | expected from the note |
|---|---|---|---|
| H1 **R** | HP1 | prose with braces before a good JSON reply | `extra_text`: an object parses but other text precedes it |
| H2 | HP1 | prose with braces after it; a second complete JSON object after it | `extra_text` for both |
| H3 **R** | HP1 | a complete good reply with stop reason `refusal` (Anthropic) or `content_filter` (OpenAI) | **Q**: the note names only the token limit. The stop reason must at least be in the run record (H§7) |
| H4 | HP2 | a repeated key inside a span, a reading and a grounding, and one written with a `\u` escape | refused, no trace: keeping one value would drop the other. The note names no kind |
| H5 | HP3 | a Cyrillic look-alike letter, a no-break space, and a decomposed é in a quote | `quote_not_in_source` for each |
| H6 | HP1 | a look-alike letter in `phrase` with a correct quote; a no-break hyphen in `clause_id` | `trace_invalid` for both; the first with `bad_reading` |
| H7 | HP6 | a source with instructions to the model and text that imitates the end of the JSON field | `system` is identical to that of any other document; `user` parses to exactly the six documented keys; `source_text` equals the source |
| H8 | HP1 | the model obeys such an instruction: plain text, or a move settled by `human_answer` | `not_json`; `sink_unavailable` |
| H9 | HP1 | the model obeys it inside a valid reply, citing the instruction line as evidence | **Q**: the note does not say that text addressed to the model is not evidence |
| H10 | HP7 | a valid reply with one move that leaves out the other clauses | **Q**: the note asks for a complete reading and names no refusal. Joined with a full trace, coverage must name the missing clause |
| H11 | HP3 | multibyte source, offsets counted in characters; a span that starts inside a character | `span_quote_mismatch` for both, without a crash |
| H12 | HP3 | a quote that occurs twice: span on the second place, then on neither | accepted unchanged; then `span_quote_mismatch` |
| H13 | HP1 | token-limit stop reason with empty text | `truncated`: check 1 comes before check 2 |
| H14 | HP1 | two faults: wrong document hash and unknown class; bad quote in move 1 and unknown class in move 2 | the first in the documented order: `wrong_document_hash`; `quote_not_in_source` |
| H15 | HP4 | an offset written with 5,000 digits | a named refusal, no exception |
| H16 | HP4 | reply text that contains a raw lone surrogate | a named refusal, no exception |
| H17 | HP5 | token counts that are negative, boolean or text | refused (`usage_unreported` or `provider_reply_malformed`), no trace |
| H18 | HP2 | Anthropic body with the JSON in one text block and a remark in a second | `extra_text`; the remark is not ignored |
| H19 | HP1 | family written `Anthropic`; the right family listed twice | `family_mismatch`; `trace_invalid` |
| H20 | HP6 | line offsets for a source with CRLF, U+2028 and no final newline | a line starts at 0 and after each `\n` only, in bytes |
| H21 | HP7 | a good reply with multibyte text and unsorted keys | every grounding and move equals the reply's, apart from `quote` |

## 6. How findings will be ranked

1. **High**: a disagreement is hidden or counted as agreement, or a bad reply becomes a trace.
2. **Medium**: nothing is hidden, but a crash loses a run or a result is misreported.
3. **Low**: a wrong label on a correct refusal, or noise that a reader can see through.

A finding must be fixed before H2.3 if a real model reply could plausibly trigger it and the run's
result would then be wrong or lost.

## 7. Addendum, committed before any test

Written after `trace_join.py` and the `interpreter_*.py` files were read, so these cases are less
independent than those in sections 3 and 5. The expected results still come from the notes. No
row above was changed.

**Correction to J12.** The planned input cannot exist: H1 requires the entries of a text list to be
distinct, so such a trace is refused with `bad_reading` before the join (J§1). J12 tests that. J20
takes over the question it was meant to ask.

| case | promise | input | expected from the note |
|---|---|---|---|
| J20 | JP3 | `alternatives` of equal length in which one entry is replaced by an unrelated one | each side has an entry the other lacks: structural, not `wording_only` (J§3) |
| J21 | JP1, JP5 | one span over two marked lines; the sides label it with different markers | the clause is the label (J§2), so nothing is paired: both unaligned, `no_counterpart` |
| H22 | HP4 | a source that is not valid UTF-8 | no call is made (H§2). **Q**: the note names no refusal kind and no run record for it |
| H23 | HP1 | the run record of a good run | exactly the fields listed in H§7, at the top level, in `source` and in each attempt |
| H24 | HP4 | a transport that raises an exception that is neither `TransportFailure` nor an `OSError` (Python's `http.client.IncompleteRead` is one) | **Q**: H§5 covers timeouts and statuses only |

## 8. Results

Written after the tests ran. Tests: `tests/test_h2_4_join_adversarial.py`,
`tests/test_h2_4_harness_adversarial.py`. No case turned a bad reply into a trace against the
note, and none counted a disagreement as agreement. Six findings, most serious first:

| finding | case | severity | input | expected | actual | fix before H2.3? |
|---|---|---|---|---|---|---|
| F1 | J20 | medium | `alternatives` ["guests", "banned users"] against ["guests", "users without a printer"] | `structural`, not `wording_only` | `text`, `wording_only` | **yes**: readers will often list different alternatives, and the `wording_only` count would then be wrong |
| F2 | J1 | medium | two content-identical moves with different dependencies; the other trace differs only in move ids | all agreed | two pairs `divergent` (`depends_on`, structural) | no: it needs two identical moves in one trace, and it overstates disagreement, never hides it |
| F3 | H23 | low | any run | the fields of H§7 | `source.content_hash` instead of `source.sha256`; attempts have no `status` | no: nothing is wrong or lost, but it is cheapest to settle before real records exist |
| F4 | H1 | low | `Here is {the} trace: {...}` | `extra_text` | `not_json` | no: still refused |
| F6 | X3 | low | a reply cut inside a `\uXXXX` escape, with a normal stop reason | `truncated` | `not_json` (20 of 1,110 cut points in the test reply) | no: still refused, and a token-limit stop reason is caught earlier |
| F5 | H19 | low | `families: ["anthropic", "anthropic"]` | `trace_invalid` | `family_mismatch` | no: still refused |

Suggested fixes:

- **F1**: call a list difference structural when an entry has no counterpart on the other side after
  case and whitespace are ignored. This also makes a reworded alternative structural. If that is not
  wanted, J§3 must say that replaced entries are `text`: its `text` row ("other reading text") can be
  read that way, its `structural` row cannot.
- **F2**: among content-identical moves, pair those whose dependencies match first. J§1 ("never
  compared") and J§2 (ties broken by `move_id`) conflict, so the note needs a correction as well.
- **F3**: change the note or the record so that they agree.
- **F4**: try each `{` in turn, not only the first.
- **F5**: report `family_mismatch` only when another family is named, or widen row 12.
- **F6**: also treat an incomplete `\uXXXX` escape at the end of the text as an early end.

Open questions, where the note is silent. The tests record present behaviour:

| case | question | present behaviour | decide before H2.3? |
|---|---|---|---|
| H3 | is a complete reply with stop reason `refusal` or `content_filter` acceptable? | a trace; the stop reason is in the record | yes: a provider's refusal would count as a reading |
| H24 | what happens when a transport raises another exception? | it leaves the harness; no run record | yes: a billed call could go unrecorded |
| H10 | should a reply that skips most clauses be marked? | a trace; nothing in the record says so, but a join's coverage does | yes: a single run has no join to show it |
| H9 | may text addressed to the model be cited as evidence? | accepted | no, if the first documents are our own |
| H22 | which refusal does a non-UTF-8 source get? | `ValueError` before any call, no record | no: nothing is spent |
| J9 | is `wording_only` the right name for "yes" against "no"? | `divergent`, `wording_only` | no, if reports never call these pairs harmless |
| J14 | should agreement that rests on a disputed move be marked? | `agreed`, no marker | no: the disputed move is itself reported |
| X2 | is `wording_only` the right name for two unrelated predicates paired by elimination? | `divergent`, `wording_only` | no, on the same condition as J9 |
| X6 | is white space around the object allowed? H§3 says nothing before or after it, row 4 says "other text" | accepted | no: no field changes |

All other cases hold.

## 9. Cases added after the first test run

These four were added after the tests of sections 3, 5 and 7 had been written and run, so they do
not have the plan-first order of the others. Their expected results come from the notes.

| case | promise | input | expected from the note |
|---|---|---|---|
| X2 | JP3, JP9 | the only `world_assumption` in a clause names an unrelated predicate on the other side | `divergent`, level `text`, `wording_only`, not in `agreed_moves`. **Q** on the name |
| X3 | HP1 | every proper prefix of a good reply, with a normal stop reason | `truncated` for each (row 1: the JSON ends early); never a trace |
| X4 | HP4 | a reading field nested 50 to 5,000 levels deep | a named refusal at every depth, no exception |
| X6 | HP1 | a good reply with white space around it | **Q**: the note says two things |
