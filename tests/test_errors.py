"""
Tests for custom exception classes.
"""

import pytest

from uataq import errors


def test_detail_is_empty_unless_given():
    """``detail`` is for a read that found no data; every other error lacks it."""
    assert errors.ReaderError("test message").detail == ""
    assert errors.InactiveInstrumentError("x").detail == ""


def test_inactive_instrument_error_message():
    err = errors.InactiveInstrumentError("CRDS")
    assert "CRDS" in str(err)
    assert "inactive" in str(err)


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
