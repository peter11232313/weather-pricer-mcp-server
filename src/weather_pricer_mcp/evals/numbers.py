"""Finding numbers in text and matching them to tool values (spec 002 "Number traceability").

The rule (DEVELOPMENT-LOG 3.6, plan "Traceability rule"):

* Date tokens (``2001-01``, ``1991-01-01``) are skipped whole, so ``-01`` is never read as -1.
* A number is ``1,234.5`` (commas only in groups of exactly three) or ``1234.5``, with an
  optional currency prefix (£, GBP, $, €) on either side of a sign and an optional ``%``.
* A sign (``-`` or U+2212) counts only after the start, whitespace, ``(``, ``£`` or ``±``; after a
  digit a hyphen is a range (``1991-2023``).
* Digits glued to letters are labels, not numbers (G1, Q05, coverage90, AR(1)).
* An answer value matches a tool value when rounding the tool value (or 100 times it for a ``%``
  token) to the decimals shown, half-up or half-even, gives it. Plain numbers match sign-free
  ("0.98 lower" for -0.977); currency amounts must agree in sign unless the caller allows it
  (`has_negative_cue`), so a negative swap payoff is not passed as a positive one.
* A plain integer followed by year(s), month(s) or day(s) may be the span between two dates of
  one tool call (`date_spans`, `is_date_span`; spec 007).
"""

import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

_CURRENCY = r"(?:£|GBP\s?|\$|€)"
_NUMBER = r"\d{1,3}(?:,\d{3})+(?!\d)(?:\.\d+)?|\d+(?:\.\d+)?"
_TOKEN = re.compile(
    rf"(?<![A-Za-z0-9_])(?P<c1>{_CURRENCY})?(?P<sign>[-−])?(?P<c2>{_CURRENCY})?"
    rf"(?P<num>{_NUMBER})(?P<pct>\s?%)?(?P<c3>\s?(?i:gbp|pounds?|quid)(?![A-Za-z-]))?"
)
_DATE = re.compile(r"(?<!\d)(?:19|20)\d\d-(?:0[1-9]|1[0-2])(?:-\d\d)?(?!\d)")
_SIGN_ALLOWED_AFTER = set(" \t\n\r(£± ")
_LABEL_OPEN = re.compile(r"[A-Za-z]\($")

_MONTHS = (
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sep sept oct nov dec"
)
DATE_WORDS = frozenset(
    (
        "in since from to through until between season seasons winter winters year years "
        "target " + _MONTHS
    ).split()
)
"""Words that make a nearby 1900–2100 integer a year (within 3 words either side)."""


@dataclass(frozen=True)
class NumberToken:
    """A number found in text.

    Attributes:
        text: The matched text, e.g. ``£1,234.50`` or ``80%``.
        value: The signed value, commas removed (``80`` for ``80%``).
        decimals: Decimal places shown (2 for ``464.90``).
        currency: A currency prefix (£, GBP, $, €) or suffix (GBP, pound(s), quid) was present.
        percent: A ``%`` suffix was present.
        span: (start, end) of ``text`` in the source.
    """

    text: str
    value: Decimal
    decimals: int
    currency: bool
    percent: bool
    span: tuple[int, int]

    @property
    def has_separator(self) -> bool:
        """The number was written with thousands separators."""
        return "," in self.text


def extract_numbers(text: str) -> list[NumberToken]:
    """Finds the numbers in ``text``, skipping dates and labels.

    Args:
        text: Any text, e.g. a model answer or a tool result.

    Returns:
        The tokens in order of appearance.
    """
    dates = [m.span() for m in _DATE.finditer(text)]
    tokens: list[NumberToken] = []
    for m in _TOKEN.finditer(text):
        start, end = m.span()
        if any(ds < end and start < de for ds, de in dates):
            continue
        sign = m.group("sign")
        if sign and not m.group("c1") and start > 0 and text[start - 1] not in _SIGN_ALLOWED_AFTER:
            sign = None
        num_start = m.start("num")
        if (
            not sign
            and not m.group("c1")
            and not m.group("c2")
            and _LABEL_OPEN.search(text, 0, num_start)
            and text.startswith(")", m.end("num"))
        ):
            continue  # AR(1)
        if sign is None and m.group("sign"):
            start = m.start("sign") + 1
        number = m.group("num")
        value = Decimal(number.replace(",", ""))
        if sign:
            value = -value
        fraction = number.partition(".")[2]
        tokens.append(
            NumberToken(
                text=text[start:end],
                value=value,
                decimals=len(fraction),
                currency=bool(m.group("c1") or m.group("c2") or m.group("c3")),
                percent=bool(m.group("pct")),
                span=(start, end),
            )
        )
    return tokens


def _decimal(value: int | float | Decimal) -> Decimal | None:
    d = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    return d if d.is_finite() else None


def matches(
    token: NumberToken, value: int | float | Decimal, *, sign_free: bool | None = None
) -> bool:
    """Whether ``token`` shows ``value`` (see the module rule).

    Args:
        token: A number from an answer.
        value: A number from a tool result, question or argument.
        sign_free: Compare absolute values. Default: True for plain numbers, False for currency
            amounts.

    Returns:
        True when the token is ``value`` rounded to the token's decimals.
    """
    if isinstance(value, bool):
        return False
    base = _decimal(value)
    if base is None:
        return False
    if sign_free is None:
        sign_free = not token.currency
    candidates = [base, base * 100] if token.percent else [base]
    shown = abs(token.value) if sign_free else token.value
    step = Decimal(1).scaleb(-token.decimals)
    for candidate in candidates:
        compared = abs(candidate) if sign_free else candidate
        for rounding in (ROUND_HALF_UP, ROUND_HALF_EVEN):
            try:
                if compared.quantize(step, rounding=rounding) == shown:
                    return True
            except InvalidOperation:
                return False
    return False


def numeric_values(obj: Any) -> Iterator[int | float]:
    """Every non-bool number in a JSON-like structure, depth first."""
    if isinstance(obj, bool):
        return
    if isinstance(obj, int | float):
        yield obj
    elif isinstance(obj, dict):
        for item in obj.values():
            yield from numeric_values(item)
    elif isinstance(obj, list | tuple):
        for item in obj:
            yield from numeric_values(item)


COUNT_WORDS = frozenset(
    "target targets season seasons method methods se ses standard sd sds year years month months "
    "day days tool tools call calls decimal decimals place places case cases point points "
    "parameter parameters times".split()
)
"""Nouns after which a 0–10 integer is a count ("5 targets", "2 SE"), not a statistic."""

NEGATIVE_CUES = frozenset(
    "negative minus loss losses lose loses losing deficit debit outflow".split()
)
"""Unambiguous words that make a nearby unsigned £ amount negative ("a loss of £370").

Words like "pays" or "below" are left out: they also appear in correct sentences about a positive
payoff ("the long pays out when the index is above the strike")."""

NEGATIONS = frozenset("not never no non t".split())
"""A cue with one of these up to 2 words before it ("not negative", "not a loss", "isn't
negative", where "isn't" splits into "isn" and "t") does not count."""


def is_small_count(token: NumberToken, text: str) -> bool:
    """A 0–10 plain integer used as a count: followed by a counting noun (`COUNT_WORDS`)."""
    if (
        token.decimals
        or token.currency
        or token.percent
        or token.has_separator
        or not 0 <= token.value <= 10
    ):
        return False
    following = re.match(r"\s*([A-Za-z]+)", text[token.span[1] :])
    return following is not None and following.group(1).lower() in COUNT_WORDS


_SENTENCE_END = re.compile(r"[!?\n;]|\.(?!\d)")


def _sentence_bounds(token: NumberToken, text: str) -> tuple[int, int]:
    start, end = token.span
    lefts = [m.end() for m in _SENTENCE_END.finditer(text, 0, start)]
    right = _SENTENCE_END.search(text, end)
    return (lefts[-1] if lefts else 0, right.start() if right else len(text))


def sentence_around(token: NumberToken, text: str) -> str:
    """The sentence (or line) containing ``token``; a decimal point does not end a sentence."""
    left, right = _sentence_bounds(token, text)
    return text[left:right]


def has_negative_cue(token: NumberToken, text: str) -> bool:
    """A `NEGATIVE_CUES` word within 3 words before the amount (same sentence) or right after."""
    left, right = _sentence_bounds(token, text)
    start, end = token.span
    words_before = re.findall(r"[A-Za-z]+", text[left:start].lower())
    n = len(words_before)
    for i in range(max(0, n - 3), n):
        negated = any(w in NEGATIONS for w in words_before[max(0, i - 2) : i])
        if words_before[i] in NEGATIVE_CUES and not negated:
            return True
    after = re.findall(r"[A-Za-z]+", text[end:right].lower())[:1]
    return any(w in NEGATIVE_CUES for w in after)


def is_list_marker(token: NumberToken, text: str) -> bool:
    """A numbered-list marker at the start of a line ("1. Burn", "2) Normal")."""
    start, end = token.span
    line_start = text.rfind("\n", 0, start) + 1
    return (
        token.decimals == 0
        and not token.currency
        and not text[line_start:start].strip()
        and re.match(r"[.)]\s", text[end : end + 2]) is not None
    )


def is_year_in_date_context(token: NumberToken, text: str) -> bool:
    """A plain 1900–2100 integer used as a year.

    It is a year when it is part of a year range (1991-2023, 1991–2023), the first part of a
    season written ``2023/24``, or within 3 words of a date word (`DATE_WORDS`). The ``24`` of
    ``2023/24`` is a year too.

    Args:
        token: A token from ``text``.
        text: The text the token came from.

    Returns:
        True when the token is a year.
    """
    start, end = token.span
    if token.currency or token.percent or token.has_separator or token.decimals:
        return False
    if token.value < 100 and re.search(r"(?:19|20)\d\d/$", text[:start]):
        return True  # the "24" of 2023/24
    if not 1900 <= token.value <= 2100:
        return False
    if re.search(r"(?:19|20)\d\d\s*[-–—]\s*$", text[max(0, start - 12) : start]):
        return True
    if re.match(r"\s*[-–—]\s*(?:19|20)\d\d(?!\d)", text[end:]):
        return True
    if re.match(r"/\d\d(?!\d)", text[end:]):
        return True
    before = re.findall(r"[A-Za-z]+", text[max(0, start - 80) : start])[-3:]
    after = re.findall(r"[A-Za-z]+", text[end : end + 80])[:3]
    return any(w.lower() in DATE_WORDS for w in (*before, *after))


# --- date spans (spec 007) -------------------------------------------------------------------

SPAN_UNITS = {
    "year": "year",
    "years": "year",
    "month": "month",
    "months": "month",
    "day": "day",
    "days": "day",
}
"""The words after a number that make it a date span, mapped to the unit (spec 007)."""

_SPAN_UNIT_AFTER = re.compile(r"(?:\*\*)?[- ]?([A-Za-z]+)(?![-A-Za-z])")


def string_values(obj: Any) -> Iterator[str]:
    """Every string in a JSON-like structure, depth first.

    Args:
        obj: A JSON-like value, e.g. a tool's structured result or its arguments.

    Yields:
        The strings among dict values (not keys) and list items, bools and numbers skipped.
    """
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for item in obj.values():
            yield from string_values(item)
    elif isinstance(obj, list | tuple):
        for item in obj:
            yield from string_values(item)


def _parse_date(text: str) -> tuple[int, int, date | None] | None:
    """(year, month, day date or None for ``YYYY-MM``), or None when not a real date."""
    try:
        if len(text) == len("YYYY-MM"):
            month = date.fromisoformat(f"{text}-01")
            return month.year, month.month, None
        day = date.fromisoformat(text)
    except ValueError:
        return None
    return day.year, day.month, day


def dates_in(text: str) -> list[str]:
    """The dates (``YYYY-MM-DD`` or ``YYYY-MM``) in ``text``, in order; impossible days dropped.

    Args:
        text: Any text, e.g. a tool result or an argument value.

    Returns:
        The date strings, e.g. ``["1991-01-01", "2023-11"]``.
    """
    return [m.group() for m in _DATE.finditer(text) if _parse_date(m.group()) is not None]


def date_spans(dates: Collection[str]) -> dict[str, set[int]]:
    """The spans between every two distinct dates, by unit, exclusive and inclusive.

    Years and months count calendar units (``1991-01-01`` to ``2024-12-31`` is 33 or 34 years);
    days need both dates at day precision.

    Args:
        dates: Dates from one set (one tool call's result, or its arguments).

    Returns:
        ``{"year": ..., "month": ..., "day": ...}``; empty sets when fewer than two distinct
        dates.
    """
    spans: dict[str, set[int]] = {"year": set(), "month": set(), "day": set()}
    parsed = [p for p in (_parse_date(d) for d in sorted(set(dates))) if p is not None]
    for i, (y1, m1, d1) in enumerate(parsed):
        for y2, m2, d2 in parsed[i + 1 :]:
            years = abs(y2 - y1)
            months = abs((y2 * 12 + m2) - (y1 * 12 + m1))
            spans["year"].update((years, years + 1))
            spans["month"].update((months, months + 1))
            if d1 is not None and d2 is not None:
                days = abs((d2 - d1).days)
                spans["day"].update((days, days + 1))
    return spans


def is_date_span(token: NumberToken, text: str, spans: Mapping[str, Collection[int]]) -> bool:
    """A plain integer followed by a span unit (`SPAN_UNITS`) whose value is one of ``spans``.

    The unit may follow after ``**``, one hyphen or one space ("34 years", "34-year",
    "**34** years"), not inside a compound ("34 year-on-year"). Currency, percentages, decimals
    and thousands separators never count.

    Args:
        token: A token from ``text``.
        text: The text the token came from.
        spans: Allowed spans by unit, from `date_spans`.

    Returns:
        True when the token is such a span.
    """
    if token.decimals or token.currency or token.percent or token.has_separator or token.value < 0:
        return False
    following = _SPAN_UNIT_AFTER.match(text, token.span[1])
    if following is None:
        return False
    unit = SPAN_UNITS.get(following.group(1).lower())
    return unit is not None and int(token.value) in spans.get(unit, ())
