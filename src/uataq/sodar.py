"""
SODAR wind profiles from the Horel group MesoWest archive.

Reads SODAR (SOnic Detection And Ranging) wind-profile data that the Horel
group archives as monthly HDF5 files under
``horel-group/oper/mesowest/sodar_data/hdf5archive``::

    {SID}_full_metadata_log.h5    station metadata + variable scale factors
    {SID}_{YYYY}_{MM}_sodar.h5    one month of profiles

The archive is located through the Horel group space
(:data:`uataq.filesystem.groupspaces.horel.MESOWEST_DIR`); set ``UATAQ_HOREL_DIR``
to read a copy elsewhere.

SODAR stations are MesoWest stations, not UATAQ sites, so they are not part of
the :doc:`configuration </reference/config>` and are read directly with :class:`Sodar`
rather than through :func:`uataq.read_data`. Profiles are returned as an
:class:`xarray.Dataset` with dimensions ``(Time_UTC, gate)``, where ``gate`` is the
index of the range gate (the height is the ``Height_m`` variable). The wind
direction and speed are ``Wind_Dir_deg`` and ``Wind_Speed_m_s``; the other
variables keep their MesoWest names, with their unit in ``attrs["units"]``.

Examples
--------
The examples read the archive, so the tests do not run them. A station has files
for some months only (USDR1 has none for 2019): a range with no file raises
:class:`~uataq.errors.ReaderError`.

>>> from uataq.sodar import Sodar
>>> sodar = Sodar("USDR1")  # doctest: +SKIP
>>> data = sodar.read_data(time_range=["2021-01-01", "2021-01-31"])  # doctest: +SKIP
>>> winds = Sodar.get_winds_at_height(data, height=100)  # doctest: +SKIP
"""

import datetime as dt
import logging
import multiprocessing
import os
import re

import numpy as np
import pandas as pd
import tables
import xarray as xr

from uataq import errors, filesystem
from uataq.filesystem.core import NODATA
from uataq.filesystem.groupspaces import horel
from uataq.timerange import TimeRange, TimeRangeTypes

_logger = logging.getLogger(__name__)

#: Metadata log file name suffix (``{SID}_full_metadata_log.h5``).
_METAFILE_SUFFIX = "_full_metadata_log.h5"

#: The archive's short names of the variables uataq names with their unit, and
#: their names in the dataset. ``HEIGHT`` is in meters above ground level.
_RENAMES = {
    "WD": "Wind_Dir_deg",
    "WS": "Wind_Speed_m_s",
    "HEIGHT": "Height_m",
}


def _archive_dir() -> str:
    """Return the SODAR HDF5 archive directory below the MesoWest directory."""
    return os.path.join(horel.MESOWEST_DIR, "sodar_data", "hdf5archive")


def list_stations() -> list[str]:
    """
    List the SODAR station IDs available in the archive.

    A station is available if it has a ``{SID}_full_metadata_log.h5`` file in the
    archive under :data:`uataq.filesystem.groupspaces.horel.MESOWEST_DIR`.

    Returns
    -------
    list[str]
        Sorted station IDs.
    """
    archive_dir = _archive_dir()
    return sorted(
        f[: -len(_METAFILE_SUFFIX)]
        for f in os.listdir(archive_dir)
        if f.endswith(_METAFILE_SUFFIX)
    )


class Sodar:
    """
    Horel group SODAR wind profiler.

    Parameters
    ----------
    SID : str
        Station identifier, e.g. ``"USDR1"`` (case-insensitive).

    Attributes
    ----------
    SID : str
        Upper-case station identifier.
    sodar_dir : str
        ``sodar_data`` in :data:`uataq.filesystem.groupspaces.horel.MESOWEST_DIR`.
    archive_dir : str
        ``sodar_data/hdf5archive`` in the same directory.
    metafile : str
        Path to the station's metadata log.
    meta : pandas.DataFrame
        Station metadata log (location, name, changes).
    variables : pandas.DataFrame
        Variable metadata indexed by ``SHORTNAME``; the ``MULT`` column holds
        the integer scale factor applied in :meth:`parse`.

    Raises
    ------
    FileNotFoundError
        If the archive directory or the station's metadata log does not exist.
    """

    def __init__(self, SID: str):
        """Initialize the Sodar and read the station's metadata log."""
        self.SID = SID.upper()

        self.archive_dir = _archive_dir()
        self.sodar_dir = os.path.dirname(self.archive_dir)
        if not os.path.isdir(self.archive_dir):
            raise FileNotFoundError(
                f"SODAR archive not found: {self.archive_dir}. "
                "Set UATAQ_HOREL_DIR to read a copy elsewhere."
            )

        self.metafile = os.path.join(self.archive_dir, f"{self.SID}{_METAFILE_SUFFIX}")
        if not os.path.isfile(self.metafile):
            raise FileNotFoundError(
                f"No SODAR metadata log for station '{self.SID}' ({self.metafile}). "
                f"Available stations: {list_stations()}"
            )
        self.meta = pd.read_hdf(self.metafile, key="metagroup/metadata")
        variables = pd.read_hdf(self.metafile, key="metagroup/variables")
        assert isinstance(variables, pd.DataFrame)
        self.variables = variables.set_index("SHORTNAME")

        # Monthly files are named {SID}_{YYYY}_{MM}_sodar.h5 (exact SID match)
        self._file_pattern = re.compile(
            rf"^{re.escape(self.SID)}_(?P<year>\d{{4}})_(?P<month>0[1-9]|1[0-2])_sodar\.h5$"
        )

    def __repr__(self) -> str:
        return f"Sodar('{self.SID}')"

    def get_files(self, time_range: TimeRange | TimeRangeTypes = None) -> list[str]:
        """
        List archived SODAR HDF5 files for this station within a time range.

        Parameters
        ----------
        time_range : TimeRange | TimeRangeTypes, optional
            Keep files whose month overlaps ``[start, end]``. Default is None
            which lists all files.

        Returns
        -------
        list[str]
            Matching file paths, sorted by month.
        """
        time_range = TimeRange(time_range)

        files = []
        for name in sorted(os.listdir(self.archive_dir)):
            match = self._file_pattern.match(name)
            if match is None:
                # Other stations, metadata logs, partial files (e.g. *_sodar_p1.h5)
                continue
            year, month = int(match["year"]), int(match["month"])
            month_start = dt.datetime(year, month, 1)
            month_stop = dt.datetime(year + month // 12, month % 12 + 1, 1)
            if time_range._overlaps(month_start, month_stop):
                files.append(os.path.join(self.archive_dir, name))
        return files

    @staticmethod
    def parse(file: str, variables: pd.DataFrame) -> xr.Dataset:
        """
        Parse a single SODAR HDF5 file into an xarray Dataset.

        NoData (``-9999``) becomes NaN and each variable listed in
        ``variables`` is divided by its ``MULT`` scale factor.

        Parameters
        ----------
        file : str
            Path to a ``{SID}_{YYYY}_{MM}_sodar.h5`` file.
        variables : pandas.DataFrame
            Variable metadata indexed by ``SHORTNAME`` with a ``MULT`` column
            (:attr:`Sodar.variables`).

        Returns
        -------
        xarray.Dataset
            ``STATION_ID`` on ``Time_UTC`` and one ``(Time_UTC, gate)``
            variable per profile field: ``Height_m``, ``Wind_Dir_deg`` and
            ``Wind_Speed_m_s`` (the archive's ``HEIGHT``, ``WD`` and ``WS``),
            and the rest under their archive names, each with its unit in
            ``attrs["units"]``.
        """
        _logger.debug(f"Parsing {file}")
        h5 = tables.open_file(file, mode="r")
        try:
            table = h5.get_node("/obsdata/observations")
            if not isinstance(table, tables.Table):
                raise errors.ParserError(
                    f"{file}: /obsdata/observations is not a table"
                )
            data = table.read()
        finally:
            h5.close()

        time = pd.to_datetime(data["DATTIM"], unit="s").as_unit("ns")
        profile_vars = [
            name
            for name in data.dtype.names or ()
            if name not in ("DATTIM", "STATION_ID")
        ]
        n_gates = data[profile_vars[0]].shape[1] if profile_vars else 0

        ds = xr.Dataset(
            data_vars={
                "STATION_ID": (["Time_UTC"], data["STATION_ID"]),
                **{var: (["Time_UTC", "gate"], data[var]) for var in profile_vars},
            },
            coords={"Time_UTC": time, "gate": np.arange(n_gates)},
        )

        ds = ds.where(ds != NODATA)

        for var, mult in variables["MULT"].items():
            # Variables added to the log later are absent from older files
            if var in ds:
                ds[var] = ds[var] / mult
        for var, units in variables["UNITS"].items():
            if var in ds and units:
                ds[var].attrs["units"] = units

        return ds.rename({k: v for k, v in _RENAMES.items() if k in ds})

    def read_data(
        self,
        time_range: TimeRange | TimeRangeTypes = None,
        workers: int = 1,
    ) -> xr.Dataset:
        """
        Read and combine SODAR profiles over a time range.

        Parameters
        ----------
        time_range : TimeRange | TimeRangeTypes, optional
            Time range to read, ``start <= Time_UTC <= end`` (see
            :class:`uataq.timerange.TimeRange`). A date string as the end
            includes that whole day. Default is None which reads all data.
        workers : int, optional
            The number of worker processes. Default is 1; -1 uses every available core.

        Returns
        -------
        xarray.Dataset
            Profiles with dimensions ``(Time_UTC, gate)``, sorted by time.

        Raises
        ------
        uataq.errors.ReaderError
            If no files overlap ``time_range``.
        uataq.errors.ParserError
            If a file's ``/obsdata/observations`` is not a table.
        """
        time_range = TimeRange(time_range)
        files = self.get_files(time_range)
        if not files:
            raise errors.ReaderError(
                f"No SODAR files for {self.SID} in {self.archive_dir} "
                f"overlapping {time_range}"
            )

        processes = filesystem.worker_count(workers, len(files))
        if processes > 1:
            _logger.debug(f"Parsing {len(files)} files with {processes} processes...")
            with multiprocessing.Pool(processes=processes) as pool:
                datasets = pool.starmap(
                    Sodar.parse, [(file, self.variables) for file in files]
                )
        else:
            datasets = [Sodar.parse(file, self.variables) for file in files]

        data = xr.concat(
            datasets,
            dim="Time_UTC",
            data_vars="all",
            coords="different",
            compat="equals",
            join="outer",  # pads with NaN if the number of range gates changes
        ).sortby("Time_UTC")

        return data.isel(Time_UTC=time_range._mask(data.indexes["Time_UTC"]))

    @staticmethod
    def get_winds_at_height(data: xr.Dataset, height: float) -> pd.DataFrame:
        """
        Extract wind direction and speed at a given height.

        The gate is matched against ``Height_m`` at every timestamp, so the
        result is correct even if the range gates change within ``data``.
        Timestamps without a gate at ``height`` are dropped.

        Parameters
        ----------
        data : xarray.Dataset
            SODAR profiles from :meth:`read_data` or :meth:`parse`.
        height : float
            Height of the range gate, in meters above ground level.

        Returns
        -------
        pandas.DataFrame
            ``Wind_Dir_deg`` and ``Wind_Speed_m_s`` columns indexed by ``Time_UTC``.

        Raises
        ------
        ValueError
            If no gate is at ``height`` anywhere in ``data``.
        """
        is_height = data["Height_m"] == height
        has_height = is_height.any("gate")
        if not bool(has_height.any()):
            heights = data["Height_m"].values
            available = np.unique(heights[np.isfinite(heights)]).tolist()
            raise ValueError(
                f"No SODAR gate at height {height}. Available heights: {available}"
            )

        gate = is_height.argmax("gate")  # matching gate at each time
        winds = (
            data[["Wind_Dir_deg", "Wind_Speed_m_s"]]
            .isel(gate=gate)
            .where(has_height)
            .drop_vars("gate", errors="ignore")
            .to_dataframe()
        )

        return winds.dropna(how="all")
