"""
Tests for uataq.pollutants.
"""

from uataq import pollutants


def test_pollutants_come_from_the_catalog():
    assert {"CO2", "CH4", "NOx", "PM2.5", "BC"} <= set(pollutants.POLLUTANTS)
