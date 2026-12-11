.. currentmodule:: uataq

When there is nothing to read
=============================

.. note::

    The output under each example on this page is from a run on CHPC on 15
    October 2026, except under "Pollutant or site not found" and "A level asked
    of get_obs" (19 October 2026), under "A group that does not log the
    instrument" (2 December 2026) and under "Network surprises" (16 November
    2026). The archive keeps growing, so
    what a read returns will have moved on by the time you read this (:ref:`why the output
    is recorded <recorded-examples>`).

The archive has gaps. Sites close, instruments are removed or break, and some
months are missing. A read then raises an error or comes back empty. Each case
below says what you see, what it means and what to do.

A read that finds nothing raises an error, or comes back with a Python warning
(``EmptyResultWarning``, ``DroppedPollutantWarning`` or ``DataFileWarning``),
and both show without any setup. The log says more: why an instrument or a file
was skipped. Python shows nothing from a library unless you ask, so turn the
log on:

.. code-block:: python

    import logging

    logging.basicConfig(level=logging.WARNING)

The log lines are shown with each case below.

The examples start from these lines:

.. code-block:: pycon

    >>> import uataq
    >>> from uataq import Network
    >>> wbb = uataq.get_site("WBB")

No data found
-------------

.. code-block:: pycon

    >>> wbb.get_obs("CO2", time_range="2021-08")
    WARNING:uataq.sites:Error reading lgr_ugga@WBB data from lin groupspace: No files found within the specified time range (files run from 2014-02 to 2026-10, with gaps).
    Traceback (most recent call last):
      ...
    uataq.errors.ReaderError: No final data found for CO2 at WBB: lgr_ugga in lin groupspace: No files found within the specified time range (files run from 2014-02 to 2026-10, with gaps).

Nothing in the archive holds data for that instrument, in that range, at the
level that was read. ``get_obs`` and ``get_recent_obs`` read the final level.
Three cases that gave this:

- A month with no final file (WBB, August 2021, above).
- Dates after a site stopped sending data but before its instruments have a
  removal date in the configuration. Once they have one, these dates raise
  the error under `Instrument inactive`_ instead.
- Dates in the future.

The message names what you asked for (``CO2``), the level that was read and the
site. Then it says, for each **instrument** that measures it (``lgr_ugga``
measures CO2 and CH4), what was found. ``lin`` is the research group whose
archive was searched (see :ref:`input-group`). The brackets say which files
exist: the first and last period they cover (a month at the final level), and
"with gaps" when a period in between has none, as August 2021 has none here.
When the message lists several instruments, ``name in lin groupspace`` means it
was looked for and not found, and ``name not read: ...`` means it was skipped,
with the reason.

A file can hold no rows, so the periods are not the days with data. To see those,
use :meth:`Network.get_availability`, and add ``"qaqc"`` to ``levels`` to see
whether the instrument measured at all.

Instrument inactive
-------------------

.. code-block:: pycon

    >>> wbb.get_obs("CO2", time_range="2010")
    WARNING:uataq.sites:Not reading lgr_ugga@WBB: lgr_ugga@WBB was installed from 2013-10-09 and is still installed; the range asked for is outside it
    Traceback (most recent call last):
      ...
    uataq.errors.ReaderError: No final data found for CO2 at WBB: lgr_ugga not read: lgr_ugga@WBB was installed from 2013-10-09 and is still installed; the range asked for is outside it.

The instrument was not installed at the site in that range
(:doc:`/reference/sites_and_instruments` lists every instrument's dates). A range
that starts at or after the instrument's removal date counts as outside the
window. A range includes its end, so one that ends on the installation day
is inside it. A range that overlaps the window only in part is cut down to it,
with no error.

Dates after a site was taken down give this error too: HDP after 7 February
2025, and SUG's CO2 after 22 August 2025. That includes
``get_recent_obs("HDP", pollutants="CO2")``: nothing is recent at a site that
stopped.

.. _zero-rows:

Zero rows, no error
-------------------

.. code-block:: pycon

    >>> wbb_obs = wbb.get_obs("CO2", time_range="2024-03")
    >>> print(len(wbb_obs))
    206114
    >>> print(len(wbb.get_obs("CO2", time_range="2024-03-04")))
    <stdin>:1: EmptyResultWarning: No final data found for CO2 at WBB (2024-03-04 00:00:00 to 2024-03-04 23:59:59.999999999): the files for lgr_ugga exist but hold no data in that range.
    0

The month has a file, but there are no rows on that day, at any level (``raw``
too): the instrument recorded nothing. The read did not fail, so you get an empty
table and a warning, ``uataq.errors.EmptyResultWarning``. ``get_recent_obs``
warns the same way, and
``get_network_obs`` warns for each site whose rows are empty, and so does ``get_obs`` at a mobile site
whose rows found no GPS fix (see :ref:`mobile-no-gps`). To silence it, for a loop
over days that may be empty:

.. code-block:: python

    import warnings

    import uataq

    warnings.filterwarnings("ignore", category=uataq.errors.EmptyResultWarning)

To see where the gaps in a month are, look at the time between rows:

.. code-block:: pycon

    >>> import pandas as pd
    >>> gaps = wbb_obs.index.to_series().diff()
    >>> gaps[gaps > pd.Timedelta("6h")]
    Time_UTC
    2024-03-05 19:29:38   2 days 06:00:42
    2024-03-20 00:42:51   0 days 22:58:15
    2024-03-25 18:02:30   2 days 14:47:56
    Name: Time_UTC, dtype: timedelta64[us]

Each row is the time the data resumed and how long the gap before it was.

One of several pollutants missing
---------------------------------

.. code-block:: pycon

    >>> both = wbb.get_obs(["CO2", "O3"], time_range="2021-08")
    WARNING:uataq.sites:Error reading lgr_ugga@WBB data from lin groupspace: No files found within the specified time range (files run from 2014-02 to 2026-10, with gaps).
    <stdin>:1: DroppedPollutantWarning: No final data found for CO2 at WBB (2021-08-01 00:00:00 to 2021-08-31 23:59:59.999999999): lgr_ugga gave none, so the table leaves out CO2.
    >>> both.columns.tolist()
    ['O3_ppb', 'instrument']

When you ask for several pollutants, the ones with data come back and the ones
without are left out. A warning, ``uataq.errors.DroppedPollutantWarning``, names
each of them and the instruments that gave none. To see why an instrument gave
none, ask for that
pollutant alone: the error is the one under `No data found`_. A read of several
raises that error only when none of them has data. To silence the warning:

.. code-block:: python

    import warnings

    import uataq

    warnings.filterwarnings("ignore", category=uataq.errors.DroppedPollutantWarning)

A pollutant is left out only when none of the instruments that measure it gave
data (in 2022, WBB's NO2 comes from two). ``get_recent_obs`` warns the same way.
``get_obs()`` with no pollutants named does not: "all" includes every pollutant
the site ever measured, and an instrument removed from the site is expected to
give none, so check the columns you got.

To go through many sites or months and skip the empty ones, catch the error:

.. code-block:: pycon

    >>> from uataq.errors import ReaderError
    >>> for sid in ["WBB", "SUG", "HDP"]:
    ...     try:
    ...         obs = uataq.get_obs(sid, "CO2", time_range="2025-06")
    ...         print(sid, len(obs), "rows")
    ...     except ReaderError:
    ...         print(sid, "has no CO2 data in June 2025")
    ...
    WBB 250687 rows
    WARNING:uataq.sites:Not reading licor_6262@SUG: licor_6262@SUG was installed from 2005-01-11 until 2022-02-12; the range asked for is outside it
    SUG 239760 rows
    WARNING:uataq.sites:Not reading lgr_ugga@HDP: lgr_ugga@HDP was installed from 2016-07-20 until 2025-02-08; the range asked for is outside it
    HDP has no CO2 data in June 2025

The two ``WARNING`` lines are the log, which is on here. SUG's ``licor_6262`` was
replaced by the ``licor_7000``, which gave the rows, so the first line is not a
problem.

Pollutant or site not found
---------------------------

.. code-block:: pycon

    >>> uataq.get_obs("WBB", "NH3", time_range="2025-06")
    Traceback (most recent call last):
      ...
    ValueError: Invalid pollutant(s): NH3. WBB measures BC, CH4, CO, CO2, NO, NO2, NOx, O3, PM2.5.
    >>> uataq.get_obs("CSP", "O3", time_range="2025-06")
    Traceback (most recent call last):
      ...
    ValueError: Not measured at CSP: O3. CSP measures CH4, CO2.
    >>> uataq.get_obs("WBBB", "CO2", time_range="2025-06")
    Traceback (most recent call last):
      ...
    ValueError: Site 'WBBB' not found in the configuration file. The site IDs are in uataq.laboratory.sites.

The first message is for a name that no uataq instrument measures: a
misspelling, or a molecule uataq does not read. The second is for a pollutant
that other instruments measure but this site does not. Both end with what the
site does measure, spelled as in the columns. You can also print
``sorted(site.pollutants)``. For a site, check the ID against
``uataq.laboratory.sites``. The case does not matter for either.

``read_data`` has a similar error when you name an instrument the site does not
have (``InstrumentNotFoundError``, which lists the site's instruments). It is a
``KeyError``, as a missing key of ``site.instruments`` is.

A level asked of get_obs
------------------------

.. code-block:: pycon

    >>> uataq.get_obs("WBB", "CO2", level="qaqc", time_range="2025-06")
    Traceback (most recent call last):
      ...
    TypeError: get_obs() got an unexpected keyword argument 'level'. get_obs always reads the final level; to read another, call read_data(..., level='qaqc').

``get_obs`` takes no level: it always reads ``final``. ``lvl=`` raises the same
error. To read another level, call ``read_data``, which gives a dictionary with
one table for each instrument:
``uataq.read_data("WBB", "lgr_ugga", level="qaqc", time_range="2025-06")``.
:ref:`data-levels` says what each level is for.

Any other keyword ``get_obs`` does not take raises a ``TypeError`` that lists the
ones it does. That catches a misspelled ``time_rnge=``, which would otherwise
have read the whole archive instead of the range you meant.

A group that does not log the instrument
----------------------------------------

.. code-block:: pycon

    >>> uataq.get_obs("WBB", "CO2", group="horel", time_range="2025-06")
    WARNING:uataq.sites:Error reading lgr_ugga@WBB data from horel groupspace: horel group invalid for lgr_ugga@WBB
    Traceback (most recent call last):
      ...
    uataq.errors.ReaderError: No final data found for CO2 at WBB: lgr_ugga in horel groupspace: horel group invalid for lgr_ugga@WBB.
    >>> uataq.get_obs("WBB", "CO2", group="hore1", time_range="2025-06")
    Traceback (most recent call last):
      ...
    uataq.errors.InvalidGroupError: Invalid group: hore1

``group`` (see :ref:`input-group`) is ``"lin"`` or ``"horel"``. The first error
is for a group that does not log that instrument: the lin group logs every
instrument at WBB, and the horel group none. The second is for a name that is
neither group. A site's ``groups`` (``sorted(wbb.groups)`` is ``['lin']``, and
the Groups column of :doc:`/reference/sites_and_instruments` lists them) says
which archives log it. Leave ``group`` out and each instrument picks its own.

A ``group`` that is not a name or a dictionary of instrument names to group
names (a list, say) raises a ``TypeError``, and a dictionary with a key that is
not an instrument at the site (``"lgr-ugga"`` for ``"lgr_ugga"``) raises a
``ValueError`` that lists the site's instruments. A key's case does not matter.

A level the instrument does not have
------------------------------------

.. code-block:: pycon

    >>> uataq.read_data("WBB", "teledyne_t400", level="calibrated", time_range="2025-06")
    WARNING:uataq.sites:Error reading teledyne_t400@WBB data from lin groupspace: teledyne_t400@WBB has no calibrated level (it has raw, qaqc and final).
    Traceback (most recent call last):
      ...
    uataq.errors.ReaderError: No calibrated data found for teledyne_t400 at WBB: teledyne_t400 in lin groupspace: teledyne_t400@WBB has no calibrated level (it has raw, qaqc and final).

Not every instrument has every level, and the message lists the ones this
instrument has, from least to most processed. Only some instruments have
``calibrated`` (:ref:`which-level`), so the others give this error for it.
Leave ``level`` out to read the highest level the instrument has.

When ``read_data`` names several instruments, one without the level is logged
and left out, and the others are returned. The error is raised only when none
has it:

.. code-block:: pycon

    >>> data = uataq.read_data("WBB", ["lgr_ugga", "teledyne_t400"], level="calibrated", time_range="2025-06")
    WARNING:uataq.sites:Error reading teledyne_t400@WBB data from lin groupspace: teledyne_t400@WBB has no calibrated level (it has raw, qaqc and final).
    >>> list(data)
    ['lgr_ugga']

A level that is not one of ``raw``, ``qaqc``, ``calibrated`` or ``final`` raises
``ValueError: Invalid data level`` and lists the four.

A file that is not what the reader expects
------------------------------------------

A file that cannot be read as the instrument's is skipped with a
``uataq.errors.DataFileWarning`` that names it and says why, and the other months
are still read. What
counts as such a file, and what the read does for each case, is in
:class:`~uataq.errors.DataFileWarning`. :func:`uataq.gsv.get_obs` and
:class:`uataq.sodar.Sodar` raise :class:`~uataq.errors.ParserError` instead (see
its page).

Network surprises
-----------------

.. code-block:: pycon

    >>> uataq.get_network_obs(["HDP"], "CO2", time_range="2025-06")
    WARNING:uataq.sites:Not reading lgr_ugga@HDP: lgr_ugga@HDP was installed from 2016-07-20 until 2025-02-08; the range asked for is outside it
    WARNING:uataq.network:Error reading data from HDP: No final data found for CO2 at HDP: lgr_ugga not read: lgr_ugga@HDP was installed from 2016-07-20 until 2025-02-08; the range asked for is outside it.
    Traceback (most recent call last):
      ...
    uataq.errors.ReaderError: No data found for CO2 in any site. HDP: No final data found for CO2 at HDP: lgr_ugga not read: lgr_ugga@HDP was installed from 2016-07-20 until 2025-02-08; the range asked for is outside it

None of the sites had data in the range. The error gives each site's reason, up
to three sites and then "and N more"; the log has them all.

What a network does with a site that has no data, or does not exist, is on
:ref:`network-rules`.

If the error is about ``time_range`` itself, see :ref:`input-time-range`.
