from datetime import date

import pytest

from app.agent.dates import find_dates

TODAY = date(2030, 1, 7)  # A Monday


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("kal 10 baje", [8]),
        ("कल सुबह", [8]),
        ("परसों आना है", [9]),
        ("parso", [9]),
        ("the day after tomorrow", [9]),
        ("aaj hi", [7]),
        ("Is Sunday subah", [13]),
        ("संडे को", [13]),
        ("रविवार", [13]),
        ("itwaar ko", [13]),
        ("next Friday", [11, 18]),
        ("अगले शुक्रवार", [11, 18]),
        ("Monday", [7, 14]),
        ("13 January ko", [13]),
        ("January 13th", [13]),
        ("Tuesday, 15 January", [15]),
        ("13 तारीख", [13]),
        ("Sunday nahi, Saturday", [12]),
        ("Tuesday wali appointment Thursday ko kar do", [10]),
        ("kal se bukhar hai, parso dikhana hai", [9]),
        ("fever since Sunday, can I come tomorrow", [8]),
        ("10 baje", []),
        ("number 9876543210", []),
        ("aajkal dard hai", []),
        ("31 February", []),
    ],
)
def test_find_dates(text: str, days: list[int]) -> None:
    assert find_dates(text, TODAY).wanted == {date(2030, 1, day) for day in days}


def test_refused_date() -> None:
    named = find_dates("Sunday ko nahi aa sakta", TODAY)

    assert not named.wanted
    assert named.refused == {date(2030, 1, 13)}


def test_past_day_means_next_year() -> None:
    assert find_dates("3 January", TODAY).wanted == {date(2031, 1, 3)}
