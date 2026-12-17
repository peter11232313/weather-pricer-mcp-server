# 007 — Date spans in traceability

_Status: approved by the owner (2026-12-17); open questions answered as proposed. Scope: PROGRESS Next 2 (DEVELOPMENT-LOG 4.6 and
5.11). It changes one grader rule. No new dependency._

## Why
The traceability grader fails any answer number that is not a tool value. A model that reads
`firstDay` 1991-01-01 and `lastDay` 2024-12-31 from `list_cities` and writes "approximately 34
years of data" fails, although the number follows from the tool's own dates. That happened in
both plain smoke runs of `tu-cities` (2026-12-10). The agent passed that case only because its
wording happened to leave the span out (`evals/reports/2026-12-15-agent-smoke/`). This is a
false negative, and it makes the comparison depend on wording.

## Scope
In:
- **Date-span exemption.** An answer integer followed by a span unit is traced when it equals
  the span between two dates in **one** tool call:
  - the dates in that call's result, both structured and text;
  - the dates in that call's arguments, as their own set (for example `first_month` and
    `last_month`).
  - Not the prose tools (`describe_methods`, `search_docs`): dates in the docs are not data
    dates, as their £ figures are not prices (owner, 2026-12-17).
  - Spans are counted both inclusively and exclusively, because "1991 to 2024" is 33 or 34
    years depending on whether 2024 counts.
  - Rules: see Inputs & outputs.
- **Grader version 3.** `GRADER_VERSION` goes from `"2"` to `"3"`, because verdicts can change.
  The README's grader-version line says so.

Out (kept strict on purpose):
- Any other arithmetic: differences, sums, ratios or averages of prices, HDD or statistics.
  Those are the invented numbers the grader exists to catch.
- Fractional spans ("33.9 years") and words for numbers ("thirty-four").
- Spans between dates from two different tool calls, from the question, or from the answer's own
  text.
- Counting seasons ("33 seasons") from the season-year arguments. Plain argument numbers are
  already exempt, and the pricer returns its own counts.
- Re-grading old reports. Their transcripts are git-ignored and their summaries keep their
  grader version. The next report will note version 3.

## Inputs & outputs
- **Dates.** Strings matched by the existing date pattern in `evals/numbers.py`, in two forms:
  `YYYY-MM-DD` (day precision) and `YYYY-MM` (month precision). The text is taken from:
  - the string values in `result_structured`;
  - `result_text`;
  - the string values in `arguments`.

  The two sets are kept apart (result dates and argument dates). Pairs are formed within one
  set of one call only.
- **Span units.** The word right after the number, optionally after one hyphen, a space or
  `**`:
  - `year`/`years`: last year minus first year, and that plus 1;
  - `month`/`months`: the month-index difference, and that plus 1;
  - `day`/`days`: the date difference in days, and that plus 1. Only when both dates have day
    precision.
- **Which tokens.** Only plain non-negative integers count: no currency, `%`, decimals or
  thousands separators. "12,419 days" is already a tool value (`dayCount`).
- **Where.** The check is a new exemption next to the year, count and list-marker exemptions.
  Its helper lives in `evals/numbers.py`, which needs no transcript types: it takes the token,
  the text and the candidate spans. The grader collects the spans per call.

Example (the 2026-12-10 `tu-cities` answer):
- Result dates: 1991-01-01 and 2024-12-31.
- Candidate year spans: 33 and 34. Month spans: 407 and 408. Day spans: 12,418 and 12,419.
- "approximately 34 years" is therefore traced.
- "approximately 35 years" still fails: `untraceable number: 35`.

## Acceptance criteria
- [x] Given the `tu-cities` answer "This gives you a historical dataset spanning approximately
  34 years of weather observations." and a `list_cities` result with `firstDay` 1991-01-01 and
  `lastDay` 2024-12-31, when traceability is graded, then it passes.
- [x] Given the same result, when the answer says "approximately 35 years", then traceability
  fails with `untraceable number: 35`. The same holds for "34 seasons" and "34 tonnes" (no span
  unit), "£34 years" (currency) and "34.0 years" (decimals).
- [x] Exclusive span: given the same result, "33 years" passes. Variants: "a 34-year record"
  and "**34 years**" pass too.
- [x] Months: given a `price_contract` call with arguments `first_month` "2023-11" and
  `last_month` "2024-03", "a 5-month season" and "a 4-month season" pass, and "a 6-month
  season" fails. ("6 months" passes already: 0–10 before a counting word is a count, so the
  hyphen form tests the new rule; owner, 2026-12-17.)
  Argument months give no day spans: "151 days" fails unless a tool value is 151.
- [x] One call only: given one call whose result has only the date 1991-01-01 and another call
  whose result has only 2024-12-31, "34 years" fails.
- [x] Prose tools: given a `search_docs` result whose text has 1991-01-01 and 2024-12-31,
  "34 years" fails.
- [x] Unchanged elsewhere: the existing grader tests pass unchanged (except the version test,
  renamed to `test_grader_version_is_3_for_spec_007`, approved by the owner), and a £ amount that equals
  a span ("£34") still fails when nothing else traces it.
- [x] `GRADER_VERSION == "3"`. The README's grader-version line and CHANGELOG say what changed.
  DEVELOPMENT-LOG records the decision (narrow date spans only) and why.

## Open questions
Answered by the owner (2026-12-17): 1 no, 2 yes.

1. Should a span also count between dates the **question** names (e.g. "from 2023-11 to
   2024-03")? Proposed: no. Question numbers are already exempt one by one, and the failure
   seen in the runs came from tool dates.
2. Count both inclusive and exclusive spans? Proposed: yes. People say "1991–2024" is 34 years
   (inclusive), and a difference of dates is exclusive. Both are honest readings of the same
   two values. Allowing one more value per unit is a small loosening.
