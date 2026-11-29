"""
Tests for filesystem utilities.
"""

import gzip
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from uataq import errors, filesystem
from uataq.timerange import TimeRange


class TestLvlsConstant:
    """Test the lvls constant dictionary."""

    def test_lvls_contains_expected_keys(self):
        """Test that lvls dict has all expected processing levels."""
        expected_keys = {"raw", "qaqc", "calibrated", "final"}
        assert set(filesystem.lvls.keys()) == expected_keys

    def test_lvls_values_are_ordered(self):
        """Test that lvls values are in ascending order."""
        assert filesystem.lvls["raw"] < filesystem.lvls["qaqc"]
        assert filesystem.lvls["qaqc"] < filesystem.lvls["calibrated"]
        assert filesystem.lvls["calibrated"] < filesystem.lvls["final"]

    def test_lvls_raw_is_first(self):
        """Test that raw level has value 1."""
        assert filesystem.lvls["raw"] == 1

    def test_lvls_final_is_last(self):
        """Test that final level has value 4."""
        assert filesystem.lvls["final"] == 4


class TestListFiles:
    """Test the list_files function."""

    def test_list_files_basic(self, temp_test_dir):
        """Test listing files in a directory."""
        raw_dir = temp_test_dir / "raw" / "2024" / "01"
        files = filesystem.list_files(path=raw_dir)

        assert len(files) > 0
        # Check that all results are strings or Paths
        for f in files:
            assert isinstance(f, (str, Path))

    def test_list_files_with_pattern(self, temp_test_dir):
        """Test listing files with a glob pattern."""
        raw_dir = temp_test_dir / "raw" / "2024" / "01"
        files = filesystem.list_files(path=raw_dir, pattern="*.dat")

        assert len(files) > 0
        for f in files:
            assert str(f).endswith(".dat")

    def test_list_files_full_names(self, temp_test_dir):
        """Test listing files with full_names=True."""
        raw_dir = temp_test_dir / "raw" / "2024" / "01"
        files = filesystem.list_files(path=raw_dir, full_names=True)

        if files:
            # With full_names=True, paths should be absolute or contain directory
            for f in files:
                assert "/" in str(f) or "\\" in str(f)

    def test_list_files_recursive(self, temp_test_dir):
        """Test recursive file listing."""
        base_dir = temp_test_dir / "raw"
        files_non_recursive = filesystem.list_files(path=base_dir, recursive=False)
        files_recursive = filesystem.list_files(path=base_dir, recursive=True)

        # Recursive should find more or equal files
        assert len(files_recursive) >= len(files_non_recursive)

    def test_list_files_default_path(self):
        """Test list_files with default path (current directory)."""
        # Should not raise an error
        files = filesystem.list_files()
        assert isinstance(files, list)

    def test_list_files_empty_directory(self, tmp_path):
        """Test listing files in an empty directory."""
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()
        files = filesystem.list_files(path=empty_dir)
        assert files == []

    def test_list_files_case_insensitive(self, temp_test_dir):
        """Test case-insensitive pattern matching."""
        raw_dir = temp_test_dir / "raw" / "2024" / "01"
        files_lower = filesystem.list_files(
            path=raw_dir, pattern="*.dat", ignore_case=False
        )
        files_upper = filesystem.list_files(
            path=raw_dir, pattern="*.DAT", ignore_case=True
        )

        # At least one should find results (assuming lowercase files exist)
        assert len(files_lower) + len(files_upper) > 0

    def test_a_folder_is_not_listed(self, tmp_path):
        """A folder named like a data file is not one (#206)."""
        (tmp_path / "2024_01_final.dat").write_text("x")
        (tmp_path / "2024_02_final.dat").mkdir()
        assert filesystem.list_files(tmp_path) == ["2024_01_final.dat"]

    def test_a_missing_folder_raises(self, tmp_path):
        """Callers tell a missing folder by FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            filesystem.list_files(tmp_path / "missing")


class TestHomeConstant:
    """Test the HOME constant."""

    def test_home_is_string(self):
        """Test that HOME is defined as a string."""
        from uataq.filesystem.core import HOME

        assert isinstance(HOME, str)

    def test_home_points_to_common_home(self):
        """Test that HOME points to the expected directory."""
        from uataq.filesystem.core import HOME

        assert "common" in HOME
        assert "home" in HOME


class TestFileSystemIntegration:
    """Integration tests for filesystem functions."""

    def test_list_files_with_multiple_patterns(self, temp_test_dir):
        """Test listing files matching multiple patterns."""
        raw_dir = temp_test_dir / "raw" / "2024" / "01"

        # List dat files
        dat_files = filesystem.list_files(path=raw_dir, pattern="*.dat")
        assert len(dat_files) > 0

    def test_list_files_handles_nonexistent_path(self):
        """Test behavior when path doesn't exist."""
        # Should handle gracefully - may raise or return empty list
        # depending on implementation
        try:
            files = filesystem.list_files(path="/nonexistent/path/xyz")
            # If it doesn't raise, it should return a list
            assert isinstance(files, list)
        except (FileNotFoundError, OSError):
            # Or it might raise an error, which is also acceptable
            pass


class TestParseDatafiles:
    """Test parse_datafiles."""

    class BadFile(filesystem.DataFile):
        """A data file whose contents never parse."""

        date_slicer = slice(7)
        file_freq = "M"
        ext = "dat"

        def parse(self):
            raise errors.ParserError("unparseable")

    def test_no_parseable_files_raises_reader_error(self):
        """Used to escape as pd.concat's ValueError (#16)."""
        files = [self.BadFile("2024_01.dat"), self.BadFile("2024_02.dat")]
        with pytest.raises(errors.ReaderError, match="None of the 2"):
            filesystem.parse_datafiles(files, TimeRange("2024"))

    def test_a_file_cut_off_mid_write_is_skipped(self, tmp_path):
        """A .csv.gz cut off while it is rewritten does not stop the read (#206)."""
        text = gzip.compress(b"Time_UTC,x\n" + b"2024-02-01 00:00:00,1\n" * 5000)
        cut = tmp_path / "2024_02.csv.gz"
        cut.write_bytes(text[: len(text) // 2])

        class GzFile(filesystem.DataFile):
            date_slicer = slice(7)
            file_freq = "M"
            ext = "csv.gz"

            def parse(self):
                return pd.read_csv(self.path, parse_dates=["Time_UTC"])

        files = [MonthFile("2024_01.dat"), GzFile(str(cut))]
        with pytest.warns(errors.DataFileWarning, match="Skipped .*2024_02.csv.gz"):
            data = filesystem.parse_datafiles(files, TimeRange("2024"))
        assert data["x"].tolist() == [1.0, 2.0]  # January's rows

    def test_a_file_with_a_non_utf8_byte_is_skipped(self, tmp_path):
        """A stray byte in one file does not lose the others (#221)."""
        bad = tmp_path / "2024_02.dat"
        bad.write_bytes(b"Time_UTC,x\n2024-02-01 00:00:00,1\n\xff\xfe,1\n")

        class ByteFile(filesystem.DataFile):
            date_slicer = slice(7)
            file_freq = "M"
            ext = "dat"

            def parse(self):
                return pd.read_csv(self.path)

        files = [MonthFile("2024_01.dat"), ByteFile(str(bad))]
        with pytest.warns(errors.DataFileWarning, match="Skipped .*2024_02.dat"):
            data = filesystem.parse_datafiles(files, TimeRange("2024"))
        assert data["x"].tolist() == [1.0, 2.0]  # January's rows

    def test_a_folder_given_as_a_file_is_skipped(self, tmp_path):
        """IsADirectoryError is an OSError: skipped, not raised (#206)."""
        folder = tmp_path / "2024_02.dat"
        folder.mkdir()

        class OpenFile(filesystem.DataFile):
            date_slicer = slice(7)
            file_freq = "M"
            ext = "dat"

            def parse(self):
                return pd.read_csv(self.path)

        files = [MonthFile("2024_01.dat"), OpenFile(str(folder))]
        with pytest.warns(errors.DataFileWarning, match="Skipped"):
            data = filesystem.parse_datafiles(files, TimeRange("2024"))
        assert len(data) == 2

    def test_a_string_range_leaves_out_the_next_period(self):
        """A string range, "2024-01", stops at the last instant of January (#9)."""

        class GoodFile(filesystem.DataFile):
            date_slicer = slice(7)
            file_freq = "M"
            ext = "dat"

            def parse(self):
                times = ["2024-01-01", "2024-01-15", "2024-02-01"]
                return pd.DataFrame({"Time_UTC": pd.to_datetime(times), "x": 1})

        files = [GoodFile("2024_01.dat")]
        data = filesystem.parse_datafiles(files, TimeRange("2024-01"))
        assert data.index.tolist() == [
            pd.Timestamp("2024-01-01"),
            pd.Timestamp("2024-01-15"),
        ]


class TestTheStopIsIncluded:
    """A time range includes its stop: ``[start, stop]`` (#241)."""

    B = pd.Timestamp("2024-02-01")

    def read(self, time_range):
        """Rows of a January and a February file, rows on the 1st and 2nd."""
        files = [MonthFile(f"/a/2024_{m:02d}.dat") for m in (1, 2)]
        picked = filesystem.filter_datafiles(files, time_range)
        return filesystem.parse_datafiles(picked, time_range).index.tolist()

    def test_a_row_at_the_stop_is_returned(self):
        """The row at the stop is in the next month's file, which is read too."""
        rows = self.read(TimeRange(start="2024-01-01", stop=self.B))
        assert rows == [pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-02"), self.B]

    def test_adjacent_ranges_share_exactly_the_row_at_their_meeting_point(self):
        first = self.read(TimeRange(start="2024-01-01", stop=self.B))
        second = self.read(TimeRange(start=self.B, stop="2024-02"))
        assert set(first) & set(second) == {self.B}

    def test_no_row_comes_back_twice(self):
        rows = self.read(TimeRange(start="2024-01-01", stop=self.B))
        assert len(rows) == len(set(rows))

    def test_a_month_string_is_the_whole_month(self):
        rows = self.read(TimeRange("2024-01"))
        assert rows == [pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-02")]


class MonthFile(filesystem.DataFile):
    """A monthly data file that parses to two rows."""

    date_slicer = slice(7)
    file_freq = "M"
    ext = "dat"

    def parse(self):
        times = pd.to_datetime([f"{self.period}-01", f"{self.period}-02"])
        return pd.DataFrame({"Time_UTC": times, "x": [1.0, 2.0]})


class TestFilterDatafiles:
    """Choosing data files by period and pattern."""

    files = [
        MonthFile("/a/2024_01_qaqc.dat"),
        MonthFile("/a/2024_02_final.dat"),
        MonthFile("/a/2024_03_final.dat"),
    ]

    def test_by_period(self):
        out = filesystem.filter_datafiles(self.files, TimeRange("2024-02"))
        assert [str(f) for f in out] == ["/a/2024_02_final.dat"]

    def test_by_pattern(self):
        out = filesystem.filter_datafiles(self.files, TimeRange(), pattern="final")
        assert [f.path for f in out] == ["/a/2024_02_final.dat", "/a/2024_03_final.dat"]

    def test_nothing_in_range(self):
        with pytest.raises(errors.ReaderError, match="No files found"):
            filesystem.filter_datafiles(self.files, TimeRange("2023"))

    @pytest.mark.parametrize(
        ("names", "time_range", "periods"),
        [
            # the periods the files cover, first to last
            (["2024_01", "2024_02", "2024_03"], "2023", "files run from 2024-01 to 2024-03"),
            # a month in the middle has no file
            (["2024_01", "2024_03"], "2024-02", "files run from 2024-01 to 2024-03, with gaps"),
            (["2024_01"], "2023", "the only file is from 2024-01"),
            ([], "2023", "there are no files"),
        ],
    )  # fmt: skip
    def test_nothing_in_range_says_which_periods_exist(
        self, names, time_range, periods
    ):
        files = [MonthFile(f"/a/{name}_final.dat") for name in names]
        with pytest.raises(errors.ReaderError) as excinfo:
            filesystem.filter_datafiles(files, TimeRange(time_range))
        assert str(excinfo.value) == (
            f"No files found within the specified time range ({periods})."
        )

    def test_periods_in_the_message_are_those_that_match_the_pattern(self):
        with pytest.raises(errors.ReaderError) as excinfo:
            filesystem.filter_datafiles(self.files, TimeRange("2023"), pattern="final")
        assert "files run from 2024-02 to 2024-03" in str(excinfo.value)

    def test_two_files_in_one_period_are_not_a_gap(self):
        """Horel's prior405upgrade files repeat a month."""
        files = [*self.files, MonthFile("/a/2024_03_prior.dat")]
        with pytest.raises(errors.ReaderError, match=r"2024-01 to 2024-03\)"):
            filesystem.filter_datafiles(files, TimeRange("2023"))

    def test_every_file_starting_at_the_stop_is_kept(self):
        """The stop is in the range, so each file holding it is read (#241)."""
        files = [*self.files, MonthFile("/a/2024_03_prior.dat")]
        stop = pd.Timestamp("2024-03-01")
        out = filesystem.filter_datafiles(files, TimeRange(start=None, stop=stop))
        assert [f.path for f in out] == [
            "/a/2024_01_qaqc.dat",
            "/a/2024_02_final.dat",
            "/a/2024_03_final.dat",
            "/a/2024_03_prior.dat",
        ]

    def test_a_string_stop_leaves_out_the_next_months_files(self):
        files = [*self.files, MonthFile("/a/2024_03_prior.dat")]
        out = filesystem.filter_datafiles(files, TimeRange(start=None, stop="2024-02"))
        assert [f.path for f in out] == ["/a/2024_01_qaqc.dat", "/a/2024_02_final.dat"]


class TestParseDatafilesOptions:
    """Process counts and drivers."""

    files = [MonthFile("2024_01.dat"), MonthFile("2024_02.dat")]

    @pytest.mark.parametrize("num_processes", ["max", 8])
    def test_one_cpu_parses_sequentially(self, num_processes):
        """More processes than CPUs is capped, not an error."""
        with (
            patch("uataq.filesystem.core.cpu_count", return_value=1),
            patch("uataq.filesystem.core.multiprocessing.Pool") as pool,
        ):
            data = filesystem.parse_datafiles(
                self.files, TimeRange("2024"), num_processes
            )
        pool.assert_not_called()
        assert len(data) == 4


def test_cpu_count_without_affinity(monkeypatch):
    """Where the OS has no CPU affinity (macOS), count every core."""
    monkeypatch.delattr("os.sched_getaffinity", raising=False)
    with patch("uataq.filesystem.core.multiprocessing.cpu_count", return_value=3):
        assert filesystem.cpu_count() == 3


def test_worker_count():
    """Capped by CPUs and tasks, never below 1; a bad request is an error."""
    with patch("uataq.filesystem.core.cpu_count", return_value=4):
        assert filesystem.worker_count(64, 100) == 4
        assert filesystem.worker_count("max", 100) == 4
        assert filesystem.worker_count(8, 2) == 2
        assert filesystem.worker_count(3, 100) == 3
        assert filesystem.worker_count(4, 0) == 1  # nothing to do: never Pool(0)
        for bad in (0, -1):
            with pytest.raises(ValueError, match="num_processes"):
                filesystem.worker_count(bad, 3)


def test_groupspace_str():
    assert str(filesystem.groups["horel"]) == "Horel GroupSpace"
    assert repr(filesystem.groups["lin"]) == "LinGroup()"


class TestParseLogPathAcrossDrives:
    """
    A debug message must not stop a parse across drives.

    On Windows os.path.relpath raises across drives (pytest's tmp_path is on
    C:, a CI checkout on D:).
    """

    @staticmethod
    def cross_drive(path, start=None):
        raise ValueError("path is on mount 'C:', start on mount 'D:'")

    def test_relpath_falls_back_to_the_path(self):
        with patch("os.path.relpath", self.cross_drive):
            assert filesystem.core._relpath("C:/x/y.dat", "D:/x") == "C:/x/y.dat"

    def test_lin_parse_on_another_drive(self, tmp_path):
        from uataq.filesystem.groupspaces import lin

        path = tmp_path / "wbb" / "teom_1400ab" / "final" / "2024_06_final.dat"
        path.parent.mkdir(parents=True)
        path.write_text("TIMESTAMP,pm25_ugm3\n2024-06-01 00:00:00,5.0\n")
        with patch("os.path.relpath", self.cross_drive):
            data = lin.LinDatFile(str(path)).parse()
        assert data["pm25_ugm3"].tolist() == [5.0]


class TestRowOrder:
    """Rows on one timestamp keep their file order in every session, as Site.get_obs does (#74)."""

    def test_rows_on_one_timestamp_keep_the_file_order(self):
        """The default sort (quicksort) swaps tied rows; a stable one cannot."""

        class TaggedFile(filesystem.DataFile):
            date_slicer = slice(7)
            file_freq = "M"
            ext = "dat"

            def parse(self):
                times = pd.date_range("2024-01-01", periods=1000, freq="min")
                tag = "a" if "_a." in self.path else "b"
                return pd.DataFrame({"Time_UTC": times, "src": tag})

        # two files of one month, both with the same 1000 timestamps
        files = [TaggedFile("/a/2024_01_a.dat"), TaggedFile("/a/2024_01_b.dat")]
        with pytest.warns(errors.DataFileWarning, match="1000 rows repeat"):
            data = filesystem.parse_datafiles(
                files, TimeRange("2024-01"), num_processes=1
            )
        assert data.index.is_monotonic_increasing
        assert data["src"].tolist() == ["a", "b"] * 1000


class TestFileOrder:
    """Files of one period keep the order they were listed in, every session."""

    def test_files_in_one_period_keep_the_listed_order(self):
        """
        Keep the listed order of files that share a period.

        The default sort (quicksort) swaps them when they are listed out of
        period order, as horel's prior and final files are.
        """
        months = pd.period_range("2020-01", periods=60, freq="M")
        # all the prior files, then all the final ones: each month has two
        names = [f"/a/{m.year}_{m.month:02d}_prior.dat" for m in months]
        names += [f"/a/{m.year}_{m.month:02d}_final.dat" for m in months]
        files = [MonthFile(name) for name in names]
        out = filesystem.filter_datafiles(files, TimeRange())
        # Python's sorted is stable, so this is the listed order within a month
        expected = [f.path for f in sorted(files, key=lambda f: f.period)]
        assert [f.path for f in out] == expected
