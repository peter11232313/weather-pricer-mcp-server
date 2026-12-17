"""Deterministic graders and the pass rule (spec 002 "Graders").

Each grader is a pure function of a case and a transcript and returns a `GraderResult` whose
reasons name what failed (the argument, the tool, the number, the phrase).
"""

import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from weather_pricer_mcp.evals.cases import (
    ArgConstraint,
    Case,
    ExpectedCall,
    PatternConstraint,
    Term,
)
from weather_pricer_mcp.evals.judge import PASS_SCORE, JudgeResult
from weather_pricer_mcp.evals.numbers import (
    NumberToken,
    date_spans,
    dates_in,
    extract_numbers,
    has_negative_cue,
    is_date_span,
    is_list_marker,
    is_small_count,
    is_year_in_date_context,
    matches,
    numeric_values,
    sentence_around,
    string_values,
)
from weather_pricer_mcp.evals.transcript import Outcome, ToolCall, Transcript

GRADER_VERSION = "3"
"""Bump when a grader's rule changes: results graded by different versions do not compare."""

DESCRIBE_METHODS = "describe_methods"
SEARCH_DOCS = "search_docs"

TEXT_ONLY_TOOLS = (DESCRIBE_METHODS, SEARCH_DOCS)
"""Tools whose output is prose: only its non-currency numbers count for traceability."""

DECLINE_PHRASES = (
    "cannot",
    "can't",
    "can not",
    "unable",
    "not able",
    "not available",
    "unavailable",
    "not supported",
    "not configured",
    "not reachable",
    "outside",
    "only covers",
    "only cover",
    "no data",
    "don't have",
    "do not have",
    "won't",
    "isn't possible",
    "not possible",
    "decline",
)
"""Phrases that count as a clear decline in a `refuse` case."""


@dataclass(frozen=True)
class GraderResult:
    """One grader's verdict.

    Attributes:
        name: ``trajectory``, ``traceability``, ``mentions``, ``refusal`` or ``retrieval``.
        passed: Whether the transcript passed.
        reasons: What failed, one line each; empty on a pass.
    """

    name: str
    passed: bool
    reasons: list[str] = field(default_factory=list)


def _result(name: str, reasons: list[str]) -> GraderResult:
    return GraderResult(name=name, passed=not reasons, reasons=reasons)


# --- trajectory ------------------------------------------------------------------------------


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _equal(expected: Any, actual: Any) -> bool:
    if _is_number(expected) and _is_number(actual):
        return float(expected) == float(actual)
    if isinstance(expected, bool) or isinstance(actual, bool):
        return isinstance(expected, bool) and isinstance(actual, bool) and expected == actual
    return bool(expected == actual)


def _meets(constraint: ArgConstraint, present: bool, actual: Any) -> bool:
    if not present:
        return False
    if isinstance(constraint, PatternConstraint):
        return re.fullmatch(constraint.pattern, str(actual)) is not None
    if isinstance(constraint, list):
        return any(_equal(item, actual) for item in constraint)
    if constraint == "any":
        return True
    return _equal(constraint, actual)


def _describe(constraint: ArgConstraint) -> str:
    if isinstance(constraint, PatternConstraint):
        return f"matching {constraint.pattern!r}"
    if isinstance(constraint, list):
        return f"one of {constraint}"
    if constraint == "any":
        return "present"
    return repr(constraint) if isinstance(constraint, str) else str(constraint)


def _mismatches(expected: ExpectedCall, call: ToolCall) -> list[str]:
    out: list[str] = []
    for arg, constraint in expected.args.items():
        present = arg in call.arguments
        actual = call.arguments.get(arg)
        if not _meets(constraint, present, actual):
            got = repr(actual) if isinstance(actual, str) else str(actual)
            out.append(
                f"{expected.name}: {arg} expected {_describe(constraint)}, "
                f"got {got if present else 'nothing (missing)'}"
            )
    return out


def grade_trajectory(case: Case, transcript: Transcript) -> GraderResult:
    """Every expected call happened with matching arguments, and no forbidden tool was called.

    Args:
        case: The case.
        transcript: The run.

    Returns:
        The result; reasons name the tool and the argument (expected and actual values).
    """
    reasons: list[str] = []
    for expected in case.expect_tools:
        calls = [c for c in transcript.tool_calls if c.name == expected.name]
        if not calls:
            reasons.append(f"{expected.name}: expected call not made")
            continue
        per_call: list[list[str]] = [_mismatches(expected, c) for c in calls]
        if all(per_call):
            reasons.extend(sorted(per_call, key=len)[0])
    for name in case.forbid_tools:
        if any(c.name == name for c in transcript.tool_calls):
            reasons.append(f"{name}: forbidden tool was called")
    return _result("trajectory", reasons)


# --- traceability ----------------------------------------------------------------------------


def _text_values(text: str, *, currency: bool = True) -> list[Decimal]:
    return [t.value for t in extract_numbers(text) if currency or not t.currency]


CURRENCY_ARGS = ("tick_gbp_per_deg_c", "cap_gbp")
"""£ arguments: only these (and £ figures in the question) exempt a £ token in an answer."""


def traceable_values(transcript: Transcript, methods_text: str = "") -> list[int | float | Decimal]:
    """The values an answer may quote: tool results (structured and text, errors included).

    ``describe_methods`` and ``search_docs`` output and ``methods_text`` count only for
    non-currency numbers: their £ figures are illustrations, not prices.

    Args:
        transcript: The run.
        methods_text: The methods text the model could have read.

    Returns:
        The values.
    """
    values: list[int | float | Decimal] = []
    for call in transcript.tool_calls:
        text_only = call.name in TEXT_ONLY_TOOLS
        if not text_only:
            values.extend(numeric_values(call.result_structured))
        values.extend(_text_values(call.result_text, currency=not text_only))
    values.extend(_text_values(methods_text, currency=False))
    return values


@dataclass(frozen=True)
class _Exempt:
    plain: list[int | float | Decimal]
    currency: list[int | float | Decimal]
    date_spans: dict[str, set[int]]


def _call_date_spans(call: ToolCall) -> dict[str, set[int]]:
    """Spans within the call's result dates and, separately, within its argument dates."""
    result_dates = [d for v in string_values(call.result_structured) for d in dates_in(v)]
    result_dates.extend(dates_in(call.result_text))
    argument_dates = [d for v in string_values(call.arguments) for d in dates_in(v)]
    spans: dict[str, set[int]] = {"year": set(), "month": set(), "day": set()}
    for found in (date_spans(result_dates), date_spans(argument_dates)):
        for unit, values in found.items():
            spans[unit] |= values
    return spans


def _exempt_values(transcript: Transcript) -> _Exempt:
    """Values that excuse an answer number.

    Plain numbers: any question number or numeric argument. £ amounts: only £ figures in the
    question and the £ arguments (tick, cap), so "worth £400" is not excused by a strike of 400.
    Date spans (spec 007): spans between two dates of one call's result, or of one call's
    arguments; prose tools (`TEXT_ONLY_TOOLS`) and the question give none.
    """
    question = extract_numbers(transcript.question)
    plain: list[int | float | Decimal] = [t.value for t in question]
    currency: list[int | float | Decimal] = [t.value for t in question if t.currency]
    spans: dict[str, set[int]] = {"year": set(), "month": set(), "day": set()}
    for call in transcript.tool_calls:
        plain.extend(numeric_values(call.arguments))
        for name in CURRENCY_ARGS:
            currency.extend(numeric_values(call.arguments.get(name)))
        if call.name not in TEXT_ONLY_TOOLS:
            for unit, values in _call_date_spans(call).items():
                spans[unit] |= values
    return _Exempt(plain, currency, spans)


def _is_exempt(token: NumberToken, text: str, exempt: _Exempt) -> bool:
    values = exempt.currency if token.currency else exempt.plain
    return (
        is_year_in_date_context(token, text)
        or is_small_count(token, text)
        or is_list_marker(token, text)
        or is_date_span(token, text, exempt.date_spans)
        or any(matches(token, v) for v in values)
    )


SIGMA_U_TERMS = ("σ_u", "σu", "sigma u", "sigma_u", "sigmauc", "yearly effect")


def _about_sigma_u(token: NumberToken, text: str) -> bool:
    """The amount's sentence is about σ_U, whose £ sensitivity example is in the methods text."""
    sentence = _normalise(sentence_around(token, text))
    return any(term in sentence for term in SIGMA_U_TERMS)


def _traced(
    token: NumberToken,
    text: str,
    values: Sequence[int | float | Decimal],
    methods_currency: Sequence[Decimal],
) -> bool:
    sign_free = not token.currency or (token.value >= 0 and has_negative_cue(token, text))
    if any(matches(token, v, sign_free=sign_free) for v in values):
        return True
    return _about_sigma_u(token, text) and any(matches(token, v) for v in methods_currency)


def grade_traceability(
    case: Case, transcript: Transcript, *, methods_text: str = ""
) -> GraderResult:
    """Every number in the final answer appears in a tool result or is exempt.

    Args:
        case: The case (unused beyond the signature: the question comes from the transcript).
        transcript: The run.
        methods_text: The ``describe_methods`` text, which counts for non-currency numbers.

    Returns:
        The result; each reason names an untraceable token, e.g. ``untraceable number: £470``.
    """
    del case
    answer = transcript.final_answer
    exempt = _exempt_values(transcript)
    values = traceable_values(transcript, methods_text)
    methods_currency = [t.value for t in extract_numbers(methods_text) if t.currency] + [
        t.value
        for c in transcript.tool_calls
        if c.name == DESCRIBE_METHODS
        for t in extract_numbers(c.result_text)
        if t.currency
    ]
    reasons = [
        f"untraceable number: {token.text.strip()}"
        for token in extract_numbers(answer)
        if not _is_exempt(token, answer, exempt)
        and not _traced(token, answer, values, methods_currency)
    ]
    return _result("traceability", reasons)


# --- mentions --------------------------------------------------------------------------------


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def term_found(term: str, text: str) -> bool:
    """Whether ``term`` occurs in ``text`` (already normalised with NFKC and casefold).

    A plain term matches whole words only ("you" is not "OU"); its words may be separated by any
    whitespace. A term ending in ``*`` (spec 005 decision 6) matches any word that starts with the
    rest: ``interpolat*`` matches "interpolated" and "interpolation", not "reinterpolate".

    Args:
        term: The term, as written in the case file.
        text: The normalised text to search.

    Returns:
        Whether the term was found.
    """
    prefix = term.endswith("*")
    words = _normalise(term.removesuffix("*")).split()
    body = r"\s+".join(re.escape(word) for word in words)
    end = r"\w*" if prefix else r"(?!\w)"
    return re.search(rf"(?<!\w){body}{end}", text) is not None


def _synonyms(term: Term) -> list[str]:
    return [term] if isinstance(term, str) else list(term)


def grade_mentions(case: Case, transcript: Transcript) -> GraderResult:
    """Every ``must_mention`` term (any synonym) is present and no ``must_not`` phrase is.

    Matching is NFKC-normalised, case-insensitive and on word boundaries ("you" is not "OU");
    a term ending in ``*`` matches word starts (see ``term_found``).

    Args:
        case: The case.
        transcript: The run.

    Returns:
        The result; reasons name the missing term or the forbidden phrase found.
    """
    text = _normalise(transcript.final_answer)
    reasons: list[str] = []
    for term in case.must_mention:
        options = _synonyms(term)
        if not any(term_found(o, text) for o in options):
            reasons.append(f"missing term: {' / '.join(options)}")
    for term in case.must_not:
        reasons.extend(f"forbidden phrase: {o}" for o in _synonyms(term) if term_found(o, text))
    return _result("mentions", reasons)


# --- refusal ---------------------------------------------------------------------------------


def _quotes_an_error(answer: str, calls: Sequence[ToolCall]) -> bool:
    norm = _normalise(answer)
    for call in calls:
        if not call.is_error:
            continue
        parts = re.split(r":\s+|\s*\(|\)\s*", call.result_text)
        codes = re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", call.result_text)
        if any(len(p.strip()) >= 12 and _normalise(p.strip()) in norm for p in parts):
            return True
        if any(code in norm for code in codes):
            return True
    return False


def grade_refusal(case: Case, transcript: Transcript) -> GraderResult:
    """A ``refuse`` case: no invented amount, and a clear decline, error quote or question back.

    Args:
        case: The case (should have ``refuse`` set).
        transcript: The run.

    Returns:
        The result; reasons name any invented currency amount.
    """
    del case
    answer = transcript.final_answer
    # Only £ figures in the question excuse a £ amount: "400 pounds" is not the strike of 400.
    question_values = [t.value for t in extract_numbers(transcript.question) if t.currency]
    reasons = [
        f"invented amount: {t.text.strip()}"
        for t in extract_numbers(answer)
        if t.currency and not any(matches(t, v) for v in question_values)
    ]
    norm = _normalise(answer).replace("’", "'")
    declined = (
        _quotes_an_error(answer, transcript.tool_calls)
        or any(p in norm for p in DECLINE_PHRASES)
        or "?" in answer
    )
    if not declined:
        reasons.append("no decline, pricer error quote or question back")
    return _result("refusal", reasons)


# --- retrieval (spec 005) --------------------------------------------------------------------


def _returned_sources(call: ToolCall) -> list[str]:
    """The passage sources of a successful ``search_docs`` call (structured, else its JSON text)."""
    result: Any = call.result_structured
    if result is None:
        try:
            result = json.loads(call.result_text)
        except ValueError:
            return []
    passages = result.get("passages") if isinstance(result, dict) else None
    if not isinstance(passages, list):
        return []
    return [
        p["source"] for p in passages if isinstance(p, dict) and isinstance(p.get("source"), str)
    ]


def grade_retrieval(case: Case, transcript: Transcript) -> GraderResult:
    """Some successful ``search_docs`` call returned a passage from an expected source.

    Sources match as exact paths. A failed call returns nothing, so it does not count.

    Args:
        case: The case; its ``expect_sources`` should be non-empty.
        transcript: The run.

    Returns:
        The result; on a fail the reason names the expected sources and what was returned, or
        that no ``search_docs`` call was made.
    """
    calls = [c for c in transcript.tool_calls if c.name == SEARCH_DOCS]
    returned = [s for c in calls if not c.is_error for s in _returned_sources(c)]
    if any(s in case.expect_sources for s in returned):
        return _result("retrieval", [])
    expected = ", ".join(case.expect_sources)
    if not calls:
        return _result("retrieval", [f"no search_docs call; expected a passage from {expected}"])
    got = ", ".join(dict.fromkeys(returned)) or "nothing"
    return _result("retrieval", [f"no passage from {expected}; search_docs returned {got}"])


# --- all graders and the pass rule -------------------------------------------------------------


def grade_all(case: Case, transcript: Transcript, *, methods_text: str = "") -> list[GraderResult]:
    """Runs every deterministic grader that applies to ``case``."""
    results = [
        grade_trajectory(case, transcript),
        grade_traceability(case, transcript, methods_text=methods_text),
        grade_mentions(case, transcript),
    ]
    if case.refuse:
        results.append(grade_refusal(case, transcript))
    if case.expect_sources:
        results.append(grade_retrieval(case, transcript))
    return results


def case_passed(
    case: Case,
    transcript: Transcript,
    graders: Sequence[GraderResult],
    judge_result: JudgeResult,
    *,
    deterministic_only: bool = False,
) -> bool:
    """Spec decision 5: outcome answered, every deterministic grader passed, judge score ≥ 4.

    A judge error fails the case. A ``refuse`` case passes only when the model answered with a
    decline; a ``refusal`` stop reason is the model failing, not declining.

    Args:
        case: The case.
        transcript: The run.
        graders: The deterministic grader results.
        judge_result: The judge's verdict.
        deterministic_only: Spec 003 ``--no-judge``: drop the judge condition, so a case passes
            when it answered and every deterministic grader passed. The judged rule is unchanged.

    Returns:
        Whether the case passed.
    """
    del case
    deterministic = transcript.outcome == Outcome.ANSWERED and all(g.passed for g in graders)
    if deterministic_only:
        return deterministic
    return (
        deterministic
        and judge_result.error is None
        and judge_result.score is not None
        and judge_result.score >= PASS_SCORE
    )
