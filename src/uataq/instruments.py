"""
UATAQ instruments as classes.

Each instrument class is a subclass of the `Instrument` abstract base class and
implements methods for reading and parsing data files.

The `Instrument` class provides a common interface for all instrument classes
and defines abstract methods that must be implemented by each subclass.
"""

import datetime as dt
import json
import logging
from abc import ABCMeta
from collections.abc import Iterator, Mapping
from itertools import pairwise
from typing import Any, Literal

import numpy as np
import pandas as pd

from uataq import errors, filesystem, gps
from uataq.timerange import _NS, TimeRange, TimeRangeTypes

#: How a caller picks a research group. It is a name, a per-instrument
#: mapping, or None for automatic selection. See
#: :meth:`Instrument.resolve_group`.
GroupSelection = str | Mapping[str, str] | None

#: A read plan says which group to read each portion of a time range from. See
#: :meth:`Instrument.plan_reads`.
ReadPlan = list[tuple[str, TimeRange]]

_logger = logging.getLogger(__name__)


def check_group(group: object) -> None:
    """
    Check that ``group`` is a valid group selection.

    Raises
    ------
    TypeError
        If ``group`` is not a group name, a mapping of instrument name to group
        name, or None, or a mapping's value is neither a group name nor None.
    """
    if group is None or isinstance(group, str):
        return
    if not isinstance(group, Mapping):
        raise TypeError(
            "group must be a group name such as 'lin', a mapping of instrument "
            f"name to group name, or None, not {group!r}."
        )
    for name, named in group.items():
        if named is not None and not isinstance(named, str):
            raise TypeError(
                f"group must name each instrument's group with a str, but "
                f"group[{name!r}] is {named!r}."
            )


def _in_prose(words: list[str]) -> str:
    """Join words as prose: ``raw``, ``raw and qaqc``, ``raw, qaqc and final``."""
    if not words:
        return "none"
    *head, last = words
    return f"{', '.join(head)} and {last}" if head else last


class Instrument(metaclass=ABCMeta):
    """
    Abstract base class for instrument objects.

    Attributes
    ----------
    model : str
        Model of the instrument.
    pollutants : tuple[str, ...]
        The pollutants the instrument measures; empty for one that measures none.
    SID : str
        Site ID where the instrument is installed.
    name : str
        Name of the instrument.
    groups : list[str]
        Research groups that operate the instrument.
    group_dates : dict[str, TimeRange]
        When each group's archive holds this instrument's data, for the groups
        whose archive covers less than the whole installation (config
        ``group_dates``). A group not listed covers the whole installation.
    loggers : set[str]
        Loggers used by the research groups to record data.
    config : dict
        Configuration settings for the instrument.
    """

    #: Model of the instrument, the key of :data:`catalog` that names its class,
    #: such as ``"lgr_ugga"``. Each subclass sets its own.
    model: str

    #: The pollutants the instrument measures, such as ``("CO2", "CH4")``.
    #: Empty for one that measures none, such as a datalogger or GPS.
    pollutants: tuple[str, ...] = ()

    def __init__(self, SID: str, name: str, loggers: dict, config: dict):
        """
        Initialize the Instrument object.

        Parameters
        ----------
        SID : str
            Site ID where the instrument is installed.
        name : str
            Name of the instrument.
        loggers : dict
            Dictionary of loggers used by different research groups.
        config : dict
            Configuration settings for the instrument.
        """
        self.SID = SID
        self.name = name
        self._loggers = loggers
        self.config = config

        self.groups = list(loggers.keys())
        self.loggers = set(loggers.values())
        self.group_dates = self._parse_group_dates(config.get("group_dates"))

    def _parse_group_dates(
        self, group_dates: dict | None, key: str = "group_dates"
    ) -> dict[str, TimeRange]:
        """
        Parse a config key of windows by group into a TimeRange per group.

        The key is ``group_dates``, or ``es642_column_dates`` for the ES405.
        Each entry is ``group: [start, end]``, a half-open ``[start, end)``
        window. Either end may be null for unbounded (in practice, the
        instrument's installation or removal). Dates are read as exact
        instants, like ``installation_date``/``removal_date``: an end of
        ``"2017-10-28"`` means ``2017-10-28 00:00``, not the end of that day.

        Raises
        ------
        ValueError
            If a group does not operate the instrument, an entry is not a
            ``[start, end]`` pair, or a window ends before it starts.
        """
        windows: dict[str, TimeRange] = {}
        for group, dates in (group_dates or {}).items():
            if group not in self.groups:
                raise ValueError(
                    f"{key} for {self} names '{group}', which does not "
                    f"operate it. Operators: {self.groups}."
                )
            if not isinstance(dates, (list, tuple)) or len(dates) != 2:
                raise ValueError(
                    f"{key}['{group}'] for {self} must be [start, end], got {dates!r}."
                )
            start, end = (pd.to_datetime(d) if d else None for d in dates)
            if start is not None and end is not None and start >= end:
                raise ValueError(
                    f"{key}['{group}'] for {self} ends before it starts: {dates!r}."
                )
            windows[group] = TimeRange(start=start, end=end)
        return windows

    def __str__(self):
        return f"{self.name}@{self.SID}"

    def __repr__(self):
        name = f", name='{self.name}" if self.name != self.model else ""
        config = json.dumps(self.config, indent=4)
        return (
            f"{self.__class__.__name__}({self.SID}"
            f"{name}, loggers={self._loggers}, config={config})"
        )

    def resolve_group(self, group: GroupSelection = None) -> str:
        """
        Pick which research group's data to read this instrument from.

        Parameters
        ----------
        group : str | Mapping[str, str] | None
            A group name, used as given; a mapping of instrument name to group
            name, from which this instrument's entry is used (instruments the
            mapping does not name fall back to automatic selection); or None to
            select automatically.

        Returns
        -------
        str
            The group name.

        Raises
        ------
        InvalidGroupError
            If ``group`` names a group that is not registered, or no
            registered groupspace operates this instrument.
        TypeError
            If ``group`` is not a str, a mapping or None.

        Notes
        -----
        Automatic selection reads the configured operators of *this*
        instrument: the default group when it is one of them, otherwise the
        sole operator, otherwise the first configured. It is a configuration
        lookup, not a search of the archive -- it does not check whether that
        group actually holds data for a given time range, and it ignores
        ``group_dates``. :meth:`plan_reads` is the time-aware version that
        :meth:`uataq.sites.Site.read_data` uses.
        """
        group = self._named_group(group)
        if group is not None:
            return filesystem.get_group(group)

        candidates = self._preferred_groups()
        selected = candidates[0]
        if selected == filesystem.DEFAULT_GROUP:
            return selected
        if len(candidates) > 1:
            _logger.info(
                f"{self} is operated by {candidates} and not by the default "
                f"group '{filesystem.DEFAULT_GROUP}'; reading from '{selected}'."
            )
        else:
            _logger.debug(f"{self} is operated by '{selected}'; reading from it.")
        return selected

    def _named_group(self, group: GroupSelection) -> str | None:
        """Return the group the caller named for this instrument, or None for auto."""
        check_group(group)
        if isinstance(group, Mapping):
            # Keys in any case, as instrument names are taken everywhere
            group = {k.lower(): g for k, g in group.items()}.get(self.name)
        return group if isinstance(group, str) else None

    def _preferred_groups(self) -> list[str]:
        """
        Return the registered groups that operate this instrument.

        Most preferred first: the default group, then the configured order.

        Raises
        ------
        InvalidGroupError
            If no registered groupspace operates this instrument.
        """
        candidates = [g for g in self.groups if g in filesystem.groups]
        if not candidates:
            raise errors.InvalidGroupError(
                f"No registered groupspace operates {self}. "
                f"Configured: {self.groups or 'none'}."
            )
        if filesystem.DEFAULT_GROUP in candidates:
            candidates.remove(filesystem.DEFAULT_GROUP)
            candidates.insert(0, filesystem.DEFAULT_GROUP)
        return candidates

    def plan_reads(
        self,
        group: GroupSelection = None,
        time_range: TimeRange | TimeRangeTypes = None,
    ) -> ReadPlan:
        """
        Plan which group to read each part of a time range from.

        Parameters
        ----------
        group : str | Mapping[str, str] | None
            As for :meth:`resolve_group`. A name, or a mapping entry naming
            this instrument, reads the whole range from that group.
        time_range : TimeRange | TimeRangeTypes
            The requested time range. Default None is the whole installation.

        Returns
        -------
        list[tuple[str, TimeRange]]
            ``(group, portion)`` pairs in time order. Each portion includes
            its end, as every time range does; one ends the instant before
            the next starts, so no two share a sample. They lie within the
            requested range clipped to :attr:`active_range`. Usually a single
            pair.

        Raises
        ------
        InactiveInstrumentError
            If the requested range misses the installation entirely.
        InvalidGroupError
            If ``group`` names a group that is not registered, or no
            registered groupspace operates this instrument.
        ReaderError
            If no group's archive covers any of the requested range.

        Notes
        -----
        With no group named, a range that crosses a ``group_dates`` boundary
        is split there. Each portion goes to the most preferred group whose
        window covers it -- the default group, then the configured order, as
        in :meth:`resolve_group` -- and portions no group covers are skipped.
        An instrument without ``group_dates`` gets
        ``[(resolve_group(group), clipped range)]``, as before.
        """
        named = self._named_group(group)
        candidates = None if named is not None else self._preferred_groups()
        time_range = self.clip_to_active(time_range)
        if candidates is None or not self.group_dates:
            return [(self.resolve_group(group), time_range)]

        windows = {g: self.group_dates.get(g, TimeRange()) for g in candidates}
        # The windows are half-open, [start, end), and the range includes its
        # end: work half-open, ending the range one step after its end
        start, last = time_range
        end = None if last is None else pd.Timestamp(last) + _NS
        # Cut the range at every window edge that falls inside it
        cuts = sorted(
            {
                edge
                for window in windows.values()
                for edge in window
                if edge is not None
                and (start is None or edge > start)
                and (end is None or edge < end)
            }
        )

        pieces = []  # (group, lo, hi), half-open
        for lo, hi in pairwise([start, *cuts, end]):
            if lo is not None and hi is not None and lo >= hi:
                continue
            chosen = next((g for g in candidates if _covers(windows[g], lo, hi)), None)
            if chosen is None:
                _logger.debug(
                    f"No group's archive covers {self} from {lo} to {hi}; "
                    f"skipping that portion."
                )
                continue
            if pieces and pieces[-1][0] == chosen and pieces[-1][2] == lo:
                # Adjoins the previous portion from the same group: extend it
                pieces[-1] = (chosen, pieces[-1][1], hi)
            else:
                pieces.append((chosen, lo, hi))
        # Each portion ends the instant before the next begins
        plan: ReadPlan = [
            (g, TimeRange(start=lo, end=None if hi is None else hi - _NS))
            for g, lo, hi in pieces
        ]

        if not plan:
            raise errors.ReaderError(
                f"No group's archive covers {self} for {time_range} "
                f"(group_dates: {self.group_dates})."
            )
        if len(plan) > 1:
            _logger.info(
                f"Reading {self} from "
                + ", ".join(f"{g} for {portion}" for g, portion in plan)
                + "."
            )
        return plan

    def _get_groupspace(self, group: str) -> filesystem.GroupSpace:
        """
        Get the groupspace object for the given group.

        Parameters
        ----------
        group : str
            The research group whose groupspace to retrieve.

        Returns
        -------
        GroupSpace
            The groupspace object.
        """
        filesystem.get_group(group)
        if group not in self.groups:
            raise errors.InvalidGroupError(f"{group} group invalid for {self}")
        return filesystem.groups[group]

    def get_highest_level(self, group: str) -> str:
        """
        Get the highest data level for the instrument.

        Parameters
        ----------
        group : str
            The research group whose data to retrieve.

        Returns
        -------
        str
            The highest data level.
        """
        _logger.info("No level specified. Determining highest level...")
        groupspace = self._get_groupspace(group)
        return groupspace.get_highest_level(self.SID, self.name)

    def _check_level(self, group: str, level: str) -> None:
        """
        Raise ReaderError, naming the levels it has, if the group keeps no ``level`` for this instrument.

        Not every instrument has every level: the lin archive keeps no
        ``calibrated`` folder for an instrument the pipeline does not
        calibrate, and horel has no ``calibrated`` at all.
        """
        have = self._get_groupspace(group).get_levels(self.SID, self.name)
        if level not in have:
            raise errors.ReaderError(
                f"{self} has no {level} level (it has {_in_prose(have)})."
            )

    def get_datafiles(
        self,
        group: str,
        level: str,
        time_range: TimeRange | TimeRangeTypes,
        file_pattern: str | None = None,
        **kwargs: Any,
    ) -> list[filesystem.DataFile]:
        """
        Get data files for the given level and time range from the groupspace.

        Parameters
        ----------
        group : str
            The research group whose data to retrieve.
        level : str
            The level of the data to retrieve.
        time_range : TimeRange | TimeRangeTypes
            The time range of the data to retrieve, clipped to
            :attr:`active_range` first (:meth:`clip_to_active`).
        file_pattern : str
            A string pattern to filter the file paths.
        **kwargs
            Options of one model's files: :class:`GPS` takes ``sentence``.

        Returns
        -------
        list[DataFile]
            A list of data files.

        Raises
        ------
        InactiveInstrumentError
            If the time range misses the installation (checked before the level).
        ReaderError
            If the group has no such level for the instrument (the message
            says which levels it has), or no file is in the time range.
        """
        return self._get_datafiles(
            group, level, self.clip_to_active(time_range), file_pattern, **kwargs
        )

    def _get_datafiles(
        self,
        group: str,
        level: str,
        time_range: TimeRange,
        file_pattern: str | None = None,
    ) -> list[filesystem.DataFile]:
        """Get the files for a range already clipped to the installation; models override this."""
        self._check_level(group, level)
        groupspace = self._get_groupspace(group)
        logger = self._loggers[group]
        return groupspace.get_datafiles(
            self.SID, self.name, level, logger, time_range, file_pattern
        )

    @property
    def active_range(self) -> TimeRange:
        """
        When this instrument was installed at the site and when it was removed.

        An instrument still installed has no end. Built from the site
        configuration's ``installation_date`` / ``removal_date``. Unlike a
        requested time range this window is half-open: the end is the
        removal instant, which belongs to the replacement, not to this
        instrument (:meth:`clip_to_active`).
        """
        removal_date = self.config.get("removal_date")
        return TimeRange(
            start=pd.to_datetime(self.config["installation_date"]),
            end=pd.to_datetime(removal_date) if removal_date else None,
        )

    def clip_to_active(self, time_range: TimeRange | TimeRangeTypes) -> TimeRange:
        """
        Narrow a requested time range to when this instrument was installed.

        Parameters
        ----------
        time_range : TimeRange | TimeRangeTypes
            The requested time range.

        Returns
        -------
        TimeRange
            The requested range intersected with :attr:`active_range`. Never
            wider than what was asked for. A range reaching the removal date
            ends one nanosecond before it, the last instant installed.

        Raises
        ------
        InactiveInstrumentError
            If the requested range does not overlap the active range at all.
            The request includes its end and the active range excludes its
            removal date, so a range starting at the removal date misses it,
            while one ending at the installation date holds that instant.

        Notes
        -----
        Without this, a request that reaches past a swap reads the replacement
        instrument's files as though they were this one's: research groups
        reuse a file name across an instrument change (the horel group calls
        both MetOne models ``esampler``), so the file name cannot distinguish
        them, but the installation and removal dates can.
        """
        time_range = TimeRange(time_range)
        start, end = time_range
        active_start, active_end = self.active_range

        # The request [start, end] includes its end; the installation
        # [active_start, active_end) excludes its removal instant, which
        # belongs to the replacement. A request starting at removal misses the
        # installation and must not clip to an empty range (#37).
        if (end is not None and active_start is not None and end < active_start) or (
            start is not None and active_end is not None and start >= active_end
        ):
            raise errors.InactiveInstrumentError(self, self.active_range)

        last = None if active_end is None else pd.Timestamp(active_end) - _NS
        clipped = TimeRange(
            start=max(start, active_start)
            if start and active_start
            else (start or active_start),
            end=min(end, last) if end and last else (end or last),
        )
        if (clipped.start, clipped.end) != (start, end):
            _logger.debug(
                f"Clipped {time_range} to {clipped} -- when {self} was installed."
            )
        return clipped

    def standardize_data(self, group: str, data: pd.DataFrame) -> pd.DataFrame:
        """
        Standardize the data across research groups.

        Rename columns, convert units, map values, etc. as needed.

        Parameters
        ----------
        group : str
            The research group whose data to standardize.
        data : pandas.DataFrame
            The data to standardize.

        Returns
        -------
        pandas.DataFrame
            The standardized data.
        """
        groupspace = self._get_groupspace(group)
        return groupspace.standardize_data(self.model, data)

    def read_data(
        self,
        group: str,
        level: str | None = None,
        time_range: TimeRange | TimeRangeTypes = None,
        workers: int = 1,
        file_pattern: str | None = None,
    ) -> pd.DataFrame:
        """
        Read and parse data files for the given level and time range.

        Uses multiple processes if specified.

        Parameters
        ----------
        group : str
            The research group whose data to read.
        level : str
            The level of the data to read.
        time_range : TimeRange | TimeRangeTypes
            The time range to read data. Default is None which reads all available data.
        workers : int
            The number of worker processes. 1 reads in this process; -1 uses every
            available core.
        file_pattern : str
            A string pattern to filter the file paths.

        Returns
        -------
        pandas.DataFrame
            A concatenated DataFrame containing the parsed data from files.

        Raises
        ------
        ValueError
            If ``level`` is not one of the data levels in
            :data:`uataq.filesystem.levels`.
        ReaderError
            If the group has no such level for the instrument (the message
            says which levels it has), or no file is in the time range.
        """
        return self._read_data(group, level, time_range, workers, file_pattern)

    def _read_data(
        self,
        group: str,
        level: str | None,
        time_range: TimeRange | TimeRangeTypes,
        workers: int,
        file_pattern: str | None,
        **get_datafiles_kwargs: Any,
    ) -> pd.DataFrame:
        """Read and parse the files; the options go on to ``_get_datafiles``."""
        _logger.info(f"Reading data for {self} from the {group} groupspace...")

        # Format level & time_range
        level = level.lower() if level else self.get_highest_level(group)
        if level not in filesystem.levels:
            raise ValueError(
                f"Invalid data level '{level}'. Must be one of {filesystem.levels}."
            )
        # Clip once, and use the clipped range for both file selection and the
        # row slice, so data logged after a swap cannot be read as this
        # instrument's (see clip_to_active).
        time_range = self.clip_to_active(time_range)

        _logger.info(f"Getting {level} files...")
        datafiles = self._get_datafiles(
            group, level, time_range, file_pattern, **get_datafiles_kwargs
        )
        data = filesystem.parse_datafiles(datafiles, time_range, workers)
        _logger.info("Mapping columns to UATAQ names...")
        data = self.standardize_data(group, data)
        _logger.info("done.")
        return data


def _covers(window: TimeRange, start, end) -> bool:
    """Whether ``window`` covers ``[start, end)``. A None end is unbounded."""
    window_start, window_end = window
    starts_in = window_start is None or (start is not None and window_start <= start)
    ends_in = window_end is None or (end is not None and end <= window_end)
    return starts_in and ends_in


def _by_level(
    instrument: Instrument, group: str, portion: TimeRange, level: str | None
) -> list[tuple[str | None, TimeRange]]:
    """
    Split a portion where a read with no level must change level.

    A group may keep only raw data early in an installation (horel's pilot
    phase). With no level, the part of the portion in that period is read at
    ``raw`` and the rest at the highest level, which a site-wide choice would
    drop. With a level, the portion is returned as it is.
    """
    if level:
        return [(level, portion)]
    raw_end = instrument._get_groupspace(group).raw_only_until(instrument.SID)
    if raw_end is None:
        return [(None, portion)]
    start, end = portion
    if start is not None and start > raw_end:
        return [(None, portion)]
    steps: list[tuple[str | None, TimeRange]] = [
        (
            "raw",
            TimeRange(start=start, end=raw_end if end is None else min(end, raw_end)),
        )
    ]
    if end is None or end > raw_end:
        steps.append((None, TimeRange(start=raw_end + _NS, end=end)))
    return steps


def _read_plan(
    instrument: Instrument,
    plan: ReadPlan,
    level: str | None,
    workers: int,
    file_pattern: str | None,
) -> pd.DataFrame:
    """
    Read each ``(group, portion)`` of a plan and concatenate them in time.

    A portion that raises ReaderError is logged and skipped, so the others
    are still returned.

    Raises
    ------
    ReaderError
        If every portion fails. A single-portion plan re-raises its own error.
    """
    steps = [
        (group, step_level, step)
        for group, portion in plan
        for step_level, step in _by_level(instrument, group, portion, level)
    ]
    if len(steps) == 1:
        group, step_level, step = steps[0]
        return instrument.read_data(group, step_level, step, workers, file_pattern)

    frames = []
    failures = []
    for group, step_level, step in steps:
        try:
            frames.append(
                instrument.read_data(group, step_level, step, workers, file_pattern)
            )
        except errors.ReaderError as e:
            _logger.warning(f"No {instrument} data from {group} for {step}: {e}")
            failures.append(f"{group} ({step}): {e}")
    if not frames:
        raise errors.ReaderError(
            f"No {instrument} data from any group: " + "; ".join(failures)
        )
    if len(frames) == 1:
        return frames[0]
    return pd.concat(frames).sort_index(kind="stable")


def _split_by_plan(frame: pd.DataFrame, plan: ReadPlan) -> list[pd.DataFrame]:
    """
    Cut an instrument's frame back into the rows each portion of its plan read.

    Returns one frame per ``(group, portion)`` of ``plan``, in the same order.
    Reads slice rows to their portion, so a row belongs to the last portion
    starting at or before it; cutting at the starts alone keeps every row.
    """
    if len(plan) == 1:
        return [frame]
    times = pd.DatetimeIndex(frame.index)
    pieces = []
    for i, (_, portion) in enumerate(plan):
        keep = np.ones(len(frame), dtype=bool)
        if i > 0 and portion.start is not None:
            keep &= times >= pd.Timestamp(portion.start)
        next_start = plan[i + 1][1].start if i + 1 < len(plan) else None
        if next_start is not None:
            keep &= times < pd.Timestamp(next_start)
        pieces.append(frame[keep])
    return pieces


def _span(portions: list[TimeRange]) -> TimeRange:
    """Return the smallest range covering every portion; a None bound is unbounded."""
    starts = [p.start for p in portions if p.start is not None]
    ends = [p.end for p in portions if p.end is not None]
    start = min(starts) if len(starts) == len(portions) else None
    end = max(ends) if len(ends) == len(portions) else None
    return TimeRange(start=start, end=end)


def _widen(span: TimeRange, margin: dt.timedelta) -> TimeRange:
    """Return ``span`` reaching ``margin`` further on each bounded side."""
    start = None if span.start is None else span.start - margin
    end = None if span.end is None else span.end + margin
    return TimeRange(start=start, end=end)


def configure_instrument(
    SID: str, name: str, config: dict, loggers: dict | None = None
) -> Instrument:
    """
    Configure an instrument object based on the given configuration settings.

    Parameters
    ----------
    SID : str
        Site ID where the instrument is installed.
    name : str
        Name of the instrument.
    config : dict
        Configuration settings for the instrument.
    loggers : dict, optional
        Dictionary of loggers used by different research groups.

    Returns
    -------
    Instrument
        An instrument object configured with the given settings.

    Raises
    ------
    ValueError
        If the instrument model is not found in the catalog.
    ValueError
        If no loggers are found for the instrument at the site.
    """
    model = config.get("model", name)

    loggers = config.get("loggers") or loggers
    if not loggers:
        raise ValueError(f"No loggers found for instrument {name} at site {SID}.")

    InstrumentClass = catalog.get(model)
    if not InstrumentClass:
        raise ValueError(f"Model '{model}' not found in the instrument catalog.")

    return InstrumentClass(SID, name, loggers, config)


class InstrumentEnsemble:
    """
    Container for an ensemble of instruments at a site.

    Attributes
    ----------
    SID : str
        Site ID of the ensemble.
    names : list[str]
        List of instrument names in the ensemble.
    loggers : set[str]
        Set of loggers used by the research groups.
    groups : set[str]
        Set of research groups that operate the instruments.
    pollutants : set[str]
        Set of pollutants measured by the instruments.
    """

    def __init__(self, SID: str, configs: dict, loggers: dict | None = None):
        """
        Initialize the InstrumentEnsemble object.

        Parameters
        ----------
        SID : str
            Site ID of the ensemble.
        configs : dict[str, dict]
            Dictionary of configuration settings for each instrument, keyed
            by instrument name.
        loggers : dict[str, str], optional
            Dictionary of loggers used by different research groups, keyed
            by group name.
        """
        self.SID = SID
        self._loggers = loggers

        # Configure instruments
        self._instruments = {
            name: configure_instrument(SID, name, config, loggers)
            for name, config in configs.items()
        }

        # Gather ensemble attributes
        self.loggers = set()
        self.groups = set()
        self.pollutants = set()
        for instrument in self._instruments.values():
            self.loggers.update(instrument.loggers)
            self.groups.update(instrument.groups)

            self.pollutants.update(p.upper() for p in instrument.pollutants)

    @property
    def names(self) -> list[str]:
        """The names of the instruments in the ensemble."""
        return list(self._instruments)

    def __repr__(self):
        configs = json.dumps(
            {n: i.config for n, i in self._instruments.items()}, indent=4
        )
        loggers = f", loggers={self._loggers}" if self._loggers else ""
        return f'InstrumentEnsemble("{self.SID}", configs={configs}{loggers})'

    def __str__(self):
        return f"InstrumentEnsemble({self.SID}, instruments={self.names})"

    def __getattr__(self, name: str) -> Instrument:
        # AttributeError, not KeyError, for hasattr, copy and pickle (#210);
        # through __dict__, as copy calls this before __init__ has run
        instruments = self.__dict__.get("_instruments", {})
        if name in instruments:
            return instruments[name]
        raise AttributeError(f"InstrumentEnsemble has no instrument {name!r}")

    def __getitem__(self, name: str) -> Instrument:
        return self._instruments[name]

    def __contains__(self, name: str) -> bool:
        return name in self._instruments

    def __iter__(self) -> Iterator[Instrument]:
        return iter(self._instruments.values())


class BB_205(Instrument):
    """2B Technologies Model 205 ozone monitor (UV absorption)."""

    model = "2b_205"
    pollutants = ("O3",)


class BB_405(Instrument):
    """2B Technologies Model 405 nm NO/NO2/NOx monitor."""

    model = "2b_405"
    pollutants = ("NO", "NO2", "NOx")


class CR1000(Instrument):
    """
    Campbell Scientific CR1000 datalogger.

    Not a sensor itself: it records housekeeping such as battery voltage and
    enclosure temperature.
    """

    model = "cr1000"


class GPS(Instrument):
    """
    GPS receiver providing position, and speed and course where logged.

    Recorded speed is given as ``Speed_m_s`` (lin's NMEA knots are converted;
    horel logs m/s). Receivers logging
    only ``GPGGA`` sentences record neither speed nor course; both are then
    estimated from the positions (:func:`uataq.gps.estimate_speed_course`) and
    flagged in ``Speed_Estimated`` / ``Course_Estimated``.
    """

    model = "gps"

    def _get_datafiles(
        self,
        group: str,
        level: str,
        time_range: TimeRange,
        file_pattern: str | None = None,
        sentence: Literal["gpgga", "gprmc"] = "gpgga",
    ) -> list[filesystem.DataFile]:
        """
        Get data files, taking the lin group's raw files of one NMEA sentence.

        As :meth:`Instrument.get_datafiles`, which clips the range and calls
        this. For lin's raw level the files are those of ``sentence``, and
        ``file_pattern`` narrows them; elsewhere ``sentence`` is ignored.

        Parameters
        ----------
        group : str
            The research group whose data to retrieve.
        level : str
            The level of the data to retrieve.
        time_range : TimeRange
            The time range of the data to retrieve, already clipped.
        file_pattern : str
            A string pattern to filter the file paths.
        sentence : {'gpgga', 'gprmc'}
            The NMEA sentence of lin's raw files.

        Returns
        -------
        list[DataFile]
            A list of data files.

        Raises
        ------
        ValueError
            If ``sentence`` is not ``'gpgga'`` or ``'gprmc'``.
        ReaderError
            If no file is in the time range, or none matches ``file_pattern``.
        """
        if sentence not in ("gpgga", "gprmc"):
            raise ValueError(f"sentence must be 'gpgga' or 'gprmc', not {sentence!r}.")
        if group != "lin" or level != "raw":
            return super()._get_datafiles(group, level, time_range, file_pattern)
        # The groupspace's file_pattern slot picks the sentence; ours narrows after.
        datafiles = super()._get_datafiles(group, level, time_range, sentence)
        if file_pattern:
            datafiles = [f for f in datafiles if file_pattern in f.path]
            if not datafiles:
                raise errors.ReaderError(
                    f"No {sentence} files match the pattern {file_pattern!r}."
                )
        return datafiles

    def read_data(
        self,
        group: str,
        level: str | None = None,
        time_range: TimeRange | TimeRangeTypes = None,
        workers: int = 1,
        file_pattern: str | None = None,
        estimate_motion: bool = True,
        sentence: Literal["gpgga", "gprmc"] = "gpgga",
    ) -> pd.DataFrame:
        """
        Read GPS data, with speed in m/s and course in degrees.

        Extends :meth:`Instrument.read_data`. Recorded speed is
        ``Speed_m_s`` (lin's files hold NMEA knots, converted here; horel's
        are already m/s), and course is ``Course_deg``; both are float64,
        whatever type the files give, with a value that is not a number read
        as NaN.

        horel data is indexed by the CR1000 logger's clock, which runs ahead
        of GPS time by a drifting 1-20 s. Where the receiver's time of day was
        logged (``Instrument_Time``, horel's raw ``GTIM``), the true time of
        each fix is added as ``GPS_Time_UTC``. lin's ``Time_UTC`` is already
        GPS time.

        Receivers logging only ``GPGGA`` sentences record neither, in which
        case both are estimated from the positions (see
        :func:`uataq.gps.estimate_speed_course`) and the boolean columns
        ``Speed_Estimated`` / ``Course_Estimated`` mark every value that came
        from positions rather than from the receiver. Recorded values are
        never overwritten.

        Parameters
        ----------
        estimate_motion : bool
            Fill missing speed and course from the positions. Default True.
            Only reachable through the instrument object --
            :func:`uataq.read_data` does not forward it.
        sentence : {'gpgga', 'gprmc'}
            The NMEA sentence files of the lin group's raw GPS: ``gpgga``
            (position, altitude, fix quality; the default) or ``gprmc`` (date,
            status, speed, course). ``file_pattern`` then narrows that
            sentence's files. Other groups and levels ignore it. Only
            reachable through the instrument object, like ``estimate_motion``.

        See Also
        --------
        Instrument.read_data : Describes the other parameters.
        """
        # Read GPS data
        data = self._read_data(
            group, level, time_range, workers, file_pattern, sentence=sentence
        )

        for col in ("Speed_kt", "Speed_m_s", "Course_deg"):
            if col in data.columns:
                # An all-NA column can come back as strings (the GPGGA-only
                # years), and the horel CR1000 logger reads float32
                coerced = pd.to_numeric(data[col].astype(object), errors="coerce")
                data[col] = np.asarray(coerced, dtype=float)

        if "Speed_kt" in data.columns:
            # convert knots to m/s
            data["Speed_kt"] = data.Speed_kt * 0.514444
            data = data.rename(columns={"Speed_kt": "Speed_m_s"})

        if group == "horel" and "Instrument_Time" in data.columns:
            # horel's Time_UTC is the CR1000 logger's clock, which runs ahead
            # of GPS time by a drifting 1-20 s; the receiver's own time of day
            # (GTIM) gives the true time of each fix
            gps_time = gps.gps_time_from_time_of_day(
                data.index, data["Instrument_Time"]
            )
            if "Latitude_deg" in data.columns:
                # Without a fix the receiver's clock is stale (it counts from
                # near midnight while the logger reads mid-afternoon)
                lat = np.asarray(
                    pd.to_numeric(data["Latitude_deg"], errors="coerce"), dtype=float
                )
                gps_time = gps_time.where(~np.isnan(lat))
            data["GPS_Time_UTC"] = gps_time.to_numpy()

        if estimate_motion:
            data = self.estimate_motion(data)

        return data

    @staticmethod
    def estimate_motion(data: pd.DataFrame) -> pd.DataFrame:
        """
        Fill missing ``Speed_m_s`` / ``Course_deg`` from the positions.

        Both columns, where present, must be float64, as
        :meth:`GPS.read_data` returns them.

        Adds ``Speed_Estimated`` and ``Course_Estimated``, which are True
        exactly where the value was derived from positions rather than
        recorded by the receiver. Returns ``data`` unchanged if it has no
        positions or no DatetimeIndex to difference against.
        """
        if not {"Latitude_deg", "Longitude_deg"}.issubset(data.columns) or not (
            isinstance(data.index, pd.DatetimeIndex) and len(data)
        ):
            return data

        estimated = gps.estimate_speed_course(
            data.Latitude_deg,
            data.Longitude_deg,
            time=data.index,
        )
        for col in ("Speed_m_s", "Course_deg"):
            if col not in data.columns:
                data[col] = np.nan
            # Positions only fill gaps; a recorded value always wins.
            missing = data[col].isna().to_numpy()
            values = estimated[col].to_numpy()
            data.loc[missing, col] = values[missing]
            data[f"{col.split('_')[0]}_Estimated"] = missing & ~np.isnan(values)
        return data


class LGR_NO2(Instrument):
    """Los Gatos Research NO2 analyzer (cavity-enhanced absorption)."""

    model = "lgr_no2"
    pollutants = ("NO2",)


class LGR_UGGA(Instrument):
    """
    Los Gatos Research Ultraportable Greenhouse Gas Analyzer.

    Measures CO2 and CH4 by off-axis ICOS.
    """

    model = "lgr_ugga"
    pollutants = ("CO2", "CH4")


class Licor_6262(Instrument):
    """LI-COR LI-6262 infrared CO2/H2O gas analyzer."""

    model = "licor_6262"
    pollutants = ("CO2",)


class Licor_7000(Licor_6262):
    """
    LI-COR LI-7000 infrared CO2/H2O gas analyzer.

    Parsed like the LI-6262.
    """

    model = "licor_7000"


class Magee_AE33(Instrument):
    """Magee Scientific AE33 aethalometer, measuring black carbon."""

    model = "magee_ae33"
    pollutants = ("BC",)


class Met(Instrument):
    """
    Temperature, humidity and pressure sensors logged by air-trend.

    Not a pollutant sensor: like :class:`CR1000`, ``get_obs`` never reads it,
    ``read_data`` does. Only TRX02 has one, from 2016 to 2017 (lin group). Its
    columns keep the lin pipeline's names: the instrument case's
    ``Case_T_C``, ``Case_T2_C``, ``Case_RH_pct`` and ``Case_P_hPa``, the
    outside air's ``Ambient_T_C`` and ``Ambient_RH_pct``, and ``Box_T_C``.
    """

    model = "met"


class MetOne_ES405(Instrument):
    """
    Met One E-Sampler ES-405, reporting PM1, PM2.5, PM4 and PM10.

    Replaced the ES-642 at several sites. The horel group names both models
    ``esampler`` on disk, so only the configured installation and removal
    dates separate them -- see :meth:`Instrument.clip_to_active`.

    Horel's qaqc and final files of BUS01 and BUS02 name this instrument's
    values with the ES-642's column names for a few months after the swap. The
    configuration's ``es642_column_dates`` says when, and the files take those
    columns as this instrument's inside that window only.

    Attributes
    ----------
    es642_column_dates : dict[str, TimeRange]
        When each group's files give this instrument's values under the
        ES-642's column names (config ``es642_column_dates``). A group not
        listed never does.
    """

    model = "metone_es405"
    pollutants = ("PM1", "PM2.5", "PM4", "PM10")

    def __init__(self, SID: str, name: str, loggers: dict, config: dict):
        """
        Initialize the ES-405, reading the configuration's ``es642_column_dates``.

        Parameters
        ----------
        SID : str
            Site ID where the instrument is installed.
        name : str
            Name of the instrument.
        loggers : dict
            Dictionary of loggers used by different research groups.
        config : dict
            Configuration settings for the instrument.
        """
        super().__init__(SID, name, loggers, config)
        self.es642_column_dates = self._parse_group_dates(
            config.get("es642_column_dates"), "es642_column_dates"
        )

    def _get_datafiles(
        self,
        group: str,
        level: str,
        time_range: TimeRange,
        file_pattern: str | None = None,
    ) -> list[filesystem.DataFile]:
        """
        Get data files for the given level and time range from the groupspace.

        As :meth:`Instrument.get_datafiles`, which clips the range and calls
        this, and each file is told the group's ``es642_column_dates``, so
        that it takes its ES-642-named columns as this instrument's inside
        that window and ignores them outside it.

        Parameters
        ----------
        group : str
            The research group whose data to retrieve.
        level : str
            The level of the data to retrieve.
        time_range : TimeRange
            The time range of the data to retrieve, already clipped.
        file_pattern : str
            A string pattern to filter the file paths.

        Returns
        -------
        list[DataFile]
            A list of data files.
        """
        datafiles = super()._get_datafiles(group, level, time_range, file_pattern)
        window = self.es642_column_dates.get(group)
        for datafile in datafiles:
            # pyrefly: ignore[missing-attribute]
            datafile.es642_column_dates = window
        return datafiles


class MetOne_ES642(Instrument):
    """
    Met One E-Sampler ES-642, reporting PM2.5 only.

    Superseded by the ES-405 at several sites; see :class:`MetOne_ES405`.
    """

    model = "metone_es642"
    pollutants = ("PM2.5",)


class Teledyne_T200(Instrument):
    """Teledyne API T200 chemiluminescence NO/NO2/NOx analyzer."""

    model = "teledyne_t200"
    pollutants = ("NO", "NO2", "NOx")


class Teledyne_T300(Instrument):
    """Teledyne API T300 gas-filter-correlation CO analyzer."""

    model = "teledyne_t300"
    pollutants = ("CO",)


class Teledyne_T400(Instrument):
    """Teledyne API T400 UV-absorption ozone analyzer."""

    model = "teledyne_t400"
    pollutants = ("O3",)


class Teledyne_T500u(Instrument):
    """Teledyne API T500U CAPS NO2 analyzer."""

    model = "teledyne_t500u"
    pollutants = ("NO2",)


class Teom_1400ab(Instrument):
    """
    Thermo/R&P TEOM 1400ab tapered-element oscillating microbalance.

    Measures PM2.5 mass.
    """

    model = "teom_1400ab"
    pollutants = ("PM2.5",)


#: Instrument catalog: each instrument class in this module, keyed by its ``model``.
catalog: dict[str, type[Instrument]] = {
    cls.model: cls
    for cls in list(globals().values())
    if isinstance(cls, type) and issubclass(cls, Instrument) and cls is not Instrument
}
