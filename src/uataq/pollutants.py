"""
How UATAQ names pollutant columns.

UATAQ concentration columns follow ``{pollutant}[d|channel]_{units}[_cal|_raw]``:
``O3_ppb``, ``CO2d_ppm_cal`` (dry mole fraction, calibrated), ``CH4d_ppm_raw``
(uncalibrated), ``PM2.5_ugm3``, ``BC6_ngm3`` (aethalometer channel 6). This
module picks those columns out of a DataFrame. What the
column names mean, with examples, is under :ref:`column-names` on the
:doc:`columns </reference/columns>` page.

Display metadata (long names, LaTeX labels, expected ranges) is
instrument-independent and lives in ``lair.pollutants``; uataq does not import
lair.
"""

import re
from collections.abc import Iterable

from uataq.instruments import catalog

#: Units a UATAQ concentration column can carry.
UNITS: tuple[str, ...] = ("ppm", "ppb", "ugm3", "ngm3")

#: Every pollutant some configured instrument model measures, in declared case.
POLLUTANTS: tuple[str, ...] = tuple(
    sorted({p for model in catalog.values() for p in model.pollutants})
)


def _pattern(pollutant: str, raw: bool) -> re.Pattern:
    """Return the column-name pattern for one pollutant."""
    # BC is reported per wavelength channel (BC1..BC7); everything else may
    # carry a "d" for dry mole fraction. Kept apart so PM1 can't match PM10.
    infix = r"(?P<channel>\d)" if pollutant.upper() == "BC" else "(?P<dry>d)?"
    suffix = "(?:_(?P<calibration>cal|raw))?" if raw else "(?:_(?P<calibration>cal))?"
    return re.compile(
        rf"^{re.escape(pollutant)}{infix}_(?P<units>{'|'.join(UNITS)}){suffix}$",
        re.IGNORECASE,
    )


def concentration_columns(
    pollutant: str, columns: Iterable[str], raw: bool = False
) -> list[str]:
    """
    Pick the columns holding a pollutant's measured concentration.

    Matches ``{pollutant}_{unit}`` with a concentration unit, e.g. ``O3_ppb``,
    ``CO2d_ppm`` (dry mole fraction), ``CH4d_ppm_cal`` (calibrated),
    ``PM2.5_ugm3`` or ``BC6_ngm3`` (an aethalometer channel). Instrument
    diagnostics that share the prefix (``O3_Meas_mV``, ``NO2_Slope``), spreads
    (``O3_ppb_std``) and other pollutants sharing the prefix (``NO`` vs
    ``NO2_ppb``) are not matches.

    Parameters
    ----------
    pollutant : str
        The pollutant, matched case-insensitively.
    columns : Iterable[str]
        Column names to search.
    raw : bool
        Also match the uncalibrated ``..._raw`` columns that sit beside
        ``..._cal`` in lin final data. Default False.

    Returns
    -------
    list[str]
        The matching columns, in their original order.
    """
    pattern = _pattern(pollutant, raw)
    return [col for col in columns if pattern.match(col)]
