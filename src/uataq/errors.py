"""
Custom exceptions and warnings for UATAQ.
"""


def _when(time) -> str:
    """Write a time as a date, with the time of day only when it has one."""
    if (time.hour, time.minute, time.second, time.microsecond) == (0, 0, 0, 0):
        return f"{time:%Y-%m-%d}"
    return f"{time:%Y-%m-%d %H:%M:%S}"


class DataFileInitializationError(Exception):
    """
    Raised when a data file cannot be set up.

    Its header or file name, for example, does not carry the metadata the
    reader needs.
    """


class ParserError(Exception):
    """
    Raised when a data file's contents cannot be parsed.

    :func:`uataq.gsv.get_obs` and :class:`uataq.sodar.Sodar` raise it for a file
    that is not the table they read: a Street View table without the columns
    :func:`~uataq.gsv.get_obs` needs, or a SODAR file whose
    ``/obsdata/observations`` is not a table. Unlike a file of the lin or horel
    archive (see :class:`DataFileWarning`), it is not skipped with a warning:
    the error ends the read. When no SODAR file covers the range, or there is no
    Street View table, they raise :class:`ReaderError`, as the other reads do.
    """


class ReaderError(Exception):
    """
    Base class for failures to read data.

    :meth:`uataq.sites.Site.read_data` logs it per instrument and moves on. The
    exception is an :class:`InvalidGroupError` for a group uataq does not know,
    which it raises.

    Attributes
    ----------
    detail : str
        When a read found no data at a site, the part of the message that says
        what became of each instrument (``Site.get_obs`` puts it behind the
        pollutants it was asked for). Empty for every other error.
    """

    detail: str = ""


class InactiveInstrumentError(ReaderError):
    """
    Raised when the requested time range misses the instrument's installation.

    The range lies entirely outside the window in which the instrument was
    installed at the site, and the message says that window.

    Parameters
    ----------
    instrument
        The instrument, named as ``name@SID`` in the message.
    installed : TimeRange
        The ``(start, end)`` of its installation (``Instrument.active_range``).
        An end of None means it is still installed.
    """

    def __init__(self, instrument, installed):
        start, end = installed
        until = "and is still installed" if end is None else f"until {_when(end)}"
        msg = (
            f"{instrument} was installed from {_when(start)} {until}; "
            "the range asked for is outside it"
        )
        super().__init__(msg)


class InvalidGroupError(ReaderError):
    """
    Raised when a research group cannot read the instrument.

    The group does not operate the instrument, or is not a registered
    groupspace (an unknown group name).
    """


class InstrumentNotFoundError(KeyError):
    """
    Raised when a site does not have the requested instrument.

    A ``KeyError``, as a missing key of ``site.instruments`` is.
    """

    def __init__(self, instrument, ensemble):
        msg = f"{instrument} not found in {ensemble}"
        super().__init__(msg)

    def __str__(self):
        # KeyError quotes its message; this one is a sentence
        return str(self.args[0])


class EmptyResultWarning(UserWarning):
    """
    Warned when a read finds files for the range but no data in them.

    ``get_obs`` and ``get_recent_obs`` issue it for a table with no rows, and
    so do ``Network.get_obs`` and ``uataq.gsv.get_obs``. The read did not fail: the archive has files
    for the range, and nothing in them falls inside it. At a mobile site,
    ``get_obs`` also issues it when the files hold rows but none of them found
    a GPS fix. Silence it with
    ``warnings.filterwarnings("ignore", category=uataq.errors.EmptyResultWarning)``.
    """


class DroppedPollutantWarning(UserWarning):
    """
    Warned when a read leaves a pollutant or a site out for want of data.

    ``get_obs`` and ``get_recent_obs`` issue it when none of the instruments
    that measure a pollutant you asked for gave data (no files for the range,
    or not installed then), so the table has no column for it. The read did not
    fail: the other pollutants are returned. ``uataq.gsv.get_obs`` issues it when
    the Picarro's CH4 table is missing. ``get_network_obs`` and
    ``Network.get_obs`` issue it for a site you named that has no data (a
    network of ``"all"`` does not), naming the site and why. Silence it with
    ``warnings.filterwarnings("ignore", category=uataq.errors.DroppedPollutantWarning)``.
    """


class DataFileWarning(UserWarning):
    """
    Warned when a data file is not what the reader expects and a read went on.

    The read did not fail, but part of the archive did not make it into the
    result: a file that could not be parsed is skipped, rows whose time cannot
    be read are dropped, or two rows of the files read share a time (the files
    may overlap, or repeat rows). The message names the file. Silence it with
    ``warnings.filterwarnings("ignore", category=uataq.errors.DataFileWarning)``.

    Notes
    -----
    The lin group's pipeline writes one file a month, ``YYYY_MM_<level>.dat``,
    in the folder of its level. uataq reads those and nothing else in the folder
    (a copy kept as ``2024_06_final_old.dat`` or a ``README.dat`` is left
    alone), and it checks each file against the pipeline's column list for the
    instrument and level:

    - A header that names other columns than the list (a renamed column, an
      extra one, a missing one), or a file with no header and another number of
      columns, cannot be read as that instrument's. The file is skipped with
      this warning, which names it and says what differs, and the other months
      are still read. When every file in the range is skipped, the read raises a
      :class:`ReaderError` that names the first one. A header with the right
      columns in another order is read by name.
    - A file with no rows (empty, or a header alone) gives no rows, and the
      empty result is an :class:`EmptyResultWarning` when nothing else in the
      range has any.
    - Rows whose ``Time_UTC`` is not ISO 8601 (``06/01/2024 01:00``) are
      dropped, with this warning, which names the file and counts them.
    - Rows that share a ``Time_UTC`` (two files that overlap, or rows repeated
      in one file) are all returned, with this warning, which names the files.
      Drop them with ``obs[~obs.index.duplicated()]`` when they are repeats.
    - Any other file that cannot be set up as one of the instrument's (an
      air-trend file whose name holds no date, a raw LGR file whose header
      cannot be read) is skipped with this warning, which names it and says why.
    - An instrument the config lists at a site but the archive has no folder for
      gives a :class:`ReaderError` for that instrument, so a read of several
      instruments or sites carries on with the others.
    """
