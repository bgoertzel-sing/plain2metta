# H2.1: do the three legacy traces hold up?

One reader's check of each move against the `.plain` source, the cited definition and the curated
profile in `evaluation_profiles.json`. No fixture was changed. All ten moves validate; the points
below are about judgement, which the validator does not check.

## Disputed

| move | what is recorded | why I dispute it |
|---|---|---|
| R-FORECAST-4 | Question: per result or once per run? Answer: "split timestamp is reported" | The answer does not choose between the two. The reading "each reported evaluation result" therefore has no support in its settlement. Better: a hole, or a real answer. |
| R-FORECAST-1 | Question: measured from the window start? Answer: "future timestamp 30 is excluded" | The answer alone does not say start or end. The reading itself looks right: the profile's code keeps `x < 20` with `evaluation_start=20`. Better: an answer that says "from the start". |
| R-GREET-1 | Policy default, answer "response text equals hello" | In the profile, `hello` is an argument passed to `make_greeting(text, trace)`, so it is a sample input. It does not show that the greeting text should be "hello". Better: a hole, or a confirmed answer. |

## The move holds, but the clause has an unrecorded gap

| clause | gap |
|---|---|
| FORECAST-3 | "a named baseline" is fixed by no definition. H1.2 already lists this as open. |
| TASK-1 | "valid" is not defined, and `:User:` is used without a definition (H1 question Q2). |
| GREET-2 | The cited definition says "associated with a request trace". It does not say that the identifier is kept in the response; that comes from the clause itself. The grounding covers only the term. |

## No objection

H-TASK-1, R-TASK-2, R-TASK-3, R-FORECAST-2.

**Effect on H2:** a generated trace that differs from these fixtures on the disputed moves is not
thereby wrong. Divergences there should be read against this list.
