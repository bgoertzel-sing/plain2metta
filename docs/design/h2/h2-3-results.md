# H2.3 results: the first real interpreter run

## Summary

We asked whether a real model's reply passes the harness and becomes a valid interpretation trace, and how close those traces are to the hand traces and to each other. All 9 of 9 runs of gpt-6.2-sol (three documents, three times each) gave a valid trace on the first attempt, for $0.136892 of the $9 allowed. No move agreed exactly with a hand trace (0/79) or between repeats (0/98).

The zero mostly shows how strict the comparison is: it counts free-text differences as disagreement. Between repeats, 43 pairs of moves were aligned; 42 have the same move class, and 23 differ only in free text. The H1 schemas held on these nine replies, but exact agreement is not a useful measure until free-text fields are compared separately. OpenAI refused the first request over one parameter (`n`); that was fixed with cos's permission before any model reply existed. Open: whether to take up the proposals below.

## Slots and validity

Validity rate: **9/9**. No named refusals, no interrupted attempts, no slots not run. Every slot took one attempt and one call.

| slot | outcome | tokens in | tokens out |
|---|---|---|---|
| 01_greeting-r1 | trace | 847 | 1098 |
| 02_task_list-r1 | trace | 874 | 1634 |
| 03_forecast-r1 | trace | 911 | 1345 |
| 01_greeting-r2 | trace | 847 | 1246 |
| 02_task_list-r2 | trace | 874 | 1379 |
| 03_forecast-r2 | trace | 911 | 1749 |
| 01_greeting-r3 | trace | 847 | 779 |
| 02_task_list-r3 | trace | 874 | 1347 |
| 03_forecast-r3 | trace | 911 | 1533 |

### The refused request, outside the rate

The first directory (`first-dir-refused`) holds one call for 01_greeting-r1. OpenAI answered with status 400 and no model reply, so it says nothing about reply validity and is not in the rate. cos allowed a diagnosis: a model list (gpt-6.2-sol is listed), then the same request once more, outside the run directory. The error was:

> Unsupported parameter: 'n' is not supported with this model. Omit 'n' from the request.

Commit 3c37b5b removes `n` and adds a test. The nine runs then used a second directory (`second-dir`). No slot with a model reply was rerun, and no reply or trace was edited.

## Money

| item | requests | counted dollars |
|---|---|---|
| first directory | 1, refused | 0 |
| diagnosis | 1 model list, 1 refused | 0 |
| second directory | 9 | 0.136892 |
| total | 12 | **0.136892 of 9.000000** |

Tokens: 7896 in, 12110 out, at $2 and $10 per million. No call was counted at the worst case. The refused requests returned no usage and are treated as not billed; I have not checked an invoice. This is separate from the omega-collapse budget.

## Agreement

| comparison | agreed moves / total moves | aligned pairs | unaligned moves |
|---|---|---|---|
| model to hand | 0/79 | 24 | 25 model, 6 hand |
| repeat to repeat | 0/98 | 43 | 12 |

Per-slot and per-document figures are in `h2-3-run/second-dir/report.live.md`. Repeat pairs are all from one model family, so agreement there would be weak evidence anyway.

What lies behind the zeros:

- **Assertions.** In 10 of the 24 model-to-hand pairs, the assertions are the only structural difference. The hand traces hold test-like statements ("response retains trace-123"); the model restates the clause.
- **Human answers.** 15 of the 30 hand moves (5 of 10, over three repeats) are settled by `human_answer`, which a single interpreter may not use. Those could not agree in this setup.
- **Hole names.** `hole_kind` is free text. It differs in 14 of the 18 hole pairs between repeats.

## Classes of divergence

| class | by rule | after reading |
|---|---|---|
| model wrong | 34/55 | 34/55 |
| hand trace wrong | 11/55 | 11/55 |
| both defensible | 10/55 | 10/55 |

I read all 55 items against their sources and moved none: a reader may only move an item to "model wrong", with a source line the model contradicts, and I found no such line. `NOTES.json` is therefore empty. This is one reader's judgement.

"Model wrong" is the plan's catch-all class (rule D5), not a finding of 34 errors. It includes extra moves and human-answer moves the model could not match. Two places where the class misleads; the counts stay as the rules give them:

- **TASK-1.** All three runs ask what makes a Task "valid", a gap the H2.1 review lists. It is classed "model wrong" because the hole was paired with H-TASK-1, which asks a different question, and rule D2 covers only unaligned holes.
- **GREET-1 in 01_greeting-r1.** Two items are classed "hand trace wrong" because the model left a hole on that clause. That hole asks about rejected requests, not the missing greeting text.

## The three disputed hand moves

- **R-GREET-1** (default text "hello"): no run says the greeting text is missing. r1 falls under D1 only through the unrelated hole above; r2 and r3 ground the term and are classed "model wrong". The runs do not support the dispute.
- **R-FORECAST-4** (per result or once per run): all three runs leave a hole, so all are "hand trace wrong". Each asks something else: how timestamps are attached (r1), which timestamps (r2), what counts as a result (r3). This supports "a hole is better", not one particular question.
- **R-FORECAST-1** (earlier than the window): r1 and r2 both read it as before the window's start, as the hand trace does. r3 asks how that start is set. All are "model wrong" by D5, r2 because its sink, settlement and dependency differ although the reading matches.

## Every divergence

By rule and after reading are the same for every item. "Hole" means the model left a question open.

| slot | clause | model | hand | rule | class by rule = after reading | what differs |
|---|---|---|---|---|---|---|
| 01_greeting-r1 | GREET-2 | m2 | R-GREET-2 | D5 | model wrong | same term and citation; the model adds a dependency on m1, and the assertions differ |
| 01_greeting-r1 | GREET-1 | - | R-GREET-1 | D1 | hand trace wrong | hand default 'hello' has no model counterpart; no model move says the greeting text is missing |
| 01_greeting-r1 | GREET-1 | m1 | - | D5 | model wrong | extra grounding of Greeting; the hand trace has only the policy default here |
| 01_greeting-r1 | GREET-1 | m3 | - | D1 | hand trace wrong | hole: do rejected requests count? Not the disputed point (the greeting text) |
| 01_greeting-r1 | GREET-2 | m4 | - | D2 | hand trace wrong | hole: must the identifier be in the text, or is metadata enough? This is the listed gap |
| 02_task_list-r1 | TASK-1 | m1 | R-TASK-1 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 02_task_list-r1 | TASK-1 | m3 | H-TASK-1 | D5 | model wrong | both are holes: model asks what makes a Task valid, hand asks which list |
| 02_task_list-r1 | TASK-2 | m2 | R-TASK-2 | D5 | model wrong | model grounds the term; hand settles that a blank name is rejected |
| 02_task_list-r1 | TASK-3 | m4 | R-TASK-3 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 02_task_list-r1 | TASK-3 | m5 | - | D5 | model wrong | extra hole: may the owner be changed deliberately? |
| 03_forecast-r1 | FORECAST-1 | m1 | R-FORECAST-1 | D5 | model wrong | model grounds Observation and asserts 'before the start of the window'; hand has a temporal reading |
| 03_forecast-r1 | FORECAST-3 | m4 | R-FORECAST-3 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 03_forecast-r1 | FORECAST-4 | m6 | R-FORECAST-4 | D1 | hand trace wrong | model hole: how are timestamps attached to a result? Hand: per result or per run |
| 03_forecast-r1 | FORECAST-2 | m2 | - | D5 | model wrong | extra grounding of Forecast; the hand trace has only the horizon default here |
| 03_forecast-r1 | FORECAST-2 | m3 | - | D5 | model wrong | extra hole: where is the horizon declared? |
| 03_forecast-r1 | FORECAST-2 | - | R-FORECAST-2 | D5 | model wrong | hand's 24h default has no aligned model move; m3 asks where the horizon is declared |
| 03_forecast-r1 | FORECAST-3 | m5 | - | D2 | hand trace wrong | hole: one baseline or one per forecast? This is the listed gap |
| 01_greeting-r2 | GREET-1 | m1 | R-GREET-1 | D5 | model wrong | model grounds the term; hand gives the default text 'hello' |
| 01_greeting-r2 | GREET-2 | m2 | R-GREET-2 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 01_greeting-r2 | GREET-2 | m3 | - | D5 | model wrong | extra scope move: the identifier is that of the Greeting's own trace |
| 01_greeting-r2 | GREET-2 | m4 | - | D2 | hand trace wrong | hole: identifier in the text or in metadata? This is the listed gap |
| 02_task_list-r2 | TASK-1 | m1 | R-TASK-1 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 02_task_list-r2 | TASK-1 | m4 | H-TASK-1 | D5 | model wrong | both are holes: model asks what validity needs beyond the definition, hand asks which list |
| 02_task_list-r2 | TASK-2 | m2 | R-TASK-2 | D5 | model wrong | model grounds the term; hand settles that a blank name is rejected |
| 02_task_list-r2 | TASK-3 | m5 | R-TASK-3 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 02_task_list-r2 | TASK-1 | m3 | - | D5 | model wrong | extra scope move: a valid Task has a name (cites TASK-2) |
| 02_task_list-r2 | TASK-3 | m6 | - | D5 | model wrong | extra hole: may an explicit transfer change the owner? |
| 03_forecast-r2 | FORECAST-1 | m2 | R-FORECAST-1 | D5 | model wrong | same reading (strictly before the window start); model cites the source, hand uses a human answer; dependency and alternatives differ too |
| 03_forecast-r2 | FORECAST-3 | m5 | R-FORECAST-3 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 03_forecast-r2 | FORECAST-4 | m8 | R-FORECAST-4 | D1 | hand trace wrong | model hole: which timestamps define the split? Hand: per result or per run |
| 03_forecast-r2 | FORECAST-1 | m1 | - | D5 | model wrong | extra grounding of Observation |
| 03_forecast-r2 | FORECAST-2 | m3 | - | D5 | model wrong | extra grounding of Forecast; the hand trace has only the horizon default here |
| 03_forecast-r2 | FORECAST-2 | m4 | - | D5 | model wrong | extra hole: one forecast per run or across runs? |
| 03_forecast-r2 | FORECAST-2 | - | R-FORECAST-2 | D5 | model wrong | hand's 24h default has no aligned model move; the model does not say the horizon is unstated |
| 03_forecast-r2 | FORECAST-3 | m6 | - | D5 | model wrong | extra scope move: every emitted forecast is compared |
| 03_forecast-r2 | FORECAST-3 | m7 | - | D2 | hand trace wrong | hole: which baseline, and may it vary? This is the listed gap |
| 01_greeting-r3 | GREET-1 | m1 | R-GREET-1 | D5 | model wrong | model grounds the term; hand gives the default text 'hello' |
| 01_greeting-r3 | GREET-2 | m2 | R-GREET-2 | D5 | model wrong | same term and citation; the model adds a dependency on m1, and the assertions differ |
| 01_greeting-r3 | GREET-2 | m3 | - | D2 | hand trace wrong | hole: identifier in the text or in metadata? This is the listed gap |
| 02_task_list-r3 | TASK-1 | m1 | R-TASK-1 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 02_task_list-r3 | TASK-1 | m3 | H-TASK-1 | D5 | model wrong | both are holes: model asks if name and owner suffice for validity, hand asks which list |
| 02_task_list-r3 | TASK-3 | m5 | R-TASK-3 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 02_task_list-r3 | TASK-2 | m2 | - | D5 | model wrong | extra grounding of Task; the hand trace has only the scope move here |
| 02_task_list-r3 | TASK-2 | m4 | - | D5 | model wrong | hole: does an empty or whitespace-only name count as no name? Hand settles this by a human answer |
| 02_task_list-r3 | TASK-2 | - | R-TASK-2 | D5 | model wrong | hand's blank-name reading was not aligned with a model move; m4 asks the same question as a hole |
| 02_task_list-r3 | TASK-3 | m6 | - | D5 | model wrong | extra hole: may an explicit transfer change the owner? |
| 03_forecast-r3 | FORECAST-3 | m5 | R-FORECAST-3 | D4 | both defensible | same term and citation; only the assertions and the grounding wording differ |
| 03_forecast-r3 | FORECAST-4 | m7 | R-FORECAST-4 | D1 | hand trace wrong | model hole: what counts as a result? Hand: per result or per run |
| 03_forecast-r3 | FORECAST-1 | m1 | - | D5 | model wrong | extra grounding of Observation; repeats the clause |
| 03_forecast-r3 | FORECAST-1 | m2 | - | D5 | model wrong | extra hole: how is the window start set? |
| 03_forecast-r3 | FORECAST-1 | - | R-FORECAST-1 | D5 | model wrong | hand's temporal reading has no aligned model move |
| 03_forecast-r3 | FORECAST-2 | m3 | - | D5 | model wrong | extra grounding of Forecast; the hand trace has only the horizon default here |
| 03_forecast-r3 | FORECAST-2 | m4 | - | D5 | model wrong | extra hole: one forecast per run or per split? |
| 03_forecast-r3 | FORECAST-2 | - | R-FORECAST-2 | D5 | model wrong | hand's 24h default has no aligned model move; the model does not say the horizon is unstated |
| 03_forecast-r3 | FORECAST-3 | m6 | - | D2 | hand trace wrong | hole: one baseline or one per forecast? This is the listed gap |

## Conclusion

**Do the H1 schemas hold on real output?** Yes for these nine replies: all validated and nothing was refused, so the "schema too narrow" list is empty. That list only looks at refusals; it cannot show content the model left out.

**Proposals, none applied:**

1. Report agreement on class, sink and citation separately from free text (assertions, alternatives, questions).
2. Give `hole_kind` a fixed list of values, or compare it as text.
3. Define when `depends_on` is required. It differs in 10 of 43 repeat pairs.
4. Say what an assertion should be: a testable statement or a restatement of the clause.
5. Compare hand moves settled by `human_answer` separately, since the interpreter may not use that sink.
6. Look again at the pairing of holes on TASK-1, and at whether D1 should check what a hole asks.
7. Fix the deep-nesting fault below.

**What nine runs of one model cannot show:** a validity rate with a useful interval, how other models or longer documents behave, or whether a reading is right. Three short documents and one reader are too few for that.

## Checks

- **Code since 374c651:** the only differences outside this document and its records are the removed `n` line in `src/specatom_hs/interpreter_adapters.py` and its test in `tests/test_interpreter_harness.py`. Judging rules, prompt, schemas and fixtures are unchanged.
- **Tests:** the five H2.3 and harness test files ran 142 tests with the fix; 141 passed. The one failure (deeply nested replies, 1000 levels or more) raises `RecursionError`, and fails the same way on unchanged main ff5a5be under Python 3.12.16. A real reply nested that deeply would raise an error instead of giving a named refusal. None did here.
- **Rebuild:** the tables rebuilt byte for byte from a copy of the committed records, using stored files only:

      PYTHONPATH=src python3 scripts/h2-3-report.py --out docs/design/h2/h2-3-run/second-dir --notes docs/design/h2/h2-3-run/NOTES.json

- **Key:** a search for the key's value in the committed files found nothing.
