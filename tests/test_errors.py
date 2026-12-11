"""
Tests for custom exception classes.
"""

import datetime as dt

import pytest

from uataq import errors


def test_detail_is_empty_unless_given():
    """``detail`` is for a read that found no data; every other error lacks it."""
    assert errors.ReaderError("test message").detail == ""
    assert (
        errors.InactiveInstrumentError("x", (dt.datetime(2020, 1, 1), None)).detail
        == ""
    )


def test_inactive_instrument_error_says_when_it_was_installed():
    removed = errors.InactiveInstrumentError(
        "magee_ae33@WBB", (dt.datetime(2020, 7, 29), dt.datetime(2024, 6, 20, 18, 30))
    )
    assert str(removed) == (
        "magee_ae33@WBB was installed from 2020-07-29 until 2024-06-20 18:30:00; "
        "the range asked for is outside it"
    )
    kept = errors.InactiveInstrumentError(
        "lgr_ugga@WBB", (dt.datetime(2013, 10, 9), None)
    )
    assert "from 2013-10-09 and is still installed;" in str(kept)


def test_instrument_not_found_error_message():
    err = errors.InstrumentNotFoundError("CRDS", "TestEnsemble")
    assert "CRDS" in str(err)
    assert "TestEnsemble" in str(err)


@pytest.mark.parametrize(
    "error", [errors.InactiveInstrumentError, errors.InvalidGroupError]
)
def test_is_a_reader_error(error):
    """``Site.read_data`` skips a ReaderError and re-raises these by name."""
    assert issubclass(error, errors.ReaderError)
