"""
Time range handling.

:class:`TimeRange` normalizes the several ways a caller can ask for a period
(a string, a ``(start, end)`` pair, a list, a slice, or None for everything)
into a start and an end. A range includes both: ``[start, end]``.
"""

import datetime as dt
import re
from typing import TypeAlias

import numpy as np
import pandas as pd

# Type Aliases for TimeRange inputs

#: One end of a time range. It is a string, a ``datetime`` (time zone-aware
#: ones are converted to UTC), a ``date`` (read as the string of that day is),
#: a ``numpy.datetime64``, or None for no bound.
TimeObject: TypeAlias = str | dt.datetime | dt.date | np.datetime64 | None

#: A ``(start, end)`` tuple of two time objects.
TimeRangeTuple: TypeAlias = tuple[TimeObject, TimeObject]

#: A ``[start, end]`` list of two time objects.
TimeRangeList: TypeAlias = list[TimeObject]

#: Every form of the ``time_range`` argument. It is a string, a tuple or list
#: of two time objects, a slice, or None for everything. See
#: :ref:`input-time-range`.
TimeRangeTypes = str | TimeRangeTuple | TimeRangeList | slice | None

# Each component needs the one before it, so "2024-1-5" fails instead of
# being read as year 2024, hour 1. Only a UTC offset is accepted.
_ISO8601 = re.compile(
    r"^(?P<year>\d{4})"
    r"(?:-?(?P<month>\d{2})"
    r"(?:-?(?P<day>\d{2})"
    r"(?:[T\s](?P<hour>\d{1,2})"
    r"(?::?(?P<minute>\d{2})"
    r"(?::?(?P<second>\d{2}(?:\.\d{1,6})?))?"
    r")?)?)?)?"
    r"(?:Z|[+-]00:?00)?$"
)


def _naive_utc(values: pd.Series, **kwargs) -> pd.Series:
    """
    Parse times as naive UTC, the form uataq's tables and time ranges use.

    A time with a UTC offset (``Z``, ``-06:00``) is converted to UTC; one
    without is taken as UTC. Without ``utc=True`` pandas would keep the offset,
    and the slice against a naive time range would raise (#207). ``kwargs``
    go to :func:`pandas.to_datetime` (``format``, ``unit``, ``errors``).
    """
    return pd.to_datetime(values, utc=True, **kwargs).dt.tz_localize(None)


def _scalar_naive_utc(time: dt.datetime) -> dt.datetime:
    """Convert a time zone-aware datetime to naive UTC; leave a naive one alone."""
    if time.tzinfo is None:
        return time
    return pd.Timestamp(time).tz_convert("UTC").tz_localize(None)


#: The finest step pandas times resolve. An included end one step before an
#: instant takes everything up to, but not including, that instant.
_NS = pd.Timedelta(1, "ns")


def _invalid_time(which: str, value: object) -> str:
    """Return the error message for a start or end of an unsupported type."""
    return (
        f"Invalid {which} time {value!r}: use a string such as '2024-06', a "
        "datetime, a date, a numpy datetime64, or None"
    )


class TimeRange:
    """
    TimeRange class to represent a time range with start and end times.

    The range includes both ends, ``start <= t <= end``, so a sample exactly
    at the end is in it. A string end is the last instant of the period it
    names: ``TimeRange("2024-06")`` ends at ``2024-06-30 23:59:59.999999999``,
    so it holds all of June and nothing of July. Two ranges that meet at an
    instant, ``[a, b]`` and ``[b, c]``, both hold a sample at ``b``.

    Parameters
    ----------
    time_range : TimeRange | str | tuple | list | slice | None
        The whole range in one argument (see :ref:`input-time-range`). Cannot
        be combined with ``start`` or ``end``.
    start : TimeObject
        The start, when the two ends are given apart from ``time_range``.
    end : TimeObject
        The end, when the two ends are given apart from ``time_range``.

    Attributes
    ----------
    start : dt.datetime | None
        The start time of the time range.
    end : dt.datetime | None
        The end time of the time range.
    total_seconds : float
        The total number of seconds in the time range.
    """

    def __init__(
        self,
        time_range: "TimeRange | TimeRangeTypes" = None,
        start: TimeObject = None,
        end: TimeObject = None,
    ):
        """
        Initialize a TimeRange object with the specified time range.

        Raises
        ------
        ValueError
            If ``time_range`` is given together with ``start`` or ``end``, or
            it is not a string, a pair, a slice or a ``TimeRange`` (an empty
            string or list is not "everything": pass None for that), or the
            start is after the end.
        """
        if time_range is not None and (start is not None or end is not None):
            raise ValueError("Cannot specify both time_range and start/end")

        self._start = None
        self._end = None

        if isinstance(time_range, TimeRange):
            start, end = time_range.start, time_range.end
        elif time_range is None:
            pass  # everything, or the start and end given
        elif isinstance(time_range, str):
            # Handle the case when time_range is a string
            start = TimeRange.parse_iso(time_range)
            end = TimeRange.parse_iso(time_range, inclusive=True)
        elif isinstance(time_range, (list, tuple)) and len(time_range) == 2:
            # Handle the case when time_range is a list/tuple
            #   representing start and end
            start, end = time_range
        elif isinstance(time_range, slice):
            # Handle the case when time_range is a slice
            start, end = time_range.start, time_range.stop
        else:
            raise ValueError(
                f"Invalid time_range {time_range!r}. Use a string such as "
                "'2024-06', a [start, end] pair, a slice, or None for "
                "everything."
            )

        self.start = start
        self.end = end
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError(
                f"Invalid time_range: the start ({self.start}) is after the "
                f"end ({self.end}); a date given as the end ends at the end of "
                "that day."
            )

    def __repr__(self):
        return f"TimeRange(start={self.start}, end={self.end})"

    def __str__(self):
        if not any([self.start, self.end]):
            return "Entire Observation Period"
        elif not self.start:
            return f"Before {self.end}"
        elif not self.end:
            return f"After {self.start}"
        else:
            return f"{self.start} to {self.end}"

    def __iter__(self):
        return iter([self.start, self.end])

    def __contains__(self, item):
        # Both ends included; a string range ends at the last instant of its
        # period, so TimeRange("2024") does not contain 2025-01-01 00:00
        if not any([self.start, self.end]):
            # Entire Period - True
            return True
        if not self.start:
            return item <= self.end
        if not self.end:
            return self.start <= item
        return self.start <= item <= self.end

    @property
    def start(self) -> dt.datetime | None:
        """
        Start of the range, or None when unbounded.

        Assigning a string parses it; a date-only string, or a ``date``, is
        taken as the beginning of that day. A time zone-aware ``datetime`` is
        converted to UTC and its time zone dropped.
        """
        return self._start

    @start.setter
    def start(self, start):
        if start is None:
            self._start = None
        elif isinstance(start, dt.datetime):
            self._start = _scalar_naive_utc(start)
        elif isinstance(start, dt.date):
            self._start = TimeRange.parse_iso(start.isoformat())
        elif isinstance(start, str):
            self._start = TimeRange.parse_iso(start)
        elif isinstance(start, np.datetime64):
            self._start = pd.to_datetime(start).to_pydatetime()
        else:
            raise ValueError(_invalid_time("start", start))

    @property
    def end(self) -> dt.datetime | None:
        """
        End of the range, included in it, or None when unbounded.

        Assigning a string parses it **inclusively**: a date-only string, or a
        ``date``, is taken as the last instant of that day, so ``"2024-01-01"`` ends at
        ``2024-01-01 23:59:59.999999999``. A ``datetime`` is that instant, so a
        sample at exactly ``2024-01-02 00:00`` is in a range that ends there.
        A time zone-aware ``datetime`` is converted to UTC and its time zone
        dropped.
        """
        return self._end

    @end.setter
    def end(self, end):
        if end is None:
            self._end = None
        elif isinstance(end, dt.datetime):
            self._end = _scalar_naive_utc(end)
        elif isinstance(end, dt.date):
            self._end = TimeRange.parse_iso(end.isoformat(), inclusive=True)
        elif isinstance(end, str):
            self._end = TimeRange.parse_iso(end, inclusive=True)
        elif isinstance(end, np.datetime64):
            self._end = pd.to_datetime(end).to_pydatetime()
        else:
            raise ValueError(_invalid_time("end", end))

    @property
    def total_seconds(self) -> float:
        """
        Length of the range in seconds.

        Raises
        ------
        ValueError
            If either end is unbounded.
        """
        if self.start is None or self.end is None:
            raise ValueError("Both start and end times must be specified")
        return (self.end - self.start).total_seconds()

    def mask(self, times: pd.Index | pd.Series) -> np.ndarray:
        """
        Return a boolean array that is True where a time is in the range.

        Parameters
        ----------
        times : pandas.Index | pandas.Series
            Naive UTC times.

        Returns
        -------
        numpy.ndarray
            ``start <= time <= end`` for each time, an unbounded end always met.

        Examples
        --------
        >>> times = pd.DatetimeIndex(["2024-06-30 12:00", "2024-07-01 00:00"])
        >>> TimeRange("2024-06").mask(times).tolist()
        [True, False]
        """
        times = pd.DatetimeIndex(times)
        keep = np.ones(len(times), dtype=bool)
        if self.start is not None:
            keep &= np.asarray(times >= pd.Timestamp(self.start))
        if self.end is not None:
            keep &= np.asarray(times <= pd.Timestamp(self.end))
        return keep

    def overlaps(self, start: dt.datetime, end: dt.datetime) -> bool:
        """
        Return whether the span ``[start, end)`` has a moment in the range.

        The span is half-open, as a day or a month of files is, while the range
        includes its end: a span beginning exactly at the end overlaps it, one
        ending exactly at the range's start does not.

        Examples
        --------
        >>> import datetime as dt
        >>> june = TimeRange("2024-06")
        >>> june.overlaps(dt.datetime(2024, 7, 1), dt.datetime(2024, 7, 2))
        False
        """
        return not (
            (self.start is not None and end <= self.start)
            or (self.end is not None and start > self.end)
        )

    @staticmethod
    def parse_iso(string: str, inclusive: bool = False) -> dt.datetime:
        """
        Parse an ISO 8601 time string into a datetime.

        Accepts ``YYYY``, ``YYYY-MM``, ``YYYY-MM-DD``, then a ``T`` or space
        and ``HH``, ``HH:MM``, ``HH:MM:SS`` or ``HH:MM:SS.ffffff``. Dashes and
        colons may be left out (``20240115``), and a trailing ``Z`` or
        ``+00:00`` is allowed; times are UTC.

        Parameters
        ----------
        string : str
            The ISO 8601 formatted time string.
        inclusive : bool
            If False (default), return the start of the period the string
            names. If True, return its last instant, one nanosecond before
            the next period: ``"2024-01"`` ends at ``2024-01-31
            23:59:59.999999999``, ``"2024-01-15T12:30"`` at
            ``12:30:59.999999999``, and ``"12:30:45.5"`` at
            ``12:30:45.599999999`` (the period is one unit of the last
            fractional digit).

        Returns
        -------
        dt.datetime
            The parsed datetime; with ``inclusive``, a ``pandas.Timestamp``
            (a ``datetime`` that holds nanoseconds).

        Raises
        ------
        ValueError
            If the string is not in one of the accepted forms, carries a
            non-UTC offset, or names an impossible date.
        """
        match = _ISO8601.match(string.strip())
        if not match:
            raise ValueError(
                f"Invalid time string '{string}'. Expected ISO 8601 in UTC, "
                "e.g. '2024', '2024-01', '2024-01-15', '2024-01-15T12:30:45'."
            )

        c = match.groupdict()
        second, _, fraction = (c["second"] or "0").partition(".")
        start = dt.datetime(
            int(c["year"]),
            int(c["month"] or 1),
            int(c["day"] or 1),
            int(c["hour"] or 0),
            int(c["minute"] or 0),
            int(second),
            int(fraction.ljust(6, "0")) if fraction else 0,
        )
        if not inclusive:
            return start

        # The last instant before the next period, which starts one unit of
        # the finest component given past the start
        if c["second"]:
            # e.g. 45 -> +1 s, 45.5 -> +0.1 s, 45.123456 -> +1 us
            after = start + dt.timedelta(microseconds=10 ** (6 - len(fraction)))
        elif c["minute"]:
            after = start + dt.timedelta(minutes=1)
        elif c["hour"]:
            after = start + dt.timedelta(hours=1)
        elif c["day"]:
            after = start + dt.timedelta(days=1)
        elif c["month"]:
            after = start.replace(
                year=start.year + start.month // 12, month=start.month % 12 + 1
            )
        else:
            after = start.replace(year=start.year + 1)
        return pd.Timestamp(after) - _NS
