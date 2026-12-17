# 007 — Plan (planner, approved by the owner 2026-12-17)

Owner answers: Q1 the month AC uses the hyphen form ("a 6-month season"), because 0–10 before a
counting word is already a count; Q2 the version test is renamed to
`test_grader_version_is_3_for_spec_007`; the prose tools (`describe_methods`, `search_docs`) give
no span dates.

## Helpers (`evals/numbers.py`, public, no transcript types)
- `SPAN_UNITS`: year/years, month/months, day/days to "year", "month", "day".
- `string_values(obj)`: every string in a JSON-like structure, depth first.
- `dates_in(text)`: matches of `_DATE`; a day date `date.fromisoformat` rejects is dropped.
- `date_spans(dates)`: for each pair of distinct dates in one set, year |Δy| and +1, month
  |Δ(12y+m)| and +1, day |Δdays| and +1 (both day precision only).
- `is_date_span(token, text, spans)`: plain non-negative integer (no decimals, currency, %,
  separator); unit word after optional `**` and one hyphen or space; value in that unit's spans.

## Grader (`evals/graders.py`)
- `_Exempt.date_spans`; `_exempt_values` skips `TEXT_ONLY_TOOLS` calls, builds a result set
  (structured strings + `result_text`) and an argument set per call, unions `date_spans` of
  each. No question or answer dates.
- `_is_exempt` adds `is_date_span`. `GRADER_VERSION = "3"`.

## Tests (`tests/evals/test_eval_date_spans.py`)
AC1 tu-cities "34 years" passes; AC2 "35 years", "34 seasons", "34 tonnes", "£34 years",
"34.0 years" fail; AC3 "33 years", "a 34-year record", "**34 years**" pass; AC4 argument months
2023-11..2024-03: "a 5-month season", "a 4-month season" pass, "a 6-month season" fails,
"151 days" fails (passes with a result value 151); AC5 dates from two calls, or result vs
argument sets, do not pair; AC6 `search_docs`/`describe_methods` dates give no span; AC7 "£34"
fails; AC8 version test renamed. Helper tests: spec example spans, mixed precision, one date,
`dates_in` in longer strings and invalid day dates, question dates give no span.

## Steps (one commit each)
1. Failing tests. 2. Helpers. 3. Grader + version. 4. Docs (README, CHANGELOG, DEVELOPMENT-LOG
section 8, spec ticks, PROGRESS).

## Risks
- Results with many dates widen the candidate spans; a unit word is required, so the loosening
  stays small (note in DEVELOPMENT-LOG).
- `YYYY-MM` can match a non-date; rare, and `extract_numbers` already treats it as a date.
