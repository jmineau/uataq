"""
Tests for the Horel group SODAR reader (uataq.sodar).

Synthetic archives are written with PyTables under ``UATAQ_HOREL_DIR`` (a temporary
folder) using the same layout as the real Horel archive::

    {UATAQ_HOREL_DIR}/oper/mesowest/sodar_data/hdf5archive/
        {SID}_full_metadata_log.h5   /metagroup/{metadata,variables}
        {SID}_{YYYY}_{MM}_sodar.h5   /obsdata/observations

Tests against the real CHPC archive are skipped when it is not mounted.
"""

import datetime as dt
import inspect
import os

import numpy as np
import pandas as pd
import pytest
import tables
import xarray as xr

from uataq import errors
from uataq.filesystem.groupspaces import horel
from uataq.sodar import Sodar, list_stations

MULT = 100  # archive stores WS/WD/MXWS as int(value * 100)
UNITS = {"WS": b"m/s", "WD": b"degrees"}


# -- synthetic archive helpers ------------------------------------------------


def archive_dir(mesowest_dir) -> str:
    """Return (and create) the hdf5archive dir below a mesowest dir."""
    path = os.path.join(mesowest_dir, "sodar_data", "hdf5archive")
    os.makedirs(path, exist_ok=True)
    return path


def write_metadata(mesowest_dir, SID, extra_vars=()):
    """Write a {SID}_full_metadata_log.h5 like the Horel archive."""
    meta = np.array(
        [
            (
                1,
                5,
                SID.encode(),
                SID.encode(),
                b"Test SODAR",
                40.7,
                -111.9,
                1300.0,
                b"2019-02-05",
            )
        ],
        dtype=[
            ("ID", "<u2"),
            ("STATION_ID", "<u2"),
            ("STID", "S8"),
            ("ALIAS", "S8"),
            ("NAME", "S32"),
            ("LATITUDE", "<f4"),
            ("LONGITUDE", "<f4"),
            ("ELEVATION", "<f4"),
            ("DATE_CHANGED", "S10"),
        ],
    )
    names = ["WS", "WD", "MXWS", *extra_vars]
    variables = np.array(
        [
            (
                i + 1,
                name.encode(),
                b"",
                UNITS.get(name, b""),
                name.lower().encode(),
                MULT,
                b"",
            )
            for i, name in enumerate(names)
        ],
        dtype=[
            ("ID", "<u2"),
            ("SHORTNAME", "S8"),
            ("LONGNAME", "S32"),
            ("UNITS", "S16"),
            ("VARALIAS", "S8"),
            ("MULT", "<i4"),
            ("DATE_ADDED", "S10"),
        ],
    )
    path = os.path.join(archive_dir(mesowest_dir), f"{SID}_full_metadata_log.h5")
    with tables.open_file(path, "w") as f:
        group = f.create_group("/", "metagroup")
        f.create_table(group, "metadata", obj=meta)
        f.create_table(group, "variables", obj=variables)
    return path


def write_month(mesowest_dir, SID, times, heights, ws, wd, name=None):
    """
    Write a monthly observation file.

    ``heights``/``ws``/``wd`` are (time, gate) arrays in physical units;
    NaN is written as the -9999 NoData value.
    """
    heights, ws, wd = (np.asarray(a, dtype=float) for a in (heights, ws, wd))
    n_times, n_gates = heights.shape

    def raw(values, mult):
        out = np.where(np.isnan(values), -9999, np.round(values * mult))
        return out.astype("<i4")

    obs = np.zeros(
        n_times,
        dtype=[
            ("STATION_ID", "<u2"),
            ("DATTIM", "<i8"),
            ("HEIGHT", "<i4", (n_gates,)),
            ("MXWS", "<i4", (n_gates,)),
            ("WD", "<i4", (n_gates,)),
            ("WS", "<i4", (n_gates,)),
        ],
    )
    obs["STATION_ID"] = 5
    obs["DATTIM"] = pd.DatetimeIndex(times).as_unit("s").asi8
    obs["HEIGHT"] = raw(heights, 1)
    obs["MXWS"] = raw(ws, MULT)
    obs["WD"] = raw(wd, MULT)
    obs["WS"] = raw(ws, MULT)

    t0 = pd.Timestamp(times[0])
    name = name or f"{SID}_{t0.year:04d}_{t0.month:02d}_sodar.h5"
    path = os.path.join(archive_dir(mesowest_dir), name)
    with tables.open_file(path, "w") as f:
        group = f.create_group("/", "obsdata")
        f.create_table(group, "observations", obj=obs)
    return path


def write_hourly_month(mesowest_dir, SID, start, periods, heights=(10.0, 50.0)):
    """Hourly profiles with WS = hour-of-record and WD = 180, constant heights."""
    times = pd.date_range(start, periods=periods, freq="h")
    n_gates = len(heights)
    hs = np.tile(heights, (periods, 1))
    ws = np.tile(np.arange(periods, dtype=float)[:, None], (1, n_gates))
    wd = np.full((periods, n_gates), 180.0)
    return write_month(mesowest_dir, SID, times, hs, ws, wd)


@pytest.fixture
def mesowest_dir(horel_dir):
    """Return the MesoWest dir below a temporary Horel root (UATAQ_HOREL_DIR)."""
    return horel_dir / "oper" / "mesowest"


@pytest.fixture
def mesowest(mesowest_dir):
    """Make a MesoWest dir with station USDR1 and two months (Jan 31 + Feb 1)."""
    write_metadata(mesowest_dir, "USDR1")
    # Jan 31 00:00 .. 23:00 and Feb 1 00:00 .. 05:00
    write_hourly_month(mesowest_dir, "USDR1", "2024-01-31 00:00", 24)
    write_hourly_month(mesowest_dir, "USDR1", "2024-02-01 00:00", 6)
    return mesowest_dir


def touch_files(mesowest_dir, names):
    """Create empty files in the archive dir."""
    for name in names:
        open(os.path.join(archive_dir(mesowest_dir), name), "w").close()


def names(files):
    """Basenames of file paths."""
    return [os.path.basename(f) for f in files]


# -- module -------------------------------------------------------------------


class TestModule:
    """Module-level constants and helpers."""

    def test_mesowest_dir_in_horel_groupspace(self):
        """The archive is located through the Horel group space."""
        expected = os.path.join(horel.HOREL_DIR, "oper", "mesowest")
        assert expected == horel.MESOWEST_DIR

    def test_list_stations(self, mesowest_dir):
        """Stations are the SIDs with a metadata log."""
        write_metadata(mesowest_dir, "USDR1")
        write_metadata(mesowest_dir, "WSLSA")
        touch_files(mesowest_dir, ["all_sodar_metadata.h5", "USDR1_2024_01_sodar.h5"])
        assert list_stations() == ["USDR1", "WSLSA"]


# -- Sodar() --------------------------------------------------------------------


class TestSodarInit:
    """Constructing a Sodar reads the station metadata log."""

    def test_reads_metadata(self, mesowest_dir):
        """Metadata and variable scale factors are loaded; SID is upper-cased."""
        write_metadata(mesowest_dir, "USDR1")
        s = Sodar("usdr1")
        assert s.SID == "USDR1"
        assert s.archive_dir == archive_dir(mesowest_dir)
        assert s.sodar_dir == os.path.join(str(mesowest_dir), "sodar_data")
        assert s.meta["STID"].iloc[0] == "USDR1"
        assert list(s.variables.index) == ["WS", "WD", "MXWS"]
        assert (s.variables["MULT"] == MULT).all()

    def test_missing_archive(self, horel_dir):
        """A missing archive directory fails clearly."""
        with pytest.raises(FileNotFoundError, match="SODAR archive not found"):
            Sodar("USDR1")

    def test_unknown_station(self, mesowest_dir):
        """An unknown station lists the available ones."""
        write_metadata(mesowest_dir, "USDR1")
        with pytest.raises(FileNotFoundError, match=r"Available stations: \['USDR1'\]"):
            Sodar("XYZ")


# -- get_files ------------------------------------------------------------------


class TestGetFiles:
    """get_files() filters by exact station id, file name, and time range."""

    def test_filters_by_sid_and_name(self, mesowest_dir):
        """Only {SID}_{YYYY}_{MM}_sodar.h5 for this exact SID is returned."""
        write_metadata(mesowest_dir, "USDR1")
        touch_files(
            mesowest_dir,
            [
                "USDR1_2024_01_sodar.h5",
                "USDR1_2024_06_sodar.h5",
                "USDR10_2024_01_sodar.h5",  # longer SID sharing the prefix
                "USDR2_2024_01_sodar.h5",  # different SID
                "USDR1_2024_01_notes.txt",  # wrong suffix
                "USDR1_2024_02_sodar_p1.h5",  # partial file
                "USDR1_2024_13_sodar.h5",  # not a month
            ],
        )
        files = Sodar("USDR1").get_files()
        assert names(files) == ["USDR1_2024_01_sodar.h5", "USDR1_2024_06_sodar.h5"]
        assert all(os.path.dirname(f) == archive_dir(mesowest_dir) for f in files)

    @pytest.mark.parametrize("SID", ["ABC", "ABCDEF", "KSLC1X"])
    def test_sid_length_independent(self, mesowest_dir, SID):
        """Dates are parsed from the name for SIDs that are not 5 characters."""
        write_metadata(mesowest_dir, SID)
        touch_files(
            mesowest_dir, [f"{SID}_2024_03_sodar.h5", f"{SID}_2024_09_sodar.h5"]
        )
        s = Sodar(SID)
        assert names(s.get_files(time_range="2024-03")) == [f"{SID}_2024_03_sodar.h5"]

    def test_filters_by_time_range(self, mesowest_dir):
        """Months overlapping [start, stop] are kept."""
        write_metadata(mesowest_dir, "USDR1")
        touch_files(
            mesowest_dir, [f"USDR1_2024_{m:02d}_sodar.h5" for m in (1, 4, 6, 8)]
        )
        s = Sodar("USDR1")
        # '2024-07' as an end means "through July": its last instant
        files = s.get_files(time_range=("2024-05", "2024-07"))
        assert names(files) == ["USDR1_2024_06_sodar.h5"]

    def test_file_starting_at_stop_is_listed(self, mesowest_dir):
        """A month that begins exactly at the end holds it, so it is listed (#241)."""
        write_metadata(mesowest_dir, "USDR1")
        touch_files(mesowest_dir, ["USDR1_2024_01_sodar.h5", "USDR1_2024_02_sodar.h5"])
        s = Sodar("USDR1")
        files = s.get_files(time_range=["2024-01-15", dt.datetime(2024, 2, 1)])
        assert names(files) == ["USDR1_2024_01_sodar.h5", "USDR1_2024_02_sodar.h5"]

    @pytest.mark.parametrize(
        ("time_range", "expected"),
        [
            ("2024-01", ["2024_01"]),
            ("2023-12", ["2023_12"]),
            (("2023-12-31", "2024-01-01"), ["2023_12", "2024_01"]),
            ((None, dt.datetime(2024, 1, 1)), ["2023_12", "2024_01"]),  # stop included
        ],
    )
    def test_december_rollover(self, mesowest_dir, time_range, expected):
        """Month bounds roll over the year correctly."""
        write_metadata(mesowest_dir, "USDR1")
        touch_files(mesowest_dir, ["USDR1_2023_12_sodar.h5", "USDR1_2024_01_sodar.h5"])
        s = Sodar("USDR1")
        files = s.get_files(time_range=time_range)
        assert names(files) == [f"USDR1_{e}_sodar.h5" for e in expected]

    def test_no_lvl(self):
        """Only raw data is archived, so the methods take no level."""
        for method in (Sodar.get_files, Sodar.read_data):
            assert "lvl" not in inspect.signature(method).parameters


# -- parse ----------------------------------------------------------------------


class TestParse:
    """parse() turns one HDF5 file into a (Time_UTC, gate) Dataset."""

    def test_structure_and_scaling(self, mesowest_dir):
        """Variables are scaled by MULT, NoData becomes NaN, HEIGHT is unscaled."""
        write_metadata(mesowest_dir, "USDR1")
        times = pd.date_range("2024-01-01", periods=2, freq="min")
        path = write_month(
            mesowest_dir,
            "USDR1",
            times,
            heights=[[40, 60, 80], [40, 60, 80]],
            ws=[[5.79, 5.82, np.nan], [1.0, 2.0, 3.0]],
            wd=[[166.4, 168.2, 167.1], [90.0, np.nan, 270.0]],
        )
        variables = Sodar("USDR1").variables
        ds = Sodar.parse(path, variables)

        assert isinstance(ds, xr.Dataset)
        assert dict(ds.sizes) == {"Time_UTC": 2, "gate": 3}
        assert ds["gate"].values.tolist() == [0, 1, 2]
        assert (ds.indexes["Time_UTC"] == times).all()
        names = {"STATION_ID", "Height_m", "MXWS", "Wind_Dir_deg", "Wind_Speed_m_s"}
        assert set(ds.data_vars) == names
        assert ds["Wind_Speed_m_s"].attrs["units"] == "m/s"
        assert ds["Wind_Dir_deg"].attrs["units"] == "degrees"
        assert "units" not in ds["MXWS"].attrs  # the log gives it none
        assert ds["STATION_ID"].dims == ("Time_UTC",)
        np.testing.assert_allclose(ds["Height_m"].values[0], [40, 60, 80])
        np.testing.assert_allclose(ds["Wind_Speed_m_s"].values[0], [5.79, 5.82, np.nan])
        np.testing.assert_allclose(ds["Wind_Dir_deg"].values[1], [90.0, np.nan, 270.0])

    def test_logged_variable_missing_from_file(self, mesowest_dir):
        """Variables in the metadata log but not in an (older) file are skipped."""
        write_metadata(mesowest_dir, "USDR1", extra_vars=("SNR",))
        path = write_hourly_month(mesowest_dir, "USDR1", "2024-01-01", 2)
        variables = Sodar("USDR1").variables
        ds = Sodar.parse(path, variables)
        assert "SNR" not in ds


# -- read_data ------------------------------------------------------------------


class TestReadData:
    """read_data() combines files and slices to [start, end]."""

    def test_reads_all(self, mesowest):
        """All months are combined and sorted by time."""
        data = Sodar("USDR1").read_data()
        times = data.indexes["Time_UTC"]
        assert len(times) == 24 + 6
        assert times.is_monotonic_increasing
        assert times[0] == pd.Timestamp("2024-01-31 00:00")
        assert times[-1] == pd.Timestamp("2024-02-01 05:00")

    def test_single_day_excludes_next_midnight(self, mesowest):
        """A date string covers that day only - no sample at the next 00:00."""
        data = Sodar("USDR1").read_data(time_range="2024-01-31")
        times = data.indexes["Time_UTC"]
        assert len(times) == 24
        assert times[-1] == pd.Timestamp("2024-01-31 23:00")

    def test_date_string_stop_includes_whole_day(self, mesowest):
        """A date string as stop includes that day, but not the next midnight."""
        data = Sodar("USDR1").read_data(time_range=("2024-01-31T12", "2024-01-31"))
        times = data.indexes["Time_UTC"]
        assert times[0] == pd.Timestamp("2024-01-31 12:00")
        assert times[-1] == pd.Timestamp("2024-01-31 23:00")

    def test_datetime_stop_is_included(self, mesowest):
        """A datetime end is included, matching uataq.TimeRange semantics (#241)."""
        data = Sodar("USDR1").read_data(
            time_range=[dt.datetime(2024, 2, 1, 1), dt.datetime(2024, 2, 1, 3)]
        )
        assert data.indexes["Time_UTC"].tolist() == [
            pd.Timestamp("2024-02-01 01:00"),
            pd.Timestamp("2024-02-01 02:00"),
            pd.Timestamp("2024-02-01 03:00"),
        ]

    def test_a_month_read_from_its_stop_shares_only_that_row(self, mesowest):
        """``[a, b]`` and ``[b, c]`` both hold the row at ``b``, and only it."""
        s = Sodar("USDR1")
        b = dt.datetime(2024, 2, 1)
        first = s.read_data(time_range=["2024-01-31", b]).indexes["Time_UTC"]
        second = s.read_data(time_range=[b, "2024-02"]).indexes["Time_UTC"]
        assert set(first) & set(second) == {pd.Timestamp(b)}

    def test_aware_range_reads_the_same_as_utc(self, mesowest):
        """A Mountain-time range reads what the equivalent naive UTC range does (#223)."""
        s = Sodar("USDR1")
        mountain = [
            pd.Timestamp("2024-01-31 18:00", tz="America/Denver"),
            pd.Timestamp("2024-01-31 21:00", tz="America/Denver"),
        ]
        utc = s.read_data(
            time_range=[dt.datetime(2024, 2, 1, 1), dt.datetime(2024, 2, 1, 4)]
        )
        assert utc.sizes["Time_UTC"] > 0
        xr.testing.assert_identical(s.read_data(time_range=mountain), utc)

    def test_no_files(self, mesowest):
        """No overlapping files raises ReaderError before any parsing."""
        s = Sodar("USDR1")
        with pytest.raises(errors.ReaderError, match="No SODAR files for USDR1"):
            s.read_data(time_range="2023")

    def test_parallel_matches_serial(self, mesowest):
        """Two workers give the same result as serial parsing."""
        s = Sodar("USDR1")
        xr.testing.assert_identical(s.read_data(workers=2), s.read_data())

    def test_gate_count_change_is_padded(self, mesowest_dir):
        """Months with a different number of range gates are padded with NaN."""
        write_metadata(mesowest_dir, "USDR1")
        write_hourly_month(mesowest_dir, "USDR1", "2024-01-31", 2, heights=(10.0, 50.0))
        write_hourly_month(
            mesowest_dir, "USDR1", "2024-02-01", 2, heights=(10.0, 50.0, 90.0)
        )
        data = Sodar("USDR1").read_data()
        assert dict(data.sizes) == {"Time_UTC": 4, "gate": 3}
        assert np.isnan(data["Height_m"].values[:2, 2]).all()
        np.testing.assert_allclose(data["Height_m"].values[2:, 2], 90.0)


# -- get_winds_at_height -----------------------------------------------------------


def profile(heights, wd, ws, times=None):
    """Build a small (Time_UTC, gate) SODAR-like Dataset."""
    heights = np.asarray(heights, dtype=float)
    times = (
        times
        if times is not None
        else pd.date_range("2024-01-01", periods=len(heights), freq="h")
    )
    return xr.Dataset(
        {
            "Height_m": (("Time_UTC", "gate"), heights),
            "Wind_Dir_deg": (("Time_UTC", "gate"), np.asarray(wd, dtype=float)),
            "Wind_Speed_m_s": (("Time_UTC", "gate"), np.asarray(ws, dtype=float)),
        },
        coords={"Time_UTC": times, "gate": np.arange(heights.shape[1])},
    )


class TestGetWindsAtHeight:
    """get_winds_at_height() picks the gate at a height at every timestamp."""

    def test_selects_gate_and_renames(self):
        """Selects the gate matching a height and renames columns."""
        ds = profile(
            np.tile([10.0, 50.0], (3, 1)),
            wd=[[100, 200], [110, 210], [120, 220]],
            ws=[[1, 2], [3, 4], [5, 6]],
        )
        winds = Sodar.get_winds_at_height(ds, 50.0)
        assert list(winds.columns) == ["Wind_Dir_deg", "Wind_Speed_m_s"]
        assert winds.index.name == "Time_UTC"
        assert winds["Wind_Dir_deg"].tolist() == [200.0, 210.0, 220.0]
        assert winds["Wind_Speed_m_s"].tolist() == [2.0, 4.0, 6.0]

    def test_missing_height_raises_value_error(self):
        """A height with no gate raises a clear ValueError, not IndexError."""
        ds = profile(
            np.tile([10.0, 50.0], (2, 1)), wd=[[1, 2], [3, 4]], ws=[[1, 2], [3, 4]]
        )
        with pytest.raises(
            ValueError, match=r"height 75.*Available heights: \[10.0, 50.0\]"
        ):
            Sodar.get_winds_at_height(ds, 75)

    def test_heights_change_over_time(self):
        """The gate is found per timestamp, not from the first record."""
        ds = profile(
            [[10.0, 50.0], [50.0, 90.0], [50.0, 90.0]],
            wd=[[100, 200], [300, 310], [320, 330]],
            ws=[[1, 2], [3, 4], [5, 6]],
        )
        # 90 m is absent from the first record but present later
        winds90 = Sodar.get_winds_at_height(ds, 90)
        assert winds90.index.tolist() == list(ds.indexes["Time_UTC"][1:])
        assert winds90["Wind_Speed_m_s"].tolist() == [4.0, 6.0]
        # 50 m is gate 1 first, then gate 0
        winds50 = Sodar.get_winds_at_height(ds, 50)
        assert winds50["Wind_Speed_m_s"].tolist() == [2.0, 3.0, 5.0]
        assert winds50["Wind_Dir_deg"].tolist() == [200.0, 300.0, 320.0]

    def test_drops_all_nan_rows(self):
        """Timestamps with no valid winds at the height are dropped."""
        ds = profile(
            np.tile([10.0, 50.0], (3, 1)),
            wd=[[1, np.nan], [2, 20], [3, 30]],
            ws=[[1, np.nan], [2, 2], [3, 3]],
        )
        winds = Sodar.get_winds_at_height(ds, 50)
        assert len(winds) == 2

    def test_without_gate_coordinate(self):
        """Datasets without a gate coordinate (old lair output) still work."""
        ds = profile(
            np.tile([10.0, 50.0], (2, 1)), wd=[[1, 2], [3, 4]], ws=[[5, 6], [7, 8]]
        )
        winds = Sodar.get_winds_at_height(ds.drop_vars("gate"), 10)
        assert winds["Wind_Speed_m_s"].tolist() == [5.0, 7.0]


def test_parse_then_winds_end_to_end(mesowest):
    """read_data() output feeds get_winds_at_height()."""
    data = Sodar("USDR1").read_data(time_range="2024-02-01")
    winds = Sodar.get_winds_at_height(data, 50)
    assert winds["Wind_Speed_m_s"].tolist() == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    assert (winds["Wind_Dir_deg"] == 180.0).all()


# -- real CHPC archive (skipped off-cluster) ---------------------------------------

REAL_ARCHIVE = os.path.join(horel.MESOWEST_DIR, "sodar_data", "hdf5archive")
requires_archive = pytest.mark.skipif(
    not os.path.isdir(REAL_ARCHIVE), reason="Horel SODAR archive not available"
)


@requires_archive
class TestRealArchive:
    """Light reads against the real Horel archive (one ~200 KB file)."""

    def test_stations(self):
        """Known stations are listed."""
        stations = list_stations()
        assert {"USDR1", "USDR2", "WSLSA"} <= set(stations)

    def test_partial_file_is_skipped(self):
        """USDR2_2018_12_sodar_p1.h5 is not treated as a monthly file."""
        files = Sodar("USDR2").get_files(time_range="2018-12")
        assert names(files) == ["USDR2_2018_12_sodar.h5"]

    def test_read_one_day(self):
        """A single day from a small file parses to sensible winds."""
        s = Sodar("WSLSA")
        assert names(s.get_files(time_range="2019-06")) == ["WSLSA_2019_06_sodar.h5"]
        data = s.read_data(time_range="2019-06-01")
        times = data.indexes["Time_UTC"]
        assert times[0] >= pd.Timestamp("2019-06-01")
        assert times[-1] < pd.Timestamp("2019-06-02")
        assert {"Height_m", "Wind_Dir_deg", "Wind_Speed_m_s"} <= set(data.data_vars)
        assert float(data["Wind_Speed_m_s"].max()) < 100  # m/s after MULT scaling
        winds = Sodar.get_winds_at_height(data, 100)
        assert not winds.empty
        assert winds["Wind_Dir_deg"].dropna().between(0, 360).all()
