"""Unit tests for the parsing helpers of the explore service."""

from datetime import date

import pytest

from app.features.explore.services import parse_count, parse_date, parse_tags, parse_text

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "value, expected",
    [
        ("iot, home", ["iot", "home"]),
        (" iot ,, home ,", ["iot", "home"]),
        (["iot", " home ", ""], ["iot", "home"]),
        ("", []),
        (None, []),
        (42, []),
        (["iot", 3], ["iot"]),
    ],
)
def test_parse_tags(value, expected):
    assert parse_tags(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2024-02-01", date(2024, 2, 1)),
        (" 2024-02-01 ", date(2024, 2, 1)),
        (date(2024, 2, 1), date(2024, 2, 1)),
        ("2024-02-30", None),
        ("01/02/2024", None),
        ("", None),
        (None, None),
        (20240201, None),
    ],
)
def test_parse_date(value, expected):
    assert parse_date(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("3", 3),
        (" 3 ", 3),
        (0, 0),
        (7, 7),
        ("-1", None),
        (-1, None),
        ("2.5", None),
        (2.5, None),
        ("many", None),
        ("", None),
        (None, None),
        (True, None),
    ],
)
def test_parse_count(value, expected):
    assert parse_count(value) == expected


@pytest.mark.parametrize("value, expected", [(" Alice ", "Alice"), ("", ""), (None, ""), (5, "")])
def test_parse_text(value, expected):
    assert parse_text(value) == expected
