"""
Tests for Network data availability (get_availability / plot_availability).
"""

import sys
import warnings
from unittest.mock import patch

import pandas as pd
import pytest

from uataq import Network, errors, instruments
from uataq.network import _coverage_to_segments, concentration_columns


class TestConcentrationColumns:
    """Pick the measured concentration, not diagnostics sharing the prefix."""

    def test_skips_diagnostics_and_spreads(self):
        cols = ["Time_UTC", "O3_ppb", "O3_Meas_mV", "O3_std_ppb", "O3_ppb_std"]
        assert concentration_columns("O3", cols) == ["O3_ppb"]

    def test_dry_and_calibrated(self):
        cols = ["CO2d_ppm_cal", "CO2d_ppm_raw", "CO2d_ppm", "CO2d_m", "CO_ppb"]
        assert concentration_columns("CO2", cols) == ["CO2d_ppm_cal", "CO2d_ppm"]

    def test_prefix_does_not_leak(self):
        """CO must not match CO2, NO must not match NO2, PM1 must not match PM10."""
        assert concentration_columns("CO", ["CO2_ppm", "CO_ppb"]) == ["CO_ppb"]
        assert concentration_columns("NO", ["NO2_ppb", "NOx_ppb", "NO_ppb"]) == [
            "NO_ppb"
        ]
        assert concentration_columns("PM1", ["PM10_ugm3", "PM1_ugm3"]) == ["PM1_ugm3"]

    def test_case_and_special_characters(self):
        assert concentration_columns("NOX", ["NOx_ppb"]) == ["NOx_ppb"]
        assert concentration_columns("PM2.5", ["PM2.5_ugm3", "PM205_ugm3"]) == [
            "PM2.5_ugm3"
        ]

    def test_raw_is_opt_in(self):
        cols = ["CO2d_ppm_cal", "CO2d_ppm_raw", "CO2d_ppm_raw_sd"]
        assert concentration_columns("CO2", cols, raw=True) == [
            "CO2d_ppm_cal",
            "CO2d_ppm_raw",
        ]

    def test_black_carbon_channels(self):
        cols = ["BC1_ngm3", "BC6_ngm3", "BC_Flag"]
        assert concentration_columns("BC", cols) == ["BC1_ngm3", "BC6_ngm3"]


def day(s: str) -> pd.Period:
    return pd.Period(s, freq="D")


def before(date: str) -> pd.Timestamp:
    """The last instant before ``date``: a segment's ``end``."""
    return pd.Timestamp(date) - pd.Timedelta(1, "ns")


class TestCoverageToSegments:
    """Bins take their best level, then consecutive bins merge."""

    def test_highest_level_wins_and_runs_merge(self):
        coverage = {
            "raw": {day("2024-01-01"), day("2024-01-02"), day("2024-01-03")},
            "final": {day("2024-01-02"), day("2024-01-03")},
        }
        segments = _coverage_to_segments("WBB", coverage)
        assert [(s["level"], s["start"], s["end"]) for s in segments] == [
            ("raw", pd.Timestamp("2024-01-01"), before("2024-01-02")),
            ("final", pd.Timestamp("2024-01-02"), before("2024-01-04")),
        ]
        assert all(s["SID"] == "WBB" for s in segments)

    def test_gap_splits_a_run(self):
        coverage = {"qaqc": {day("2024-01-01"), day("2024-01-03")}}
        segments = _coverage_to_segments("WBB", coverage)
        assert [(s["start"], s["end"]) for s in segments] == [
            (pd.Timestamp("2024-01-01"), before("2024-01-02")),
            (pd.Timestamp("2024-01-03"), before("2024-01-04")),
        ]

    def test_monthly_bins(self):
        coverage = {"final": {pd.Period("2024-01", "M"), pd.Period("2024-02", "M")}}
        (segment,) = _coverage_to_segments("WBB", coverage)
        assert segment["start"] == pd.Timestamp("2024-01-01")
        assert segment["end"] == before("2024-03-01")

    def test_empty(self):
        assert _coverage_to_segments("WBB", {}) == []


class FakeDataFile:
    """Stands in for a DataFile: parses to a fixed frame."""

    def __init__(self, data: pd.DataFrame):
        self.data = data

    def parse(self) -> pd.DataFrame:
        return self.data.copy()


class WarningDataFile(FakeDataFile):
    """A DataFile whose parse warns (module-level so a pool can pickle it)."""

    def parse(self) -> pd.DataFrame:
        warnings.warn("repeated header", errors.DataFileWarning, stacklevel=2)
        return super().parse()


class BrokenDataFile:
    """A DataFile whose parse fails."""

    def parse(self) -> pd.DataFrame:
        raise OSError("corrupt")


@pytest.fixture
def fake_archive(monkeypatch):
    """Serve WBB ozone from memory: raw for two days, final for the second."""
    times = pd.to_datetime(["2024-01-01 12:00", "2024-01-02 12:00"])
    files = {
        "raw": [
            FakeDataFile(pd.DataFrame({"Time_UTC": times, "O3_ppb": [30.0, 31.0]})),
            BrokenDataFile(),
        ],
        # A stray header row (NaT time, text values) must not break anything,
        # and an all-NaN concentration must not count as data.
        "final": [
            FakeDataFile(
                pd.DataFrame(
                    {
                        "Time_UTC": [pd.NaT, times[0], times[1]],
                        "O3_ppb": ["O3_ppb", None, "31.0"],
                    }
                )
            )
        ],
    }

    def get_datafiles(self, group, level, time_range, file_pattern=None):
        if level not in files:
            raise errors.ReaderError(level)
        return files[level]

    monkeypatch.setattr(instruments.Instrument, "_get_datafiles", get_datafiles)
    monkeypatch.setattr(
        instruments.Instrument, "standardize_data", lambda self, group, data: data
    )


@pytest.mark.filterwarnings("ignore::uataq.errors.DataFileWarning")
class TestGetAvailability:
    """End-to-end over an in-memory archive."""

    def test_processes_capped_by_cpus(self, fake_archive):
        """More processes than CPUs is capped at the CPUs, not at the file count."""
        started = []

        class RecordingPool:
            def __init__(self, processes):
                started.append(processes)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def map(self, func, iterable, chunksize=None):
                return [func(item) for item in iterable]

        net = Network(["WBB"], "O3")
        with (
            patch("uataq.filesystem.core.cpu_count", return_value=2),
            patch("uataq.network.multiprocessing.Pool", RecordingPool),
        ):
            net.get_availability(["2024-01-01", "2024-01-05"], workers=64)
        assert started == [2]

    def test_segments(self, fake_archive):
        net = Network(["WBB"], "O3")
        availability = net.get_availability(["2024-01-01", "2024-01-05"])
        assert list(availability.columns) == ["SID", "level", "start", "end"]
        assert [(r.level, r.start, r.end) for r in availability.itertuples()] == [
            ("raw", pd.Timestamp("2024-01-01"), before("2024-01-02")),
            ("final", pd.Timestamp("2024-01-02"), before("2024-01-03")),
        ]

    def test_time_range_clips_rows(self, fake_archive):
        net = Network(["WBB"], "O3")
        availability = net.get_availability(["2024-01-02", "2024-01-05"])
        assert list(availability["level"]) == ["final"]

    def test_level_subset(self, fake_archive):
        net = Network(["WBB"], "O3")
        availability = net.get_availability(levels=["raw"])
        assert set(availability["level"]) == {"raw"}

    def test_a_skipped_file_warns_as_a_read_does(self, fake_archive):
        """The corrupt raw file is skipped with a DataFileWarning (#297)."""
        with pytest.warns(errors.DataFileWarning, match="Skipped .*corrupt"):
            Network(["WBB"], "O3").get_availability(levels=["raw"])

    def test_a_parse_warning_reaches_the_caller(self, fake_archive, monkeypatch):
        """A warning raised in a pool worker is issued again here (#297)."""

        class WorkerPool:
            """Runs the tasks with the warnings off, as a worker process's are."""

            def __init__(self, processes):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def map(self, func, iterable, chunksize=None):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    return [func(item) for item in iterable]

        times = pd.to_datetime(["2024-01-01 12:00"])
        datafiles = [
            WarningDataFile(pd.DataFrame({"Time_UTC": times, "O3_ppb": [30.0]}))
            for _ in range(2)
        ]
        monkeypatch.setattr(
            instruments.Instrument, "_get_datafiles", lambda self, *a, **k: datafiles
        )
        with (
            patch("uataq.filesystem.core.cpu_count", return_value=2),
            patch("uataq.network.multiprocessing.Pool", WorkerPool),
            pytest.warns(errors.DataFileWarning, match="repeated header"),
        ):
            Network(["WBB"], "O3").get_availability(levels=["raw"], workers=2)

    def test_a_standardize_bug_raises(self, fake_archive, monkeypatch):
        """A bug is not a missing month: only a bad file is skipped (#297)."""

        def broken(self, group, data):
            raise KeyError("renamed column")

        monkeypatch.setattr(instruments.Instrument, "standardize_data", broken)
        with pytest.raises(KeyError):
            Network(["WBB"], "O3").get_availability(levels=["final"])

    def test_invalid_level(self):
        with pytest.raises(ValueError, match="Invalid level"):
            Network(["WBB"], "O3").get_availability(levels=["gold"])

    def test_plot(self, fake_archive):
        pytest.importorskip("matplotlib")
        import matplotlib

        matplotlib.use("Agg")
        net = Network(["WBB"], "O3")
        ax = net.plot_availability(net.get_availability())
        assert [t.get_text() for t in ax.get_yticklabels()] == ["WBB"]
        assert {t.get_text() for t in ax.get_legend().get_texts()} == {"raw", "final"}

    def test_plot_without_matplotlib(self, fake_archive, monkeypatch):
        monkeypatch.setitem(sys.modules, "matplotlib.pyplot", None)
        net = Network(["WBB"], "O3")
        with pytest.raises(ImportError, match=r"uataq\[viz\]"):
            net.plot_availability(net.get_availability())


class TestRawOnlyConcentration:
    """A level whose only filled column is ``_raw`` still has data (#89)."""

    @pytest.fixture
    def manual_cal_archive(self, monkeypatch):
        """TRX01's lgr_ugga_manual_cal: ``_cal`` empty at final, the value in ``_raw``."""
        times = pd.to_datetime(["2024-01-01 12:00", "2024-01-02 12:00"])
        files = {
            "qaqc": [
                FakeDataFile(
                    pd.DataFrame({"Time_UTC": times, "CO2d_ppm_cal": [420.0, 421.0]})
                )
            ],
            "final": [
                FakeDataFile(
                    pd.DataFrame(
                        {
                            "Time_UTC": times,
                            "CO2d_ppm_cal": [float("nan")] * 2,
                            "CO2d_ppm_raw": [420.0, 421.0],
                            "CO2d_ppm_raw_sd": [1.0, 1.0],
                        }
                    )
                )
            ],
        }

        def get_datafiles(self, group, level, time_range, file_pattern=None):
            if level not in files:
                raise errors.ReaderError(level)
            return files[level]

        monkeypatch.setattr(instruments.Instrument, "_get_datafiles", get_datafiles)
        monkeypatch.setattr(
            instruments.Instrument, "standardize_data", lambda self, group, data: data
        )

    def test_final_rows_with_only_raw_are_final(self, manual_cal_archive):
        net = Network(["WBB"], "CO2")
        availability = net.get_availability(["2024-01-01", "2024-01-05"])

        assert [(r.level, r.start, r.end) for r in availability.itertuples()] == [
            ("final", pd.Timestamp("2024-01-01"), before("2024-01-03")),
        ]

    def test_a_spread_is_not_a_concentration(self, manual_cal_archive, monkeypatch):
        """``CO2d_ppm_raw_sd`` alone is no data."""
        files = {
            "final": [
                FakeDataFile(
                    pd.DataFrame(
                        {
                            "Time_UTC": pd.to_datetime(["2024-01-01 12:00"]),
                            "CO2d_ppm_cal": [float("nan")],
                            "CO2d_ppm_raw": [float("nan")],
                            "CO2d_ppm_raw_sd": [1.0],
                        }
                    )
                )
            ]
        }

        def get_datafiles(self, group, level, time_range, file_pattern=None):
            if level not in files:
                raise errors.ReaderError(level)
            return files[level]

        monkeypatch.setattr(instruments.Instrument, "_get_datafiles", get_datafiles)
        net = Network(["WBB"], "CO2")

        assert net.get_availability(["2024-01-01", "2024-01-05"]).empty


def test_network_all_sites():
    """'all' keeps every configured site that measures the pollutant."""
    net = Network("all", "O3")
    assert "WBB" in {site.SID for site in net.site_objects}
    assert all("O3" in site.pollutants for site in net.site_objects)


@pytest.mark.chpc
def test_availability_real_archive():
    """WBB ozone over two days of the real archive."""
    net = Network(["WBB"], "O3")
    availability = net.get_availability(["2023-07-01", "2023-07-03"])
    assert not availability.empty
    assert set(availability["level"]) <= {"raw", "qaqc", "calibrated", "final"}
