"""
Tests for the TimeRange class.
"""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from uataq.timerange import TimeRange

#: One nanosecond: a string end is this much before the next period
NS = pd.Timedelta(1, "ns")


@pytest.fixture
def sample_datetime_range():
    """Return a sample datetime range tuple."""
    start = dt.datetime(2024, 1, 1, 0, 0, 0)
    end = dt.datetime(2024, 1, 31, 23, 59, 59)
    return start, end


class TestTimeRangeInitialization:
    """Test TimeRange initialization with various input formats."""

    def test_empty_initialization(self):
        """Test creating an empty TimeRange (entire observation period)."""
        tr = TimeRange()
        assert tr.start is None
        assert tr.end is None

    def test_initialization_with_datetime_objects(self, sample_datetime_range):
        """Test initialization with datetime objects."""
        start, end = sample_datetime_range
        tr = TimeRange(start=start, end=end)
        assert tr.start == start
        assert tr.end == end

    def test_initialization_with_iso_string(self):
        """Test initialization with ISO8601 date string."""
        tr = TimeRange("2024-01-15")
        # A single date brackets the day: its last instant is the end
        assert tr.start == pd.Timestamp("2024-01-15")
        assert tr.end == pd.Timestamp("2024-01-16") - NS

    def test_initialization_with_tuple(self):
        """Test initialization with tuple of (start, end)."""
        start = dt.datetime(2024, 1, 1)
        end = dt.datetime(2024, 1, 31)
        tr = TimeRange((start, end))
        assert tr.start == start
        assert tr.end == end

    def test_initialization_with_list(self):
        """Test initialization with list of [start, end]."""
        start = dt.datetime(2024, 1, 1)
        end = dt.datetime(2024, 1, 31)
        tr = TimeRange([start, end])
        assert tr.start == start
        assert tr.end == end

    def test_initialization_with_slice(self):
        """Test initialization with slice object."""
        start = dt.datetime(2024, 1, 1)
        end = dt.datetime(2024, 1, 31)
        tr = TimeRange(slice(start, end))
        assert tr.start == start
        assert tr.end == end

    def test_initialization_with_timerange_object(self):
        """Test initialization by copying another TimeRange."""
        original = TimeRange(
            start=dt.datetime(2024, 1, 1), end=dt.datetime(2024, 1, 31)
        )
        copy = TimeRange(original)
        assert copy.start == original.start
        assert copy.end == original.end

    def test_initialization_with_numpy_datetime64(self):
        """Test initialization with numpy datetime64 objects."""
        start = np.datetime64("2024-01-01")
        end = np.datetime64("2024-01-31")
        tr = TimeRange(start=start, end=end)
        assert isinstance(tr.start, dt.datetime)
        assert isinstance(tr.end, dt.datetime)

    def test_initialization_conflict_raises_error(self):
        """Test that specifying both time_range and start/end raises error."""
        with pytest.raises(ValueError, match="Cannot specify both"):
            TimeRange(
                time_range="2024-01-15",
                start=dt.datetime(2024, 1, 1),
            )

    def test_initialization_conflict_with_end_raises_error(self):
        with pytest.raises(ValueError, match="Cannot specify both"):
            TimeRange(time_range="2024", end="2025-06-01")

    def test_initialization_invalid_format_raises_error(self):
        """Test that invalid format raises ValueError."""
        with pytest.raises(ValueError):
            TimeRange(time_range=12345)  # Invalid type


class TestTimeRangeProperties:
    """Test TimeRange property setters and getters."""

    @pytest.mark.parametrize(
        "end, value, expected",
        [
            ("start", dt.datetime(2024, 1, 1, 12), dt.datetime(2024, 1, 1, 12)),
            ("start", "2024-01-01", dt.datetime(2024, 1, 1)),
            ("start", np.datetime64("2024-01-01"), dt.datetime(2024, 1, 1)),
            ("start", None, None),
            ("end", dt.datetime(2024, 1, 31, 23, 59, 59), dt.datetime(2024, 1, 31, 23, 59, 59)),
            # a string end is the last instant of its period
            ("end", "2024-01-31", pd.Timestamp("2024-02-01") - NS),
            ("end", np.datetime64("2024-01-31"), dt.datetime(2024, 1, 31)),
            ("end", None, None),
        ],
        ids=[f"{end}-{kind}" for end in ("start", "end") for kind in ("datetime", "iso-string", "datetime64", "none")],
    )  # fmt: skip
    def test_setter(self, end, value, expected):
        """Setting start or end parses the value to a datetime, or keeps None."""
        tr = TimeRange()
        setattr(tr, end, value)
        result = getattr(tr, end)
        assert result == expected
        if expected is not None:
            assert isinstance(result, dt.datetime)

    def test_date_is_read_as_the_string_of_its_day(self):
        """A date means what its ISO string means: midnight to start, day's end to end."""
        tr = TimeRange([dt.date(2024, 6, 1), dt.date(2024, 6, 2)])
        expected = TimeRange(["2024-06-01", "2024-06-02"])
        assert (tr.start, tr.end) == (expected.start, expected.end)
        assert tr.end == pd.Timestamp("2024-06-03") - NS

    def test_unknown_type_error_names_what_is_accepted(self):
        """The error says which types a time takes."""
        with pytest.raises(ValueError, match="a date, a numpy datetime64"):
            TimeRange(start=20240601)

    def test_total_seconds_property(self):
        """Test total_seconds property calculation."""
        start = dt.datetime(2024, 1, 1, 0, 0, 0)
        end = dt.datetime(2024, 1, 2, 0, 0, 0)  # 24 hours later
        tr = TimeRange(start=start, end=end)
        assert tr.total_seconds == 86400.0  # 24 * 60 * 60

    def test_total_seconds_raises_error_without_both_times(self):
        """Test that total_seconds raises error if start or end is missing."""
        tr = TimeRange(start=dt.datetime(2024, 1, 1))
        with pytest.raises(ValueError):
            _ = tr.total_seconds

        tr = TimeRange(end=dt.datetime(2024, 1, 31))
        with pytest.raises(ValueError):
            _ = tr.total_seconds


class TestTimeRangeStringRepresentation:
    """Test TimeRange string representations."""

    def test_repr(self):
        """Test __repr__ method."""
        tr = TimeRange(start=dt.datetime(2024, 1, 1), end=dt.datetime(2024, 1, 31))
        repr_str = repr(tr)
        assert "TimeRange" in repr_str
        assert "2024-01-01" in repr_str

    def test_str_empty_range(self):
        """Test __str__ for empty time range."""
        tr = TimeRange()
        assert str(tr) == "Entire Observation Period"

    def test_str_only_start(self):
        """Test __str__ for range with only start."""
        tr = TimeRange(start=dt.datetime(2024, 1, 1))
        assert "After 2024-01-01" in str(tr)

    def test_str_only_end(self):
        """Test __str__ for range with only end."""
        tr = TimeRange(end=dt.datetime(2024, 1, 31))
        assert "Before 2024-01-31" in str(tr)

    def test_str_full_range(self):
        """Test __str__ for full time range."""
        tr = TimeRange(start=dt.datetime(2024, 1, 1), end=dt.datetime(2024, 1, 31))
        str_repr = str(tr)
        assert "2024-01-01" in str_repr
        assert "2024-01-31" in str_repr


class TestTimeRangeIteration:
    """Test TimeRange iteration."""

    def test_iter_returns_start_and_end(self):
        """Test that iterating over TimeRange returns [start, end]."""
        start = dt.datetime(2024, 1, 1)
        end = dt.datetime(2024, 1, 31)
        tr = TimeRange(start=start, end=end)
        items = list(tr)
        assert items == [start, end]


class TestTimeRangeMembership:
    """Test TimeRange containment/membership checks."""

    @pytest.mark.parametrize(
        "start, end, inside, outside",
        [
            (None, None, ["2024-01-15", "1990-01-01"], []),
            # end is included (#241)
            (None, "2024-01-31", ["2024-01-15", "2024-01-30 23:59:59", "2024-01-31"], ["2024-01-31 00:00:01"]),
            ("2024-01-01", None, ["2024-01-15", "2024-01-01"], ["2023-12-31"]),
            ("2024-01-01", "2024-01-31", ["2024-01-15", "2024-01-01", "2024-01-31"], ["2024-02-01", "2023-12-31"]),
        ],
        ids=["entire-period", "end-only", "start-only", "full-range"],
    )  # fmt: skip
    def test_contains(self, start, end, inside, outside):
        """Both ends are in; an unbounded end holds everything on its side."""
        tr = TimeRange(
            start=start and dt.datetime.fromisoformat(start),
            end=end and dt.datetime.fromisoformat(end),
        )
        for t in inside:
            assert dt.datetime.fromisoformat(t) in tr
        for t in outside:
            assert dt.datetime.fromisoformat(t) not in tr

    def test_string_end_is_the_last_instant_of_its_period(self):
        """A string range holds its whole period and nothing after (#15, #241)."""
        assert TimeRange("2024").end == pd.Timestamp("2025-01-01") - NS
        assert pd.Timestamp("2024-12-31 23:59:59.999999999") in TimeRange("2024")
        assert dt.datetime(2025, 1, 1) not in TimeRange("2024")
        assert TimeRange("2024-06").end == pd.Timestamp("2024-06-30 23:59:59.999999999")
        assert dt.datetime(2024, 7, 1) not in TimeRange("2024-06")
        assert dt.datetime(2024, 1, 16) not in TimeRange("2024-01-15")
        assert dt.datetime(2024, 1, 1) not in TimeRange(end="2023")
        assert dt.datetime(2023, 12, 31, 23) in TimeRange(end="2023")


class TestTimeRangeMask:
    """mask agrees with membership: both ends are in, an unbounded end always is."""

    TIMES = pd.DatetimeIndex(
        [
            "2024-05-31 23:59:59",
            "2024-06-01",
            "2024-06-30 23:59:59.999999999",
            "2024-07-01",
        ]
    )

    @pytest.mark.parametrize(
        "time_range, expected",
        [
            ("2024-06", [False, True, True, False]),
            ((None, "2024-06-01"), [True, True, False, False]),
            (("2024-06-30", None), [False, False, True, True]),
            (None, [True, True, True, True]),
        ],
    )
    def test_mask(self, time_range, expected):
        time_range = TimeRange(time_range)
        assert time_range.mask(self.TIMES).tolist() == expected
        assert time_range.mask(pd.Series(self.TIMES)).tolist() == expected
        assert expected == [t in time_range for t in self.TIMES]


class TestTimeRangeParsing:
    """Test static parse_iso method."""

    def test_parse_iso_date_only(self):
        """Test parsing ISO date (YYYY-MM-DD)."""
        result = TimeRange.parse_iso("2024-01-15")
        assert result.date() == dt.date(2024, 1, 15)
        assert result.hour == 0
        assert result.minute == 0
        assert result.second == 0

    def test_parse_iso_datetime(self):
        """Test parsing ISO datetime."""
        result = TimeRange.parse_iso("2024-01-15T12:30:45")
        assert result.year == 2024
        assert result.month == 1
        assert result.day == 15
        assert (result.hour, result.minute, result.second) == (12, 30, 45)

    def test_parse_iso_with_timezone(self):
        """Test parsing ISO datetime with timezone."""
        result = TimeRange.parse_iso("2024-01-15T12:30:45Z")
        assert result == dt.datetime(2024, 1, 15, 12, 30, 45)

    def test_parse_iso_inclusive_flag(self):
        """Test parse_iso with inclusive flag adds time."""
        result_exclusive = TimeRange.parse_iso("2024-01-15", inclusive=False)
        result_inclusive = TimeRange.parse_iso("2024-01-15", inclusive=True)

        # Exclusive should be start of day
        assert result_exclusive.hour == 0
        # Inclusive should be the day's last instant
        assert result_inclusive == pd.Timestamp("2024-01-15 23:59:59.999999999")

    @pytest.mark.parametrize(
        "string, start, end",
        [
            ("2024", dt.datetime(2024, 1, 1), dt.datetime(2025, 1, 1)),
            ("2024-12", dt.datetime(2024, 12, 1), dt.datetime(2025, 1, 1)),
            ("20240115", dt.datetime(2024, 1, 15), dt.datetime(2024, 1, 16)),
            (
                "2024-01-15T12",
                dt.datetime(2024, 1, 15, 12),
                dt.datetime(2024, 1, 15, 13),
            ),
            (
                "2024-01-15 12:30",
                dt.datetime(2024, 1, 15, 12, 30),
                dt.datetime(2024, 1, 15, 12, 31),
            ),
            (
                "2024-01-15T23:59:59+00:00",
                dt.datetime(2024, 1, 15, 23, 59, 59),
                dt.datetime(2024, 1, 16),
            ),
            (
                "2024-01-15T12:30:45.5",
                dt.datetime(2024, 1, 15, 12, 30, 45, 500000),
                dt.datetime(2024, 1, 15, 12, 30, 45, 600000),
            ),
            (
                "2024-01-15T12:30:45.25Z",
                dt.datetime(2024, 1, 15, 12, 30, 45, 250000),
                dt.datetime(2024, 1, 15, 12, 30, 45, 260000),
            ),
            (
                "2024-01-15T12:30:45.123456",
                dt.datetime(2024, 1, 15, 12, 30, 45, 123456),
                dt.datetime(2024, 1, 15, 12, 30, 45, 123457),
            ),
        ],
    )
    def test_parse_iso_resolution(self, string, start, end):
        """The inclusive end is the instant before the next period (#15, #241)."""
        assert TimeRange.parse_iso(string) == start
        assert TimeRange.parse_iso(string, inclusive=True) == pd.Timestamp(end) - NS

    def test_minutes_are_kept_in_a_range(self):
        """Minutes used to be dropped, widening this to 12:00-13:00 (#15)."""
        tr = TimeRange(("2024-01-01 12:30", "2024-01-01 12:45"))
        assert tr.start == dt.datetime(2024, 1, 1, 12, 30)
        assert tr.end == pd.Timestamp("2024-01-01 12:46") - NS

    @pytest.mark.parametrize(
        "string",
        [
            "2024-1-5",
            "2024-1",
            "20241",
            "2024-01-15junk",
            "garbage",
            "2024-01-15T12:30-07:00",
            "2024-13",
            "2024-02-30",
        ],
    )
    def test_parse_iso_rejects_malformed(self, string):
        """Malformed strings raise; "2024-1-5" used to parse as 01:00 (#15)."""
        with pytest.raises(ValueError):
            TimeRange.parse_iso(string)


class TestTimeRangeEdgeCases:
    """Test edge cases and special scenarios."""

    def test_zero_duration_range(self):
        """Test time range with same start and end."""
        dt_obj = dt.datetime(2024, 1, 15, 12, 0, 0)
        tr = TimeRange(start=dt_obj, end=dt_obj)
        assert tr.total_seconds == 0.0

    def test_microsecond_precision(self):
        """Test that microsecond precision is preserved."""
        start = dt.datetime(2024, 1, 1, 0, 0, 0, 123456)
        end = dt.datetime(2024, 1, 1, 0, 0, 1, 654321)
        tr = TimeRange(start=start, end=end)
        assert tr.start.microsecond == 123456
        assert tr.end.microsecond == 654321

    def test_reverse_order_range(self):
        """A start after the end raises instead of reading nothing (#199)."""
        start = dt.datetime(2024, 1, 31)
        end = dt.datetime(2024, 1, 1)
        with pytest.raises(ValueError, match="is after the end"):
            TimeRange(start=start, end=end)


class TestTimeRangeAware:
    """A time zone-aware time is converted to naive UTC (#223)."""

    @pytest.mark.parametrize(
        "make",
        [
            lambda s, tz: pd.Timestamp(s, tz=tz),
            lambda s, tz: pd.Timestamp(s, tz=tz).to_pydatetime(),
        ],
        ids=["Timestamp", "datetime"],
    )
    def test_mountain_range_equals_utc_range(self, make):
        """An aware America/Denver range is the equivalent naive UTC range."""
        tr = TimeRange(
            [make("2024-06-01", "America/Denver"), make("2024-07-01", "America/Denver")]
        )
        assert tr.start == pd.Timestamp("2024-06-01 06:00")
        assert tr.end == pd.Timestamp("2024-07-01 06:00")
        assert tr.start.tzinfo is None and tr.end.tzinfo is None
        assert tr.start < pd.Timestamp("2024-06-15")  # compares with naive data

    def test_utc_aware(self):
        tr = TimeRange(
            start=pd.Timestamp("2024-06-01", tz="UTC"),
            end=dt.datetime(2024, 6, 2, tzinfo=dt.UTC),
        )
        assert (tr.start, tr.end) == (
            pd.Timestamp("2024-06-01"),
            pd.Timestamp("2024-06-02"),
        )
        assert tr.start.tzinfo is None and tr.end.tzinfo is None

    def test_fixed_offset_tzinfo(self):
        mst = dt.timezone(dt.timedelta(hours=-7))
        tr = TimeRange(start=dt.datetime(2024, 6, 1, tzinfo=mst))
        assert tr.start == pd.Timestamp("2024-06-01 07:00")

    def test_across_dst_change(self):
        """Mountain time is UTC-7 before 2024-03-10 02:00 and UTC-6 after."""
        tz = "America/Denver"
        tr = TimeRange(
            [
                pd.Timestamp("2024-03-09 12:00", tz=tz),
                pd.Timestamp("2024-03-10 12:00", tz=tz),
            ]
        )
        assert tr.start == pd.Timestamp("2024-03-09 19:00")
        assert tr.end == pd.Timestamp("2024-03-10 18:00")
        assert tr.total_seconds == 23 * 3600

    def test_naive_and_strings_unchanged(self):
        naive = dt.datetime(2024, 6, 1, 6)
        assert TimeRange(start=naive).start == naive
        assert TimeRange("2024-06").start == dt.datetime(2024, 6, 1)
        assert TimeRange(end="2024-06-01Z").end == pd.Timestamp("2024-06-02") - NS
