"""
Classes for combining and analyzing data across multiple sites.
"""

import logging
import multiprocessing
import warnings
from collections import defaultdict
from collections.abc import Mapping

import geopandas as gpd
import pandas as pd

from uataq import _laboratory, errors, filesystem, sites
from uataq.filesystem.core import _parse_datafile, _report_parse
from uataq.instruments import GroupSelection, Instrument, check_group
from uataq.pollutants import concentration_columns
from uataq.sites import _is_all
from uataq.timerange import _NS, TimeRange, TimeRangeTypes

_logger = logging.getLogger(__name__)

#: Colors for each data level in :meth:`Network.plot_availability`. Levels are
#: ordered, so they share one hue, from light (raw) to dark (final).
LEVEL_COLORS: dict[str, str] = {
    "raw": "#86b6ef",
    "qaqc": "#3987e5",
    "calibrated": "#1c5cab",
    "final": "#0d366b",
}


def _datafile_coverage(
    task: tuple[str, Instrument, str, str, filesystem.DataFile, str, str, TimeRange],
) -> tuple[
    str,
    str,
    pd.PeriodIndex | None,
    str | None,
    list[tuple[type[Warning], str]],
]:
    """
    Find the time bins in which one data file has the pollutant.

    Module-level so :class:`multiprocessing.Pool` can pickle it.

    Parameters
    ----------
    task : tuple
        ``(SID, instrument, group, level, datafile, pollutant, freq, time_range)``.
        ``time_range`` is already clipped to when the instrument was installed.

    Returns
    -------
    tuple
        ``(SID, level, bins, reason, notes)``: the bins holding at least one
        non-null concentration, or None if the file could not be parsed, then
        the last two values of ``filesystem.core._parse_datafile`` (why it
        could not be, and the warnings its parse raised), for the caller to
        report as a read of the file would.
    """
    SID, instrument, group, level, datafile, pollutant, freq, time_range = task
    data, reason, notes = _parse_datafile(datafile)
    if data is None:
        return SID, level, None, reason, notes
    # Stray header rows inside a file parse to NaT; drop them before
    # standardizing, as parse_datafiles does, or unit conversions see text.
    data = data.dropna(subset="Time_UTC")
    data = instrument.standardize_data(group, data)

    # _raw counts: where an instrument is calibrated by hand (TRX01's
    # lgr_ugga_manual_cal) it is the only column with a value, as in get_obs
    columns = concentration_columns(pollutant, data.columns, raw=True)
    values = data[columns].apply(pd.to_numeric, errors="coerce")
    times = data.loc[values.notna().any(axis=1), "Time_UTC"]

    start, end = time_range
    if start is not None:
        times = times[times >= start]
    # An instrument still installed has no end; cap at now so a corrupt
    # timestamp (seen: year ~178 billion) can't become a bin in the far future.
    now = pd.Timestamp.now("UTC").tz_localize(None)
    if future := int((times > now).sum()):
        _logger.warning(f"{datafile}: dropping {future} rows stamped after now")
    end = now if end is None else min(end, now)
    times = times[times <= end]

    return SID, level, pd.DatetimeIndex(times).to_period(freq).unique(), reason, notes


def _coverage_to_segments(SID: str, coverage: dict[str, set[pd.Period]]) -> list[dict]:
    """
    Collapse per-level time bins into runs of the best available level.

    Parameters
    ----------
    SID : str
        The site ID, copied onto every segment.
    coverage : dict[str, set[pd.Period]]
        For each data level, the bins in which it has data.

    Returns
    -------
    list[dict]
        Segments with keys ``SID``, ``level``, ``start``, ``end``. Each bin
        takes the highest level that covers it; consecutive bins sharing a
        level merge into one segment ``[start, end]``, where ``end`` is the
        last instant of the last bin.
    """
    best: dict[pd.Period, str] = {}
    for level, bins in coverage.items():
        for b in bins:
            if b not in best or filesystem.levels[level] > filesystem.levels[best[b]]:
                best[b] = level

    runs: list[list] = []  # [level, first bin, last bin]
    for b in sorted(best, key=lambda b: b.ordinal):
        level = best[b]
        if runs and runs[-1][0] == level and runs[-1][2] + 1 == b:
            runs[-1][2] = b
        else:
            runs.append([level, b, b])

    return [
        {
            "SID": SID,
            "level": level,
            "start": first.start_time,
            "end": (last + 1).start_time - _NS,
        }
        for level, first, last in runs
    ]


class Network:
    """
    Container for combining and analyzing data across multiple sites for a single pollutant.

    This class aggregates measurements from multiple sites (stationary and/or mobile)
    for a single pollutant, handling spatial coordinates appropriately for each site type.

    Attributes
    ----------
    sites : list[str]
        The IDs of the sites the network kept, in the order given: a site that
        does not measure the pollutant is not in the list. A site named twice
        is listed once.
    pollutant : str
        The pollutant to retrieve data for (uppercase).
    site_objects : list[sites.Site]
        The Site or MobileSite object of each site in ``sites``.
    group : str | Mapping[str, str] | None
        The research group to read data from, or None to select each
        instrument's group automatically.

    Notes
    -----
    A network keeps the sites that exist and measure the pollutant, and
    :meth:`get_obs` leaves out those with no data in the range.

    - A site ID may be in any case, and a site named twice (``"WBB"`` and
      ``"wbb"``) is read once.
    - A site that does not exist raises a ``ValueError`` that names it (every
      misspelled ID): a network that dropped it would return fewer sites than
      you asked for and look complete.
    - A site that does not measure the pollutant is dropped without an error.
      ``sites`` lists the ones kept, and a loop over it reaches only those. If
      none is left, the ``ValueError`` names the sites you gave (only their
      number when there are more than ten) and lists the sites in the
      configuration that measure the pollutant, or says that none does.
    - A site with no ``final`` data in the range (such as a horel vehicle in a
      month that is only ``raw``, see :ref:`mobile-raw-only`) is left out
      without an error, and a ``DroppedPollutantWarning`` says which one and
      why. ``sites="all"`` does not warn: most sites are expected to drop out.
      If no site has data, :meth:`get_obs` raises a ``ReaderError`` (see
      :doc:`/guides/errors`).
    """

    def __init__(
        self,
        sites: str | list[str] | tuple[str, ...],
        pollutant: str,
        group: GroupSelection = None,
    ):
        """
        Initialize a Network object.

        Parameters
        ----------
        sites : str | list[str] | tuple[str, ...]
            List of site identifiers to include in the network, or 'all' for
            every configured site (those not measuring the pollutant drop out).
            A single site ID as a string, such as ``"WBB"``, is a network of
            that one site, the same as ``["WBB"]``.
        pollutant : str
            The pollutant to measure. Will be converted to uppercase.
            Examples: 'CO2', 'O3', 'NO2', 'PM2.5', 'BC'
        group : str | Mapping[str, str] | None, optional
            The research group to read data from. A name applies to every
            instrument; a mapping of instrument name to group name sets it per
            instrument. Default None selects each instrument's group
            automatically (see :ref:`input-group`).

        Raises
        ------
        ValueError
            If sites is empty, if a site ID is not in the configuration (the
            message names it, and says where the IDs are listed), or if none
            of the sites given measures the
            specified pollutant. The message names the sites given (their
            number when there are more than ten) and lists the sites in the
            configuration that do measure it. Also if ``group`` is a mapping
            with a key that is not an instrument at any of the sites.
        TypeError
            If ``group`` is not a str, a mapping or None.
        """
        if not sites:
            raise ValueError("sites cannot be empty.")
        check_group(group)
        # A site the caller names that gives no data is warned about; with
        # "all", most sites are expected to drop out
        self._named = not _is_all(sites)
        if not self._named:
            sites = _laboratory.laboratory.sites
        elif isinstance(sites, str):  # one site ID, not a sequence of letters
            sites = [sites]

        # Upper-case, then drop repeats ("WBB" and "wbb" name one site) and keep the order
        given = list(dict.fromkeys(s.upper() for s in sites))
        self.pollutant = pollutant.upper()
        self.group = group

        # Keep the sites that exist and measure the pollutant
        self.site_objects = self._validate_sites(given)
        self.sites = [site.SID for site in self.site_objects]

        if not self.site_objects:
            # Point to the sites in the configuration that do measure it
            measuring = [
                sid
                for sid in _laboratory.laboratory.sites
                if self.pollutant in _laboratory.get_site(sid).pollutants
            ]
            if measuring:
                where = f"Sites that measure it: {', '.join(measuring)}."
            else:
                where = "No site in the configuration measures it."
            # Name the sites given, unless there are too many to read (sites="all")
            if len(given) <= 10:
                names = f"sites given ({', '.join(given)})"
            else:
                names = f"{len(given)} sites given"
            raise ValueError(f"None of the {names} measure {self.pollutant}. {where}")

        if isinstance(group, Mapping):
            # A key may be an instrument at any one of the sites
            known = {n for site in self.site_objects for n in site.instruments.names}
            unknown = [name for name in group if name.lower() not in known]
            if unknown:
                raise ValueError(
                    f"group names {', '.join(repr(name) for name in unknown)}, "
                    f"which {'is' if len(unknown) == 1 else 'are'} not at any "
                    f"site of the network ({', '.join(self.sites)})."
                )

        _logger.info(
            f"Network initialized for {self.pollutant} at {len(self.site_objects)} sites: "
            f"{[site.SID for site in self.site_objects]}"
        )

    def __repr__(self) -> str:
        site_ids = [site.SID for site in self.site_objects]
        return f"Network(sites={site_ids}, pollutant='{self.pollutant}')"

    def __str__(self) -> str:
        site_ids = [site.SID for site in self.site_objects]
        return f"Network: {self.pollutant} at {site_ids}"

    def _validate_sites(self, given: list[str]) -> list[sites.Site]:
        """
        Get the sites that measure the requested pollutant.

        Parameters
        ----------
        given : list[str]
            The site IDs given, in upper case and without repeats.

        Returns
        -------
        list[sites.Site]
            List of Site or MobileSite objects that measure the pollutant.
            Sites that don't measure the pollutant are silently excluded.

        Raises
        ------
        ValueError
            If a site ID is not found in the configuration (raised by
            :meth:`~uataq.Laboratory.get_site`). A misspelled ID raises, since
            a read that drops it would look complete.
        """
        valid_sites = []

        for sid in given:
            site = _laboratory.get_site(sid)

            # Check if site measures the requested pollutant
            if self.pollutant in site.pollutants:
                valid_sites.append(site)
            else:
                _logger.debug(
                    f"Site '{sid}' does not measure pollutant '{self.pollutant}'. "
                    f"Available: {site.pollutants}"
                )

        return valid_sites

    def get_obs(
        self,
        time_range: TimeRange | TimeRangeTypes | None = None,
        workers: int = 1,
    ) -> gpd.GeoDataFrame:
        """
        Get observations for the network across all sites.

        Combines data from all sites into a single GeoDataFrame with spatial coordinates,
        reading each site with :meth:`~uataq.sites.Site.get_obs` (``MobileSite``'s
        for a vehicle), so every row is ``final`` (see :ref:`which-level`). A
        vehicle with no finalized files in the range, such as a horel vehicle in
        a month that is only ``raw``, gives no rows and is left out.
        For stationary sites, coordinates are repeated for each timestamp.
        For mobile sites, coordinates vary with GPS data.

        This method is optimized for the common case of combining data from multiple sites
        for one pollutant at the final data level. For complex custom filtering (e.g., reading
        from multiple instruments at different levels, applying custom QAQC flags), use the
        lower-level Site.read_data() API directly.

        Parameters
        ----------
        time_range : TimeRange | TimeRangeTypes, optional
            The time range to retrieve data for, in UTC (see :ref:`input-time-range`).
            Can be a TimeRange object, string, list, or None (all data).
            Default is None.
        workers : int, optional
            The number of worker processes for parallel data reading. Default is 1; -1 uses every
            available core.

        Returns
        -------
        geopandas.GeoDataFrame
            A GeoDataFrame with the following structure:

            - Index: Time_UTC (datetime)
            - Columns: [pollutant columns], instrument, SID, Latitude_deg,
              Longitude_deg, zagl_m, geometry (mobile sites also carry the GPS
              motion columns)
            - CRS: EPSG:4326

            Pollutant columns are those :func:`~uataq.pollutants.concentration_columns` matches
            with ``raw=True``: e.g. ``CO2d_ppm_cal`` *and* ``CO2d_ppm_raw``.
            Instruments at one site are stacked as rows, labeled by
            ``instrument``.

        Notes
        -----
        Which of ``_cal`` / ``_raw`` holds the usable value is not uniform.
        TRX01's ``lgr_ugga`` is tank-calibrated (``_cal``; ``_raw`` is
        uncalibrated), but ``lgr_ugga_manual_cal`` has ``_cal`` empty and the
        LGR-software calibrated value in ``_raw``. Choose per ``instrument``
        (the months of each: :ref:`mobile-trx01-lgr`).

        Raises
        ------
        ReaderError
            If no data is found for any site. The message gives the reason for
            the first three sites (see :doc:`/guides/errors`).

        Warns
        -----
        DataFileWarning
            If a data file is not what the reader expects and the read went on without
            all of it (see :doc:`/guides/errors`).
        EmptyResultWarning
            From each site whose files hold no rows in the range (see
            :meth:`~uataq.sites.Site.get_obs`).
        DroppedPollutantWarning
            If a site you named has no data for the pollutant in the range, so
            the table leaves it out. It names the site and the reason. A
            network of ``"all"`` does not warn.
        """
        _logger.info(
            f"Reading {self.pollutant} data from {len(self.site_objects)} sites..."
        )

        dataframes = []
        dropped = {}  # SID -> why the site gave no data
        for site in self.site_objects:
            try:
                site_data = self._read_site_data(site, time_range, workers)
                dataframes.append(site_data)
            except errors.ReaderError as e:
                _logger.warning(f"Error reading data from {site.SID}: {e}")
                dropped[site.SID] = str(e)

        if not dataframes:
            reasons = [f"{SID}: {why.rstrip('.')}" for SID, why in dropped.items()]
            more = f"; and {len(reasons) - 3} more" if len(reasons) > 3 else ""
            raise errors.ReaderError(
                f"No data found for {self.pollutant} in any site. "
                + "; ".join(reasons[:3])
                + more
            )

        if self._named:
            for SID, reason in dropped.items():
                warnings.warn(
                    f"No {self.pollutant} data found at {SID} "
                    f"({TimeRange(time_range)}), so the table leaves out {SID}: "
                    f"{reason}",
                    errors.DroppedPollutantWarning,
                    stacklevel=2,
                )

        # Concatenate all site dataframes
        _logger.info("Concatenating data from all sites...")
        combined = pd.concat(dataframes, axis=0, sort=False)

        # Convert to GeoDataFrame
        _logger.info("Creating GeoDataFrame with spatial geometry...")
        gdf = gpd.GeoDataFrame(
            combined,
            geometry=gpd.points_from_xy(
                combined["Longitude_deg"], combined["Latitude_deg"]
            ),
            crs="EPSG:4326",
        )

        return gpd.GeoDataFrame(gdf.sort_index(kind="stable"))

    def _pollutant_instruments(self, site: sites.Site) -> list[Instrument]:
        """Instruments at a site measuring this network's pollutant."""
        # Instruments declare mixed case ("NOx"); the network stores uppercase.
        return [
            instrument
            for instrument in site.instruments
            if self.pollutant in {p.upper() for p in instrument.pollutants}
        ]

    def get_availability(
        self,
        time_range: TimeRange | TimeRangeTypes | None = None,
        freq: str = "D",
        levels: str | list[str] | None = None,
        workers: int = 1,
    ) -> pd.DataFrame:
        """
        Find when each site has data for the pollutant, and at what level.

        Every data file is parsed, so this reflects real measurements rather
        than which files exist: a time bin counts for a level when any row in
        it has a non-null concentration, calibrated or ``_raw`` (see
        :func:`uataq.pollutants.concentration_columns`).
        Each bin is labeled with the highest level that covers it, so a bin
        measured but dropped from final data shows as qaqc.

        Parameters
        ----------
        time_range : TimeRange | TimeRangeTypes, optional
            The time range to check, in UTC (see :ref:`input-time-range`).
            Default is None (all data).
        freq : str, optional
            The size of a time bin, as a pandas period alias: 'h', 'D', 'W',
            'M', ... Default is 'D'.
        levels : str | list[str], optional
            The data levels to check; one level may be given as a string.
            Default is None, every level in :data:`uataq.filesystem.levels`.
            Checking fewer is faster.
        workers : int, optional
            The number of worker processes. Default is 1; -1 uses every available
            core. A whole
            network is thousands of files; use a compute node.

        Returns
        -------
        pandas.DataFrame
            One row per segment, with columns ``SID``, ``level``, ``start`` and
            ``end``. A segment includes both ends, like a time range: ``end`` is
            the last instant of its last bin, so ``[start, end]`` can be passed to
            ``time_range`` as it is. Sites with no data have no rows.

        Notes
        -----
        If the network was built without a group, every group that operates
        an instrument is checked (TRX01 ozone, for instance, is in both the
        lin and horel archives), not only the one ``get_obs`` would read.

        Every data file in the range is opened, so a call is quick for a few
        sites and a short range and slow for everything. For WBB CO2, from one
        process on a compute node (26 October 2026): two years (2024 and 2025)
        at all four levels with daily bins took 146 s, 36 s with
        ``workers=4`` and 8.3 s with ``levels=["final"]`` (the bin size
        hardly matters). The year 2025 alone took 4 s at ``final``, 10 s at
        ``calibrated``, 13 s at ``qaqc`` and 31 s at ``raw``: ``raw`` has far
        more files than the others. With no ``time_range`` the call covers every
        year a site has data: CO2 at all 19 sites that measure it, every year,
        ``final`` only, took 73 s with ``workers=8`` (11 October 2026).
        Use a Slurm job, not a login node.

        Warns
        -----
        DataFileWarning
            For each file that could not be parsed (it is skipped), and for each
            warning a parse raised, as a read of the same files would.
        """
        if isinstance(levels, str):  # one level, not a sequence of letters
            levels = [levels]
        levels = levels or list(filesystem.levels)
        if invalid := set(levels) - set(filesystem.levels):
            raise ValueError(
                f"Invalid level(s) {invalid}. Must be in {list(filesystem.levels)}."
            )
        time_range = TimeRange(time_range)

        # One task per data file, across the whole network, so a single pool
        # stays busy instead of one pool per site.
        tasks = []
        for site in self.site_objects:
            for instrument in self._pollutant_instruments(site):
                if self.group:
                    groups = [instrument.resolve_group(self.group)]
                else:
                    groups = [g for g in instrument.groups if g in filesystem.groups]
                for group in groups:
                    for level in levels:
                        try:
                            clipped = instrument.clip_to_active(time_range)
                            datafiles = instrument._get_datafiles(group, level, clipped)
                        except (errors.ReaderError, ValueError) as e:
                            # This group doesn't keep this level, or has no files
                            # in range.
                            _logger.debug(
                                f"No {level} files for {instrument} in {group}: {e}"
                            )
                            continue
                        tasks.extend(
                            (
                                site.SID,
                                instrument,
                                group,
                                level,
                                datafile,
                                self.pollutant,
                                freq,
                                clipped,
                            )
                            for datafile in datafiles
                        )

        _logger.info(
            f"Checking {len(tasks)} files for {self.pollutant} "
            f"at {len(self.site_objects)} sites..."
        )
        processes = filesystem.worker_count(workers, len(tasks))
        if processes == 1:
            results = [_datafile_coverage(task) for task in tasks]
        else:
            with multiprocessing.Pool(processes) as pool:
                results = pool.map(_datafile_coverage, tasks, chunksize=4)

        coverage: dict[str, dict[str, set[pd.Period]]] = defaultdict(
            lambda: defaultdict(set)
        )
        skipped = 0
        for SID, level, bins, reason, notes in results:
            _report_parse(reason, notes)
            if bins is None:
                skipped += 1
            else:
                coverage[SID][level].update(bins)
        if skipped:
            _logger.warning(f"{skipped} of {len(tasks)} files could not be read.")

        segments = [
            segment
            for site in self.site_objects
            for segment in _coverage_to_segments(site.SID, coverage[site.SID])
        ]
        return pd.DataFrame(
            segments, columns=pd.Index(["SID", "level", "start", "end"])
        )

    def plot_availability(
        self,
        availability: pd.DataFrame | None = None,
        ax=None,
        **kwargs,
    ):
        """
        Plot when each site has data for the pollutant, colored by level.

        Time runs along x and each site gets a row, with a bar wherever it has
        data, shaded light (raw) to dark (final) by :data:`LEVEL_COLORS`.
        Requires matplotlib: ``pip install "uataq[viz]"``.

        Parameters
        ----------
        availability : pandas.DataFrame, optional
            The output of :meth:`get_availability`. If None, it is computed,
            passing ``kwargs`` along. Compute it once and pass it in to restyle
            the plot without re-reading the archive.
        ax : matplotlib.axes.Axes, optional
            Axes to draw on. Default is None, which makes a new figure.
        **kwargs
            Passed to :meth:`get_availability` when ``availability`` is None.

        Returns
        -------
        matplotlib.axes.Axes
            The axes drawn on.
        """
        try:
            import matplotlib.dates as mdates
            import matplotlib.patches as mpatches
            import matplotlib.pyplot as plt
        except ImportError as exc:
            raise ImportError(
                'plot_availability needs matplotlib; install it with `pip install "uataq[viz]"`.'
            ) from exc

        if availability is None:
            availability = self.get_availability(**kwargs)

        # Every site in the network gets a row, top to bottom in network
        # order, so a site with no data shows up as an empty row.
        SIDs = [site.SID for site in self.site_objects]
        if ax is None:
            _, ax = plt.subplots(figsize=(10, 0.35 * len(SIDs) + 1.5))

        height = 0.6
        for row, SID in enumerate(SIDs):
            site_segments = availability[availability["SID"] == SID]
            for level, segments in site_segments.groupby("level"):
                start = mdates.date2num(segments["start"])
                end = mdates.date2num(segments["end"])
                ax.broken_barh(
                    list(zip(start, end - start, strict=True)),
                    (row - height / 2, height),
                    facecolors=LEVEL_COLORS[str(level)],
                    linewidth=0,
                )

        ax.set_yticks(range(len(SIDs)), SIDs)
        ax.set_ylim(len(SIDs) - 0.5, -0.5)  # first site on top
        ax.xaxis_date()
        ax.grid(axis="x", color="0.9", linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(axis="y", length=0)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)

        present = [
            level for level in filesystem.levels if level in set(availability["level"])
        ]
        ax.legend(
            handles=[
                mpatches.Patch(color=LEVEL_COLORS[level], label=level)
                for level in present
            ],
            loc="lower left",
            bbox_to_anchor=(0, 1),
            ncols=len(present) or 1,
            frameon=False,
        )
        ax.set_title(f"{self.pollutant} data availability", loc="left", pad=28)
        return ax

    def _read_site_data(
        self,
        site: sites.Site,
        time_range: TimeRange | TimeRangeTypes | None = None,
        workers: int = 1,
    ) -> pd.DataFrame:
        """
        Read one site's final-level rows with its coordinates and height.

        Parameters
        ----------
        site : sites.Site
            The site object to read data from.
        time_range : TimeRange | TimeRangeTypes | None
            Time range to filter data.
        workers : int
            The number of worker processes. -1 uses every available core.

        Returns
        -------
        pd.DataFrame
            :meth:`~uataq.sites.Site.get_obs` with ``SID``, ``Latitude_deg``,
            ``Longitude_deg`` (from the GPS at a mobile site) and ``zagl_m`` added.

        Raises
        ------
        ReaderError
            If no data is found for the site.
        """
        latitude = site.config.get("latitude")
        longitude = site.config.get("longitude")
        mobile = isinstance(site, sites.MobileSite)
        if not mobile and (latitude is None or longitude is None):
            raise ValueError(
                f"Site {site.SID} is missing latitude or longitude in config"
            )

        group = self.group
        if isinstance(group, Mapping):
            # Site.get_obs rejects the keys that are another site's instruments
            group = {
                name: g for name, g in group.items() if name.lower() in site.instruments
            }
        obs = site.get_obs(
            self.pollutant,
            group=group,
            time_range=time_range,
            workers=workers,
        )

        obs.insert(list(obs.columns).index("instrument") + 1, "SID", site.SID)
        if not mobile:
            obs["Latitude_deg"] = latitude
            obs["Longitude_deg"] = longitude
        obs["zagl_m"] = site.config.get("zagl")
        return obs
