# H2.5: fixes for the H2.4 findings, and the three open questions

Written before any H2.5 code (commit 1eeacf2), except the paragraphs that §7 lists: those were
written with the code or after review 1, and §7 says which. Inputs: the findings and open questions of `h2-4-adversarial.md`
(§8), the notes `h2-1-join.md` (J§) and `h2-2-harness.md` (H§), and the provider documentation
for stop reasons (fetched 2026-12-29, quoted in §3). Nothing in H1 changes: not the trace or
ledger schema, not the validator, not the policy. Every change below is in the H2 modules or the
H2 notes, and each note edit is listed in §5.

## 1. Join (J§)

**F1: a replaced list entry is structural.** For a list field of a reading or settlement, both
lists are compared as multisets after each text entry is lowered and its white space collapsed.

- An entry with no counterpart on the other side is `structural` (J§3: "a field or list entry
  only one side has").
- Same multiset, but order, case or white space differ: `surface`, as before.

Consequence, accepted on purpose: a reworded alternative ("users without a printer" for
"printer-less users") is also structural. A program cannot tell rewording from a new option, and
for a list the set of options is the content (a hole's `alternatives` are its answer set). Erring
this way shows a disagreement that may be harmless; the other way can hide a real one.
`depends_on` keeps its own rule (compared through the pairing). The rule covers every list of text in a
reading, `assertions` too: two H2.1 alteration cases (`test_trace_join_alterations`, a replaced
`assertions` entry and replaced `alternatives`) expected `text` and now expect `structural`.

**F2: pair content-identical moves by their dependencies first.** Pass 1 (`identical`) becomes
two steps, still inside one clause:

- 1a, repeated until nothing new pairs: pair moves with the same class, span, reading, sink and
  settlement whose `depends_on` targets are all already paired with each other. Moves with no
  dependencies qualify at once, so chains pair in dependency order.
- 1b: the old pass 1 on what is left (ties broken by `move_id`).

A tie in 1a can still matter: two identical holes, only one of which a later move depends on.
Their own dependencies are equal, so 1a alone would pair them by `move_id` and the dependent
move would then disagree. So among 1a candidates the one in the **same dependency shape** is
preferred: each move gets an id-free colour (its content, refined round by round by the colours
of what it depends on, in order, and of what depends on it, until the partition stops
splitting, as in colour refinement for graphs). Only then is the lowest `move_id` taken. The
colour only breaks ties; it never pairs moves whose content or dependencies differ, and every
pair is still compared field by field, so a wrong tie-break shows as a difference, never as
agreement. Found while writing the tests: the dependency-first rule alone fails this case
(`test_f2_identical_holes_told_apart_by_their_dependents`). `move_id` is still never compared as content;
J§1 "never compared" is reworded to say that ids are used only as the order of last resort.

## 2. Interpreter reply (H§4)

**F4: prose with braces before the reply.** Row 4 (`extra_text`) is checked by trying each `{`
after the start in turn, not only the first; the first one at which a JSON object parses decides.
Only the refusal's name changes: such a reply was and is refused. When the reply itself starts
with `{` (so it is broken JSON), a later object counts only if nothing but white space follows
it; otherwise it is an inner object of the broken JSON and the reply stays `not_json` (added
after review 1, §7).

**F5: a family named twice.** Row 12 (`family_mismatch`) is raised only when an entry names
another family. A list that names only the run's family, but more than once, goes on to the
validator, which rejects the repeat (`trace_invalid`). An entry that is not text is
`bad_envelope` (row 5, wrong type), not a family claim.

**F6: every cut reply is `truncated`.** "The JSON ends early" (row 1) is made exact: the reply is
truncated when it does not parse and its text, without trailing white space, is a proper prefix
of some JSON text. A small scanner decides this (strings with escapes, `true`/`false`/`null`,
numbers, nesting). The H2.4 sweep found two gaps the old rule missed: a cut inside a `\uXXXX`
escape and a cut inside `true`/`false`/`null`; numbers cut after `-`, `.` or `e` are a third.

## 3. Stop reasons (open question H3)

What the providers document (both pages read 2026-12-29: Anthropic
https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons, OpenAI
https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create):

- Anthropic Messages, `stop_reason`: `end_turn` (completed naturally), `max_tokens`,
  `stop_sequence`, `tool_use`, `pause_turn` (server-tool loop limit, "send the assistant content
  back to continue"), `refusal` ("Claude declined to respond"), `model_context_window_exceeded`
  and `server_timeout` (both: "treat the response as truncated"), `schema_enforcement_failed`
  ("discard the response").
- OpenAI Chat Completions, `finish_reason`: `stop` (natural stop point or a stop sequence),
  `length`, `content_filter` ("content was omitted due to a flag from our content filters"),
  `tool_calls`, `function_call` (deprecated). A refusal arrives as `message.refusal` text.

Decision: **only the provider's normal end is accepted.** Each adapter sorts its stop reason into
one of three classes, and the harness acts on the class:

| class | Anthropic | OpenAI | result |
|---|---|---|---|
| normal | `end_turn` | `stop` | the reply is parsed |
| truncated | `max_tokens`, `model_context_window_exceeded`, `server_timeout` | `length` | refusal `truncated` (row 1) |
| abnormal | every other value, known or not | every other value, and any non-empty `message.refusal` | new refusal `abnormal_stop` |

Why refuse a complete-looking reply: under `refusal` or `content_filter` the provider says the
text is not the model's whole answer, and under `tool_use`, `pause_turn` or `stop_sequence`
something we never asked for happened (we send no tools and no stop sequences). Counting such a
reply as a reading would let a provider's policy decide what the trace says. An unknown value is
abnormal, so a new provider value is refused until someone looks at it. The stop reason stays in
the attempt record; the refusal detail names it. `abnormal_stop` is checked right after
`truncated` and before any parsing, like row 1. An OpenAI reply with `content` null and a refusal
text, now `provider_reply_malformed`, becomes `abnormal_stop`. The refusal text is what the
model said, so it is kept as the reply text (after any `content`, under a `[message.refusal]`
line) and its hash goes in the attempt record; the detail names `message.refusal`, because the
`finish_reason` is then usually the normal `stop` (added after review 1, §7).

## 4. Run record (F3, H24, H10)

**F3: the record follows the note's names.** `source` is `{path, sha256, byte_length}`. Each
attempt gets `status`: the HTTP status of the provider response, or null when no response came
back (exception or timeout).

**H24: any exception from the transport becomes a named refusal with a record.** The harness
catches `Exception` (not `BaseException`, so Ctrl-C and exit still stop the run) around the
transport call only; an error in our own code is not hidden. Such an exception becomes the new
refusal `transport_exception` (detail: the exception's type and text), and it is **not**
retried: we cannot tell whether the provider received, ran and billed the request, so a retry
could pay twice for one answer. `TransportFailure` and `OSError` keep their present handling.
One limit, stated so nobody relies on more (added after review 1, §7): if our own code fails
after a reply came back (a bug in an adapter's parsing or in the harness), the exception goes up
to the caller and no run record is written, although the call may have been billed. That is a
programming error, so it stops the run loudly instead of being turned into a refusal; the
provider's own usage page is then the only record of the cost.

Each attempt gets `billing`: `reported` (the provider reported token counts, which are in the
totals), `not_billed` (a non-2xx status: the request was rejected) or `unknown` (an exception, a
timeout, a body without the documented shape, or a reply without token counts). `totals` gets
`unknown_billing_calls`, the number of `unknown` attempts, so a reader of a single record sees
that the token totals may be short.

**H10: a reading that leaves clauses untouched is recorded, not refused.** The run outcome gets
`coverage`, computed from the source and the trace's move spans the same way the join's
`uncovered` is (the code is shared):

`coverage: {clauses_total, clauses_untouched: [clause ids], clauses_untouched_share, lines_total,
lines_untouched, lines_touched_share}`, where a line counts when it is not blank and a clause is a
marked clause id. `clauses_untouched_share` is untouched clauses over clauses (the share this
decision names) and `lines_touched_share` is touched lines over lines, both as decimal text with
three places (the canonical JSON has no floats), null when the whole is zero. (The first version
had one field `share`, the line share; renamed after review 1, §7.)
It is null for a refusal. No threshold refuses a reply: how much of a document a reading must
cover is a question for the H3 analysis, and a partial reading is still evidence. The record
only makes the gap visible without a second trace.

## 5. Note edits

- J§1: "`move_id` is free: it is never compared" becomes "never compared as content; used only to
  break ties that cannot change a status".
- J§2: pass 1 is split into 1a and 1b as in §1.
- J§3: the `structural` row names replaced list entries explicitly; the `surface` row keeps "a
  list only in order" and adds "or only in the case or white space of its entries".
- H§4: row 1 gets the prefix rule and the stop-reason classes; a new row `abnormal_stop`; row 12
  says "another family"; row 5 covers a family entry that is not text.
- H§5: adapters sort stop reasons into normal / truncated / abnormal (§3 table).
- H§6: `transport_exception` joins the bound refusals; it is not retried.
- H§7: `attempts[]` gains `billing`; `totals` gains `unknown_billing_calls`; `outcome` gains
  `coverage`.

## 6. Tests

All provider-free, $0, no network. The seven H2.4 expected failures for F1-F6 lose their
`expectedFailure` marks and must pass unchanged, except that the attempt field set of H23c gains
`billing` (the note changes with it, §5). The three open-question tests H3, H24 and H10 are
rewritten to the decided behaviour. New tests: every Anthropic and OpenAI stop reason in §3 lands
in its class, and an unknown one is abnormal; the cut sweep runs over replies with literals,
numbers, escapes and non-ASCII text; a transport exception gives one attempt, `billing: unknown`,
no retry and a record; a non-2xx gives `not_billed`; coverage on a full and a partial trace; the
join's F1 rule on case-only, order-only and replaced entries; F2 on a dependency chain of
identical moves. The whole suite is run before and after; the only accepted difference is the
tests named here.

## 7. Addendum (2026-12-29): what was not written before the code

Review 1 found that the opening claim did not hold for every paragraph. The note as first
committed (1eeacf2) is the design written before code. These parts were written later:

- With the code (commit 1d9e78e): in §1, the paragraph on ties in pass 1a. 1eeacf2 said a 1a tie
  "cannot change any status" and is broken by `move_id`. Writing the tests showed that it can
  (two identical holes, only one of them a dependency of a later move), so the colour-refinement
  tie-break replaced it. In §1, the sentence that the list rule covers `assertions`, and the two
  H2.1 alteration cases it changes. All edits to `h2-1-join.md` and `h2-2-harness.md` that §5
  plans were also made in that commit, not before it.
- After review 1 (this commit): in §2, broken JSON that starts with `{` stays `not_json` (F4). In
  §3, the OpenAI refusal text is kept as the reply and named in the detail. In §4, the coverage
  field `share` is renamed `lines_touched_share`, and `clauses_untouched_share` is added. In §3,
  the two provider page addresses; in §4, the limit for a crash in our own code after a reply. The
  matching lines in `h2-2-harness.md` (§4 row 4, §7) change with them.
