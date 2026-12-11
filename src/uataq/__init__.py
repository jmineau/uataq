"""
UATAQ

Read UATAQ data
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version

try:
    __version__ = _version("uataq")  # set by setuptools-scm from git tags
except PackageNotFoundError:  # pragma: no cover - not installed
    __version__ = "0+unknown"
__author__ = "James Mineau"
__email__ = "jameskmineau@gmail.com"

import datetime as dt
import importlib
import logging
from types import ModuleType
from typing import Literal

import geopandas as gpd
import pandas as pd

# Best-practice for libraries: don't emit output unless the caller opts in.
logging.getLogger(__name__).addHandler(logging.NullHandler())

# E402: these must follow the NullHandler above -- importing the submodules
# builds the `laboratory` singleton, which logs while it reads config.json.
from . import instruments  # noqa: E402
from ._laboratory import Laboratory, get_site, laboratory  # noqa: E402
from .network import Network  # noqa: E402
from .pollutants import concentration_columns  # noqa: E402
from .sites import MobileSite, Site, _all_or_mult_strs  # noqa: E402
from .timerange import TimeRange, TimeRangeTypes  # noqa: E402

#: UATAQ Laboratory object.
#:
#: The laboratory is a singleton instance of the
#: :class:`~uataq.Laboratory` class, which is initialized with the
#: :doc:`UATAQ configuration file </reference/config>`. The configuration file is a JSON
#: file which specifies UATAQ site characteristics including name, location,
#: status, research groups collecting data, and installed instruments.
#:
#: :meta hide-value:
laboratory: Laboratory


def read_data(
    SID: str,
    instruments: _all_or_mult_strs = "all",
    group: instruments.GroupSelection = None,
    level: str | None = None,
    time_range: TimeRange | TimeRangeTypes = None,
    workers: int = 1,
    file_pattern: str | None = None,
) -> dict[str, pd.DataFrame]:
    """
    Read data from an instrument at a site.

    Parameters
    ----------
    SID : str
        The site ID.
    instruments : str | list[str] | tuple[str] | set[str] | 'all'
        The instrument(s) to read data from.
    group : str | Mapping[str, str] | None
        The research group to read data from. A name applies to every
        instrument; a mapping of instrument name to group name sets it per
        instrument. Default None selects each instrument's group
        automatically (see :ref:`input-group`).
    level : str | None
        The data level: ``'raw'``, ``'qaqc'``, ``'calibrated'`` or ``'final'``
        (see :ref:`data-levels`). Default None reads the highest level the
        instrument has (see :ref:`which-level`).
    time_range : str | list[Union[str, dt.datetime, None]] | tuple[Union[str, dt.datetime, None], Union[str, dt.datetime, None]] | slice | None
        The time range to read data, in UTC (see :ref:`input-time-range`).
        Default is None which reads all available data.
    workers : int
        The number of worker processes. Default is 1; -1 uses every available core.
    file_pattern : str | None
        Keep only the files whose path contains this text (a plain substring,
        not a glob or a regular expression). Default None keeps every file. See
        :ref:`input-file-pattern`.

    Returns
    -------
    dict[str, pd.DataFrame]
        One table for each instrument, keyed by the instrument's name.

    Raises
    ------
    ~uataq.errors.ReaderError
        If no instrument has data in the range. The message says, for each
        instrument, why it gave none: the files it looked for, and the first
        and last period it has files for, or the levels it has when it has none
        at ``level`` (see :doc:`/guides/errors`).
    ~uataq.errors.InvalidGroupError
        If ``group`` names a group that uataq does not know. A group that does
        not log an instrument only skips that instrument, so you get a
        ``ReaderError`` when none is left.
    ~uataq.errors.InstrumentNotFoundError
        If the site has no such instrument.
    TypeError
        If ``group`` is not a str, a mapping or None.
    ValueError
        If ``group`` is a mapping with a key that is not an instrument at the
        site, or ``level`` is not one of the data levels.

    Warns
    -----
    DataFileWarning
        If a data file is not what the reader expects and the read went on without
        all of it (see :doc:`/guides/errors`).
    """
    site = get_site(SID)
    data = site.read_data(instruments, group, level, time_range, workers, file_pattern)

    return data


def get_obs(
    SID: str,
    pollutants: _all_or_mult_strs = "all",
    format: Literal["wide", "long"] = "wide",
    group: instruments.GroupSelection = None,
    time_range: TimeRange | TimeRangeTypes = None,
    workers: int = 1,
    **kwargs,
) -> pd.DataFrame:
    """
    Get observations from a site.

    Parameters
    ----------
    SID : str
        The site ID.
    pollutants : str | list[str] | tuple[str] | set[str] | 'all'
        The pollutant(s) to get observations for.
    format : 'wide' | 'long'
        The format of the data. Default is 'wide'.
    group : str | Mapping[str, str] | None
        The research group to read data from. A name applies to every
        instrument; a mapping of instrument name to group name sets it per
        instrument. Default None selects each instrument's group
        automatically (see :ref:`input-group`).
    time_range : str | list[Union[str, dt.datetime, None]] | tuple[Union[str, dt.datetime, None], Union[str, dt.datetime, None]] | slice | None
        The time range to get observations, in UTC (see :ref:`input-time-range`).
        Default is None which gets all available data.
    workers : int
        The number of worker processes. Default is 1; -1 uses every available core.
    kwargs
        Additional keyword arguments to pass to the site's `get_obs` method.
        The only one a site takes is ``include_gps`` (``False`` returns a
        mobile site's rows without a position; see :ref:`input-include-gps`).

    Returns
    -------
    pd.DataFrame
        The observations, from the ``final`` level (see :func:`uataq.read_data`
        to read another level), indexed by ``Time_UTC`` and sorted by time. They
        combine every instrument that measures the pollutants asked for. The
        ``wide`` format has a column for each concentration column of the
        pollutants (``CO2d_ppm_cal`` and ``CO2d_ppm_raw``, ``O3_ppb`` and so
        on: those :func:`~uataq.concentration_columns` picks with ``raw=True``,
        so ``'NO'`` gives ``NO_ppb`` and not ``NO2_ppb``); the ``long`` format
        has a ``pollutant`` column (those names) and a ``value`` column. An
        ``instrument`` column after them names the instrument each row came from
        (the name :func:`get_network_obs` uses), so
        ``obs.resample("h").mean(numeric_only=True)`` leaves it out. The wide
        columns come instrument by instrument, in the order the ``pollutants``
        were asked for (a set is sorted; ``'all'`` follows the site's config),
        and the same on every call. Rows on one timestamp come in that order
        too. At a mobile site it is a ``geopandas.GeoDataFrame`` that also has
        the position of each row (see :doc:`/guides/mobile_sites`).

    Raises
    ------
    ~uataq.errors.ReaderError
        If no instrument at the site has data for the pollutants in the range.
        The message says why for each one (see :doc:`/guides/errors`).
    ValueError
        If a pollutant is not measured at the site (the message says which
        pollutants the site does measure, and tells a pollutant uataq reads at
        other sites from a name it does not know), if ``group`` is a mapping
        with a key that is not an instrument at the site, or if ``time_range``
        is empty (``""`` or ``[]``) or starts after it ends.
    TypeError
        If you pass ``level`` (``get_obs`` always reads the ``final`` level;
        use :func:`uataq.read_data` to read another), any other keyword it does
        not take (a misspelled ``time_range``, say), or a ``group`` that is not
        a str, a mapping or None.

    Warns
    -----
    DataFileWarning
        If a data file is not what the reader expects and the read went on without
        all of it (see :doc:`/guides/errors`).
    EmptyResultWarning
        If the site has files for the range but no data in them, so the table
        has no rows (a range with no files raises ``ReaderError`` instead); at
        a mobile site also when there are rows but none found a GPS fix.
    DroppedPollutantWarning
        If you name several pollutants and none of the instruments that measure
        one of them gave data (no files for the range, or not installed then),
        so the table leaves it out. The warning names the pollutants and the
        instruments. ``pollutants='all'`` does not warn, and when none of the
        pollutants has data the read raises ``ReaderError`` instead.
    """
    site = get_site(SID)
    obs = site.get_obs(pollutants, format, group, time_range, workers, **kwargs)

    return obs


def get_recent_obs(
    SID: str,
    recent: str | dt.timedelta = dt.timedelta(days=10),
    pollutants: _all_or_mult_strs = "all",
    format: Literal["wide", "long"] = "wide",
    group: instruments.GroupSelection = None,
    workers: int = 1,
    **kwargs,
) -> pd.DataFrame:
    """
    Get recent observations from a site.

    Parameters
    ----------
    SID : str
        The site ID.
    recent : str | dt.timedelta
        The recent time range. Default is 10 days.
    pollutants : str | list[str] | tuple[str] | set[str] | 'all'
        The pollutant(s) to get observations for.
    format : 'wide' | 'long'
        The format of the data. Default is 'wide'.
    group : str | Mapping[str, str] | None
        The research group to read data from. A name applies to every
        instrument; a mapping of instrument name to group name sets it per
        instrument. Default None selects each instrument's group
        automatically (see :ref:`input-group`).
    workers : int
        The number of worker processes. Default is 1; -1 uses every available core.
    kwargs
        Additional keyword arguments to pass to the site's `get_obs` method.
        The only one a site takes is ``include_gps`` (``False`` returns a
        mobile site's rows without a position; see :ref:`input-include-gps`).

    Returns
    -------
    pd.DataFrame
        The recent observations, from the final level, in the form
        :func:`get_obs` returns.

    Raises
    ------
    ~uataq.errors.ReaderError
        If no instrument at the site has data in the range, as at a site that
        has stopped (see :doc:`/guides/errors`).
    ValueError
        If a pollutant is not measured at the site, or ``group`` is a mapping
        with a key that is not an instrument at the site (see :func:`get_obs`).
    TypeError
        If you pass a keyword it does not take, or a ``group`` that is not a
        str, a mapping or None (see :func:`get_obs`).

    Warns
    -----
    DataFileWarning
        If a data file is not what the reader expects and the read went on without
        all of it (see :doc:`/guides/errors`).
    EmptyResultWarning
        If nothing in the site's files falls in the range, so the table has no
        rows (see :func:`get_obs`).
    DroppedPollutantWarning
        If you name several pollutants and one of them has no data in the
        range (see :func:`get_obs`).
    """
    site = get_site(SID)
    obs = site.get_recent_obs(recent, pollutants, format, group, workers, **kwargs)

    return obs


def get_network_obs(
    sites: str | list[str] | tuple[str, ...],
    pollutant: str,
    group: instruments.GroupSelection = None,
    time_range: TimeRange | TimeRangeTypes = None,
    workers: int = 1,
) -> gpd.GeoDataFrame:
    """
    Get observations for a network of sites for a single pollutant.

    Convenience wrapper around Network.get_obs() that combines measurements
    from multiple sites (stationary and/or mobile) into a single GeoDataFrame.
    Each site is read as :func:`get_obs` reads it, at the ``final`` level: a
    site with no final data in the range is left out.

    Parameters
    ----------
    sites : str | list[str] | tuple[str, ...]
        List of site identifiers to include in the network, or ``'all'`` for
        every configured site (those not measuring the pollutant drop out).
        A single site ID as a string, such as ``"TRX01"``, is a network of
        that one site, the same as ``["TRX01"]``. An ID that is not in the
        configuration raises a ``ValueError`` that names it.
    pollutant : str
        The pollutant to retrieve observations for (e.g., 'CO2', 'O3', 'NO2').
    group : str | Mapping[str, str] | None, optional
        The research group to read data from. A name applies to every
        instrument; a mapping of instrument name to group name sets it per
        instrument. Default None selects each instrument's group
        automatically (see :ref:`input-group`).
    time_range : TimeRange | TimeRangeTypes, optional
        The time range to retrieve data for, in UTC (see :ref:`input-time-range`).
        Can be a TimeRange object, string, list, or None (all data). Default is None.
    workers : int, optional
        The number of worker processes for parallel data reading. Default is 1; -1 uses every
        available core.

    Returns
    -------
    geopandas.GeoDataFrame
        A GeoDataFrame with the following structure:

        - Index: Time_UTC (datetime)
        - Columns: [pollutant columns], instrument, SID, Latitude_deg,
          Longitude_deg, zagl_m, geometry; mobile sites also have their speed,
          course and ``GPS_Group`` (see :doc:`/guides/mobile_sites`)
        - CRS: EPSG:4326

    Raises
    ------
    ~uataq.errors.ReaderError
        If none of the sites has data for the pollutant in the range. The
        message gives the reason for the first three sites (see
        :doc:`/guides/errors`).
    ValueError
        If ``sites`` is empty, a site ID is not in the configuration, none of
        the sites measures the pollutant (the message lists the sites that do),
        or ``group`` is a mapping with a key that is not an instrument at any
        of the sites.
    TypeError
        If ``group`` is not a str, a mapping or None.

    Warns
    -----
    DataFileWarning
        If a data file is not what the reader expects and the read went on without
        all of it (see :doc:`/guides/errors`).
    EmptyResultWarning
        From each site whose files hold no rows in the range.
    DroppedPollutantWarning
        If a site you named has no data for the pollutant in the range, so
        the table leaves it out. ``sites="all"`` does not warn.

    Examples
    --------
    >>> # Get CO2 from multiple sites for January 2024
    >>> obs = uataq.get_network_obs(  # doctest: +SKIP
    ...     sites=["WBB", "SUG", "RPK"], pollutant="CO2", time_range="2024-01"
    ... )

    >>> # Get O3 from mobile sites for a time range
    >>> obs = uataq.get_network_obs(  # doctest: +SKIP
    ...     sites=["TRX01", "TRX02"],
    ...     pollutant="O3",
    ...     time_range=["2024-01-01", "2024-01-31"],
    ... )
    """
    net = Network(sites=sites, pollutant=pollutant, group=group)
    return net.get_obs(time_range=time_range, workers=workers)


def __getattr__(name: str) -> ModuleType:
    """Import ``uataq.gsv`` and ``uataq.sodar`` on first use, to keep ``import uataq`` light."""
    if name in ("gsv", "sodar"):
        return importlib.import_module(f"{__name__}.{name}")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# The public API. Other submodules (filesystem, instruments, sites, pollutants,
# gps, ...) and `Laboratory` stay importable, but uataq may change them freely.
# Site, MobileSite and concentration_columns are documented under their modules.
__all__ = [
    "laboratory",
    "get_site",
    "read_data",
    "get_obs",
    "get_recent_obs",
    "Network",
    "get_network_obs",
    "TimeRange",
    "Site",
    "MobileSite",
    "concentration_columns",
    "errors",
    "gsv",
    "sodar",
]
