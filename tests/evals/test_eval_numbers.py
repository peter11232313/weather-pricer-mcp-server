"""Spec 002 traceability building blocks (plan "Traceability rule"): extract_numbers, matches."""

from decimal import Decimal

import pytest

from weather_pricer_mcp.evals.numbers import NumberToken, extract_numbers, matches


def _values(text: str) -> list[Decimal]:
    return [t.value for t in extract_numbers(text)]


# --- tokenising ------------------------------------------------------------------------------


def test_extract_numbers_currency_and_thousands_separator() -> None:
    (token,) = extract_numbers("The burn price is £1,234.50 per contract.")

    assert token.value == Decimal("1234.50")
    assert token.decimals == 2
    assert token.currency
    assert not token.percent
    assert "1,234.50" in token.text


@pytest.mark.parametrize("text", ["GBP 460.55", "$460.55", "€460.55", "£460.55"])
def test_extract_numbers_currency_prefixes_are_recognised(text: str) -> None:
    (token,) = extract_numbers(text)

    assert token.value == Decimal("460.55")
    assert token.currency


def test_extract_numbers_plain_number_has_no_currency_and_counts_decimals() -> None:
    (token,) = extract_numbers("variance ratio 1.13")

    assert token.value == Decimal("1.13")
    assert token.decimals == 2
    assert not token.currency


def test_extract_numbers_integer_has_zero_decimals() -> None:
    (token,) = extract_numbers("about £461")

    assert token.value == Decimal("461")
    assert token.decimals == 0


def test_extract_numbers_span_points_at_the_number() -> None:
    text = "ratio 1.13 here"
    (token,) = extract_numbers(text)

    start, end = token.span
    assert "1.13" in text[start:end]


def test_extract_numbers_comma_is_thousands_only_in_groups_of_three() -> None:
    assert _values("values 1,23 and 12,345") == [Decimal("1"), Decimal("23"), Decimal("12345")]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("slope -0.977 per year", Decimal("-0.977")),
        ("slope −0.977 per year", Decimal("-0.977")),  # U+2212 minus sign
        ("(-0.977)", Decimal("-0.977")),
        ("-0.977 at the start", Decimal("-0.977")),
    ],
)
def test_extract_numbers_sign_counts_after_start_space_or_paren(text: str, value: Decimal) -> None:
    assert _values(text) == [value]


@pytest.mark.parametrize("text", ["-£5.25", "£-5.25", "−£5.25", "£−5.25"])
def test_extract_numbers_currency_on_either_side_of_the_sign(text: str) -> None:
    (token,) = extract_numbers(text)

    assert token.value == Decimal("-5.25")
    assert token.currency


def test_extract_numbers_hyphen_after_digit_is_a_range_not_a_sign() -> None:
    assert _values("seasons 1991-2023") == [Decimal("1991"), Decimal("2023")]


def test_extract_numbers_en_dash_range_with_percent() -> None:
    tokens = extract_numbers("the 5–95% range")

    assert [t.value for t in tokens] == [Decimal("5"), Decimal("95")]
    assert tokens[1].percent
    assert tokens[0].value > 0


def test_extract_numbers_percent_suffix() -> None:
    (token,) = extract_numbers("coverage was 80%")

    assert token.value == Decimal("80")
    assert token.percent


@pytest.mark.parametrize("text", ["first month 2001-01", "fit from 1991-01-01", "1985-01-31"])
def test_extract_numbers_date_tokens_are_skipped_whole(text: str) -> None:
    assert _values(text) == []


def test_extract_numbers_no_numbers_gives_empty_list() -> None:
    assert extract_numbers("OU is lower because of its trend.") == []


# --- matching (plan: Decimal(repr(t)), |t| or 100*t for %, HALF_UP or HALF_EVEN to d places) ---


def _token(text: str) -> NumberToken:
    (token,) = extract_numbers(text)
    return token


@pytest.mark.parametrize(
    ("answer", "value", "expected"),
    [
        # Spec AC known answers against the burn price 460.54545454545456 (recorded fixture).
        ("£460.55", 460.54545454545456, True),
        ("£461", 460.54545454545456, True),
        ("£460.5", 460.54545454545456, True),  # 460.545... to 1 place is 460.5
        ("£460.6", 460.55, True),  # 460.55 to 1 place: HALF_UP 460.6
        ("£470", 460.54545454545456, False),
        ("£460.54", 460.54545454545456, False),
        # Rounding ties: 0.125 to 2 places is 0.13 (HALF_UP) or 0.12 (HALF_EVEN); both allowed.
        ("0.13", 0.125, True),
        ("0.12", 0.125, True),
        ("0.11", 0.125, False),
        # Sign-free match: "0.98 lower" for -0.977.
        ("0.98", -0.977, True),
        ("-0.98", -0.977, True),
        # A fraction shown as a percentage: 0.8 as 80%; the plain value also matches a % token.
        ("80%", 0.8, True),
        ("80%", 80.0, True),
        ("80", 0.8, False),
        ("85%", 0.8, False),
        # Integers in tool values.
        ("33", 33, True),
        ("2,000", 2000, True),
        # Trailing zeros shown are decimals shown: 464.8951... to 2 places.
        ("464.90", 464.8951566885961, True),
        ("0.030", 0.03017916890220143, True),
    ],
)
def test_matches_known_answers(answer: str, value: float, expected: bool) -> None:
    assert matches(_token(answer), value) is expected


@pytest.mark.parametrize("text", ["400 pounds", "400 GBP", "400 pound", "about 400 quid"])
def test_extract_numbers_currency_suffixes_are_recognised(text: str) -> None:
    (token,) = extract_numbers(text)

    assert token.value == Decimal("400")
    assert token.currency


def test_extract_numbers_word_starting_like_a_currency_is_not_one() -> None:
    (token,) = extract_numbers("400 poundsterling")

    assert not token.currency


@pytest.mark.parametrize("text", ["400 Pounds", "400 POUNDS", "400 gbp"])
def test_extract_numbers_currency_suffix_is_case_insensitive(text: str) -> None:
    (token,) = extract_numbers(text)

    assert token.currency


def test_extract_numbers_pound_days_is_not_currency() -> None:
    (token,) = extract_numbers("5 pound-days")

    assert not token.currency
