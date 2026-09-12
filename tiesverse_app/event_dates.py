"""Reading the dates people actually type for a session.

The listing's date has always been free text, and people write dates the way
people write dates: "12 July 2026", "Apr 10-11, 2026", "26th and 27th September
2026". That last form parses as nothing at all in JavaScript, so a two-day
workshop dropped out of "upcoming" and looked like it had never been scheduled.

This turns the typed text into a start day and, when the session really has a
second day, an end day. It never rewrites what was typed: the original string
stays the thing visitors read, because it reads better than any format a
machine would choose.

Two separate days, not a continuous run. A workshop on the 26th and the 27th
meets on those two days and goes home in between; end_date records the last
day, not an unbroken stretch of hours.
"""
import re
from datetime import date

MONTHS = {
    'jan': 1, 'january': 1, 'feb': 2, 'february': 2, 'mar': 3, 'march': 3,
    'apr': 4, 'april': 4, 'may': 5, 'jun': 6, 'june': 6, 'jul': 7, 'july': 7,
    'aug': 8, 'august': 8, 'sep': 9, 'sept': 9, 'september': 9,
    'oct': 10, 'october': 10, 'nov': 11, 'november': 11, 'dec': 12,
    'december': 12,
}

# '1st', '22nd', '3rd', '14th' -> the number. Written dates are full of these
# and every parser chokes on them.
_ORDINAL = re.compile(r'(\d{1,2})(st|nd|rd|th)\b', re.I)


def _month(word):
    return MONTHS.get(re.sub(r'[^a-z]', '', (word or '').lower()))


def parse_dates(text):
    """(start, end) as dates. end is None unless a second day was really given.

    Returns (None, None) when nothing resembling a date is in there, which is
    honest: a blank start is better than a guessed one that silently sorts a
    session into the wrong place.
    """
    s = (text or '').strip()
    if not s:
        return None, None

    cleaned = _ORDINAL.sub(r'\1', s)          # 26th -> 26
    year_m = re.search(r'(20\d{2})', cleaned)
    if not year_m:
        return None, None
    year = int(year_m.group(1))

    month = None
    for word in re.findall(r'[A-Za-z]+', cleaned):
        m = _month(word)
        if m:
            month = m
            break
    if not month:
        return None, None

    # Every day-of-month mentioned, in the order written. The year is dropped
    # so '2026' is not mistaken for a day.
    days = [int(d) for d in re.findall(r'\b(\d{1,2})\b', cleaned)]
    days = [d for d in days if 1 <= d <= 31]
    if not days:
        return None, None

    def make(d):
        try:
            return date(year, month, d)
        except ValueError:
            return None                        # 31 February and friends

    start = make(days[0])
    if start is None:
        return None, None

    # A second day only counts when it is genuinely later. '10-11' and
    # '26 and 27' both land here; '12 July 2026' leaves end as None.
    end = None
    for d in days[1:]:
        cand = make(d)
        if cand and cand > start:
            end = cand
    return start, end


def display(start, end, fallback=''):
    """How a session's dates read on a page.

    One day: '12 July 2026'. Two days in a month: '26-27 September 2026'.
    Across months: '30 April - 1 May 2026'. Falls back to whatever was typed
    when the dates were never parsed, so nothing ever shows a blank.
    """
    if not start:
        return fallback
    if not end or end == start:
        return f'{start.day} {start:%B %Y}'
    if (start.year, start.month) == (end.year, end.month):
        return f'{start.day}-{end.day} {start:%B %Y}'
    if start.year == end.year:
        return f'{start.day} {start:%B} - {end.day} {end:%B %Y}'
    return f'{start.day} {start:%B %Y} - {end.day} {end:%B %Y}'
