"""
Shared fixtures, helpers and constants for UATAQ tests.
"""

import datetime as dt
import gzip
import os
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
import tables

#: The MetOne swaps, from horel's raw files: the ES642's last sample (in the
#: month's ``esampler.h5_prior405upgrade``, except BUS01's, whose swap fell in
#: a gap with no file) and the ES405's first row (in the month's plain
#: ``esampler.h5``)
METONE_SWAPS = {
    "BUS01": ("2025-10-09 02:17:10", "2026-02-17 21:28:00"),
    "BUS02": ("2025-03-13 00:37:10", "2025-03-13 02:38:00"),
    "BUS03": ("2024-12-05 05:47:35", "2024-12-05 06:09:00"),
    "TRX01": ("2025-01-06 18:10:28", "2025-01-06 19:30:00"),
    "TRX02": ("2025-01-06 20:15:50", "2025-01-07 01:03:00"),
    "TRX03": ("2025-01-03 17:15:42", "2025-01-03 20:16:00"),
}

JUNE = int(pd.Timestamp("2024-06-01").timestamp())


def write_h5(path, columns: dict[str, list]) -> str:
    """Write a horel raw table: ``EPOCHTIME`` (int) plus float32 columns."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    dtype = [("EPOCHTIME", "<i8")] + [(c, "<f4") for c in columns if c != "EPOCHTIME"]
    rows = np.zeros(len(columns["EPOCHTIME"]), dtype=dtype)
    for c, values in columns.items():
        rows[c] = values
    with tables.open_file(str(path), mode="w") as f:
        group = f.create_group("/", "obsdata")
        f.create_table(group, "observations", rows)
    return str(path)


def write_csv_gz(path, header: list[str], units: list[str], rows: list[list]) -> str:
    """Write a horel finalized CSV: header, units row, then data rows."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = [",".join(header), ",".join(units)]
    lines += [",".join(str(v) for v in row) for row in rows]
    with gzip.open(path, "wt") as f:
        f.write("\n".join(lines) + "\n")
    return str(path)


# A TRX-like finalized file: GPS, logger, ES642 and 2B in one table.
TRX_HEADER = [
    "Timestamp",
    "Latitude",
    "Longitude",
    "Elevation",
    "Battery_Voltage",
    "ES642_PM2.5_Concentration",
    "ES642_Internal_Air_Temperature",
    "2B_Ozone_Concentration",
    "2B_Air_Flow_Rate",
    "2B_Internal_Air_Pressure",
    "PM2.5_Data_Flagged",
    "Ozone_Data_Flagged",
]
TRX_UNITS = ["UTC", "ddeg", "ddeg", "m", "volts", "ug/m3", "degC"]
TRX_UNITS += ["ppbv", "L/min", "hpa", "binary", "binary"]


@pytest.fixture
def lin_data_dir(tmp_path, monkeypatch):
    """Return an empty Lin group data folder, with LINGROUP_MEASUREMENTS_DIR set to its root."""
    data = tmp_path / "measurements" / "data"
    data.mkdir(parents=True)
    monkeypatch.setenv("LINGROUP_MEASUREMENTS_DIR", str(data.parent))
    return data


@pytest.fixture
def horel_dir(tmp_path, monkeypatch):
    """Return an empty Horel group root, with UATAQ_HOREL_DIR set to it."""
    monkeypatch.setenv("UATAQ_HOREL_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def write_t400_final(lin_data_dir):
    """
    Return a writer of WBB T400 final files (``Time_UTC,O3_ppb`` rows).

    ``lin.DATA_CONFIG`` is patched to those two columns while the test runs.
    """
    from uataq.filesystem.groupspaces import lin

    folder = lin_data_dir / "wbb" / "teledyne_t400" / "final"
    folder.mkdir(parents=True)

    def write(rows: str, name: str = "2024_06_final.dat"):
        path = folder / name
        path.write_text("Time_UTC,O3_ppb\n" + rows)
        return path

    config = {"final": {"col_names": ["Time_UTC", "O3_ppb"], "col_types": "Td"}}
    with patch.dict(lin.DATA_CONFIG, {"teledyne_t400": config}):
        yield write


@pytest.fixture
def sample_datetime_range():
    """Return a sample datetime range tuple."""
    start = dt.datetime(2024, 1, 1, 0, 0, 0)
    stop = dt.datetime(2024, 1, 31, 23, 59, 59)
    return start, stop


@pytest.fixture
def mock_config():
    """Return a mock site configuration."""
    return {
        "name": "Test Site",
        "is_active": True,
        "is_mobile": False,
        "latitude": 40.7608,
        "longitude": -111.8910,
        "zagl": 10.0,
        "loggers": {
            "horel": "horel-group",
            "lin": "lin-group",
        },
        "instruments": {
            "crds": {
                "loggers": {"horel": "horel-group"},
                "installation_date": "2023-01-01",
                "removal_date": None,
            },
            "licor": {
                "loggers": {"lin": "lin-group"},
                "installation_date": "2023-06-01",
                "removal_date": None,
            },
        },
    }


@pytest.fixture
def temp_test_dir(tmp_path):
    """Create a temporary test directory structure."""
    raw_dir = tmp_path / "raw" / "2024" / "01"
    raw_dir.mkdir(parents=True, exist_ok=True)

    qaqc_dir = tmp_path / "qaqc" / "2024" / "01"
    qaqc_dir.mkdir(parents=True, exist_ok=True)

    # Create sample data files
    for day in range(1, 4):
        with open(raw_dir / f"site_instrument_{day:02d}.dat", "w") as f:
            f.write(f"# Sample data for day {day}\n")

    return tmp_path
