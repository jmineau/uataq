"""
Tests for uataq.pollutants.
"""

from uataq import network, pollutants


def test_pollutants_come_from_the_catalog():
    assert {"CO2", "CH4", "NOx", "PM2.5", "BC"} <= set(pollutants.POLLUTANTS)


def test_network_still_exports_concentration_columns():
    assert network.concentration_columns is pollutants.concentration_columns
