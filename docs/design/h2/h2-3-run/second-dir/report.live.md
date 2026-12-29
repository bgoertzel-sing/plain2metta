# H2.3 report: LIVE: real model replies

Provider openai, model gpt-6.2-sol. Validity rate 9/9. Counted 0.136892 of 9.000000 dollars in 9 calls, 0 of them at the worst case. Prices per 1M tokens: input 2, output 10.

## Slots [LIVE]

| slot | outcome | refusal | attempt | calls | tokens in | tokens out | model version |
|---|---|---|---|---|---|---|---|
| 01_greeting-r1 | trace | - | 1 | 1 | 847 | 1098 | gpt-6.2-sol |
| 02_task_list-r1 | trace | - | 1 | 1 | 874 | 1634 | gpt-6.2-sol |
| 03_forecast-r1 | trace | - | 1 | 1 | 911 | 1345 | gpt-6.2-sol |
| 01_greeting-r2 | trace | - | 1 | 1 | 847 | 1246 | gpt-6.2-sol |
| 02_task_list-r2 | trace | - | 1 | 1 | 874 | 1379 | gpt-6.2-sol |
| 03_forecast-r2 | trace | - | 1 | 1 | 911 | 1749 | gpt-6.2-sol |
| 01_greeting-r3 | trace | - | 1 | 1 | 847 | 779 | gpt-6.2-sol |
| 02_task_list-r3 | trace | - | 1 | 1 | 874 | 1347 | gpt-6.2-sol |
| 03_forecast-r3 | trace | - | 1 | 1 | 911 | 1533 | gpt-6.2-sol |

## Interrupted attempts [LIVE]

(none)

## Against the hand traces [LIVE]

| slot | agreed moves | total moves | divergent, wording only | divergent, other | unaligned, model | unaligned, hand |
|---|---|---|---|---|---|---|
| 01_greeting-r1 | 0 | 6 | 0 | 1 | 3 | 1 |
| 02_task_list-r1 | 0 | 9 | 0 | 4 | 1 | 0 |
| 03_forecast-r1 | 0 | 10 | 0 | 3 | 3 | 1 |
| 01_greeting-r2 | 0 | 6 | 0 | 2 | 2 | 0 |
| 02_task_list-r2 | 0 | 10 | 0 | 4 | 2 | 0 |
| 03_forecast-r2 | 0 | 12 | 0 | 3 | 5 | 1 |
| 01_greeting-r3 | 0 | 5 | 0 | 2 | 1 | 0 |
| 02_task_list-r3 | 0 | 10 | 0 | 3 | 3 | 1 |
| 03_forecast-r3 | 0 | 11 | 0 | 2 | 5 | 2 |
| total | 0 | 79 | 0 | 24 | 25 | 6 |

## Repeat to repeat (one family) [LIVE]

| document | repeats | agreed moves | total moves | divergent, wording only | divergent, other | unaligned |
|---|---|---|---|---|---|---|
| 01_greeting | r1-r2 | 0 | 8 | 0 | 3 | 2 |
| 01_greeting | r1-r3 | 0 | 7 | 0 | 3 | 1 |
| 01_greeting | r2-r3 | 0 | 7 | 0 | 3 | 1 |
| 02_task_list | r1-r2 | 0 | 11 | 0 | 5 | 1 |
| 02_task_list | r1-r3 | 0 | 11 | 0 | 5 | 1 |
| 02_task_list | r2-r3 | 0 | 12 | 0 | 5 | 2 |
| 03_forecast | r1-r2 | 0 | 14 | 0 | 6 | 2 |
| 03_forecast | r1-r3 | 0 | 13 | 0 | 6 | 1 |
| 03_forecast | r2-r3 | 0 | 15 | 0 | 7 | 1 |
| total |  | 0 | 98 | 0 | 43 | 12 |

## Classes of divergence [LIVE]

| class | by rule | after reading |
|---|---|---|
| model wrong | 34 | 34 |
| hand trace wrong | 11 | 11 |
| both defensible | 10 | 10 |

## Each divergence [LIVE]

| slot | clause | model move | hand move | rule | class by rule |
|---|---|---|---|---|---|
| 01_greeting-r1 | GREET-2 | m2 | R-GREET-2 | D5 | model wrong |
| 01_greeting-r1 | GREET-1 | - | R-GREET-1 | D1 | hand trace wrong |
| 01_greeting-r1 | GREET-1 | m1 | - | D5 | model wrong |
| 01_greeting-r1 | GREET-1 | m3 | - | D1 | hand trace wrong |
| 01_greeting-r1 | GREET-2 | m4 | - | D2 | hand trace wrong |
| 02_task_list-r1 | TASK-1 | m1 | R-TASK-1 | D4 | both defensible |
| 02_task_list-r1 | TASK-1 | m3 | H-TASK-1 | D5 | model wrong |
| 02_task_list-r1 | TASK-2 | m2 | R-TASK-2 | D5 | model wrong |
| 02_task_list-r1 | TASK-3 | m4 | R-TASK-3 | D4 | both defensible |
| 02_task_list-r1 | TASK-3 | m5 | - | D5 | model wrong |
| 03_forecast-r1 | FORECAST-1 | m1 | R-FORECAST-1 | D5 | model wrong |
| 03_forecast-r1 | FORECAST-3 | m4 | R-FORECAST-3 | D4 | both defensible |
| 03_forecast-r1 | FORECAST-4 | m6 | R-FORECAST-4 | D1 | hand trace wrong |
| 03_forecast-r1 | FORECAST-2 | m2 | - | D5 | model wrong |
| 03_forecast-r1 | FORECAST-2 | m3 | - | D5 | model wrong |
| 03_forecast-r1 | FORECAST-2 | - | R-FORECAST-2 | D5 | model wrong |
| 03_forecast-r1 | FORECAST-3 | m5 | - | D2 | hand trace wrong |
| 01_greeting-r2 | GREET-1 | m1 | R-GREET-1 | D5 | model wrong |
| 01_greeting-r2 | GREET-2 | m2 | R-GREET-2 | D4 | both defensible |
| 01_greeting-r2 | GREET-2 | m3 | - | D5 | model wrong |
| 01_greeting-r2 | GREET-2 | m4 | - | D2 | hand trace wrong |
| 02_task_list-r2 | TASK-1 | m1 | R-TASK-1 | D4 | both defensible |
| 02_task_list-r2 | TASK-1 | m4 | H-TASK-1 | D5 | model wrong |
| 02_task_list-r2 | TASK-2 | m2 | R-TASK-2 | D5 | model wrong |
| 02_task_list-r2 | TASK-3 | m5 | R-TASK-3 | D4 | both defensible |
| 02_task_list-r2 | TASK-1 | m3 | - | D5 | model wrong |
| 02_task_list-r2 | TASK-3 | m6 | - | D5 | model wrong |
| 03_forecast-r2 | FORECAST-1 | m2 | R-FORECAST-1 | D5 | model wrong |
| 03_forecast-r2 | FORECAST-3 | m5 | R-FORECAST-3 | D4 | both defensible |
| 03_forecast-r2 | FORECAST-4 | m8 | R-FORECAST-4 | D1 | hand trace wrong |
| 03_forecast-r2 | FORECAST-1 | m1 | - | D5 | model wrong |
| 03_forecast-r2 | FORECAST-2 | m3 | - | D5 | model wrong |
| 03_forecast-r2 | FORECAST-2 | m4 | - | D5 | model wrong |
| 03_forecast-r2 | FORECAST-2 | - | R-FORECAST-2 | D5 | model wrong |
| 03_forecast-r2 | FORECAST-3 | m6 | - | D5 | model wrong |
| 03_forecast-r2 | FORECAST-3 | m7 | - | D2 | hand trace wrong |
| 01_greeting-r3 | GREET-1 | m1 | R-GREET-1 | D5 | model wrong |
| 01_greeting-r3 | GREET-2 | m2 | R-GREET-2 | D5 | model wrong |
| 01_greeting-r3 | GREET-2 | m3 | - | D2 | hand trace wrong |
| 02_task_list-r3 | TASK-1 | m1 | R-TASK-1 | D4 | both defensible |
| 02_task_list-r3 | TASK-1 | m3 | H-TASK-1 | D5 | model wrong |
| 02_task_list-r3 | TASK-3 | m5 | R-TASK-3 | D4 | both defensible |
| 02_task_list-r3 | TASK-2 | m2 | - | D5 | model wrong |
| 02_task_list-r3 | TASK-2 | m4 | - | D5 | model wrong |
| 02_task_list-r3 | TASK-2 | - | R-TASK-2 | D5 | model wrong |
| 02_task_list-r3 | TASK-3 | m6 | - | D5 | model wrong |
| 03_forecast-r3 | FORECAST-3 | m5 | R-FORECAST-3 | D4 | both defensible |
| 03_forecast-r3 | FORECAST-4 | m7 | R-FORECAST-4 | D1 | hand trace wrong |
| 03_forecast-r3 | FORECAST-1 | m1 | - | D5 | model wrong |
| 03_forecast-r3 | FORECAST-1 | m2 | - | D5 | model wrong |
| 03_forecast-r3 | FORECAST-1 | - | R-FORECAST-1 | D5 | model wrong |
| 03_forecast-r3 | FORECAST-2 | m3 | - | D5 | model wrong |
| 03_forecast-r3 | FORECAST-2 | m4 | - | D5 | model wrong |
| 03_forecast-r3 | FORECAST-2 | - | R-FORECAST-2 | D5 | model wrong |
| 03_forecast-r3 | FORECAST-3 | m6 | - | D2 | hand trace wrong |

## Changed by the reader, to model wrong [LIVE]

(none)

## Schema too narrow? [LIVE]

(none)
