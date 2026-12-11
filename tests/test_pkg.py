"""
Basic package tests for uataq.

This module contains foundational tests for the package.
Additional organized tests are in:
- test_timerange.py: TimeRange class tests
- test_errors.py: Custom exception tests
- test_filesystem.py: Filesystem utilities tests
- test_instruments.py: Instrument class tests
- test_sites.py: Site class tests
- test_integration.py: Integration and API tests
"""

import importlib.metadata
import inspect
import subprocess
import sys
from unittest.mock import create_autospec, patch

import pytest

import uataq
from uataq import sites
from uataq._laboratory import Laboratory


class TestPackageMetadata:
    """Test basic package metadata."""

    def test_version(self):
        """Test that version is defined."""
        assert hasattr(uataq, "__version__")
        assert isinstance(uataq.__version__, str)
        assert len(uataq.__version__) > 0
        # the installed distribution's version (setuptools-scm, from git tags)
        assert uataq.__version__ == importlib.metadata.version("uataq")


class TestLazyModules:
    """``uataq.gsv`` and ``uataq.sodar`` work after ``import uataq`` without loading xarray."""

    def test_modules_import_on_first_use(self):
        code = (
            "import sys, uataq\n"
            "assert 'xarray' not in sys.modules\n"
            "assert uataq.gsv.get_obs and uataq.sodar.Sodar\n"
        )
        subprocess.run([sys.executable, "-c", code], check=True)

    def test_unknown_name_raises_attribute_error(self):
        with pytest.raises(AttributeError, match="no attribute 'nope'"):
            _ = uataq.nope


class TestPublicAPI:
    """Test public API functions."""

    def test_all_is_the_public_surface(self):
        """__all__ names the readers, the site classes, TimeRange and the public modules."""
        assert sorted(uataq.__all__) == sorted(
            [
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
        )

    def test_every_name_in_all_resolves(self):
        """`from uataq import *` binds every name in __all__."""
        namespace: dict = {}
        exec("from uataq import *", namespace)
        assert set(uataq.__all__) <= set(namespace)

    def test_internal_modules_stay_importable(self):
        """Names that left __all__ are still importable."""
        from uataq import filesystem, instruments, pollutants, sites  # noqa: F401


class TestTopLevelHelpers:
    """The module-level functions hand every argument to the right place."""

    @pytest.fixture
    def site(self):
        site = create_autospec(sites.Site, instance=True)
        with patch.object(uataq, "get_site", return_value=site) as get_site:
            yield site
            get_site.assert_called_once_with("WBB")

    def test_read_data(self, site):
        out = uataq.read_data(
            "WBB",
            instruments="lgr_ugga",
            group="lin",
            level="final",
            time_range="2024-06",
            workers=2,
            file_pattern="2024_06",
        )
        site.read_data.assert_called_once_with(
            "lgr_ugga", "lin", "final", "2024-06", 2, "2024_06"
        )
        assert out is site.read_data.return_value

    @pytest.mark.parametrize(
        "function",
        [
            uataq.get_obs,
            uataq.get_recent_obs,
            uataq.sites.Site.get_obs,
            uataq.sites.Site.get_recent_obs,
        ],
        ids=["get_obs", "get_recent_obs", "Site.get_obs", "Site.get_recent_obs"],
    )
    def test_include_gps_is_in_the_signature(self, function):
        parameters = inspect.signature(function).parameters
        assert parameters["include_gps"].default is True
        assert all(p.kind is not p.VAR_KEYWORD for p in parameters.values())

    def test_get_obs(self, site):
        out = uataq.get_obs(
            "WBB",
            pollutants=["CO2"],
            format="long",
            group="lin",
            time_range="2024-06",
            workers=3,
            include_gps=False,
        )
        site.get_obs.assert_called_once_with(
            ["CO2"], "long", "lin", "2024-06", 3, include_gps=False
        )
        assert out is site.get_obs.return_value

    def test_get_recent_obs(self, site):
        out = uataq.get_recent_obs(
            "WBB",
            recent="2D",
            pollutants="CO2",
            format="long",
            group="lin",
            workers=3,
            include_gps=False,
        )
        site.get_recent_obs.assert_called_once_with(
            "2D", "CO2", "long", "lin", 3, include_gps=False
        )
        assert out is site.get_recent_obs.return_value

    def test_get_network_obs(self):
        with patch.object(uataq.Network, "get_obs") as get_obs:
            out = uataq.get_network_obs(
                ["wbb"], "co2", time_range="2024-06", group="lin", workers=4
            )
        get_obs.assert_called_once_with(time_range="2024-06", workers=4)
        assert out is get_obs.return_value

    def test_get_network_obs_takes_arguments_in_network_order(self):
        # Network(sites, pollutant, group), then what Network.get_obs adds
        names = list(inspect.signature(uataq.get_network_obs).parameters)
        assert names == ["sites", "pollutant", "group", "time_range", "workers"]

    def test_get_network_obs_builds_the_network(self):
        built = []

        def get_obs(self, time_range=None, workers=1):
            built.append(self)

        with patch.object(uataq.Network, "get_obs", get_obs):
            uataq.get_network_obs(["wbb"], "co2", group="lin")
        (net,) = built
        assert (net.sites, net.pollutant, net.group) == (["WBB"], "CO2", "lin")

    def test_get_network_obs_takes_one_site_id_as_a_string(self):
        built = []

        def get_obs(self, time_range=None, workers=1):
            built.append(self)

        with patch.object(uataq.Network, "get_obs", get_obs):
            uataq.get_network_obs("trx01", "co2", group="lin")
        (net,) = built
        assert net.sites == ["TRX01"]


class TestLaboratory:
    """Building sites from a configuration."""

    config = {
        "TST": {
            "name": "Test",
            "latitude": 40.0,
            "longitude": -111.0,
            "loggers": {"lin": "campbellsci"},
            "instruments": {"lgr_ugga": {"installation_date": "2020-01-01"}},
        },
        "MOB": {
            "is_mobile": True,
            "instruments": {"gps": {"loggers": {"horel": "campbellsci"}}},
        },
        "NONE": {"name": "No instruments"},
    }

    def test_sites_and_instruments(self):
        lab = Laboratory(self.config)
        assert lab.config == self.config
        assert lab.sites == ["TST", "MOB", "NONE"]
        assert sorted(lab.instruments) == ["gps", "lgr_ugga"]

    def test_site_class_and_config(self):
        lab = Laboratory(self.config)
        site = lab.get_site("tst")
        assert type(site) is sites.Site
        assert site.SID == "TST"
        assert str(site) == "Site: TST"
        assert repr(site) == "Site(SID='TST', instruments=['lgr_ugga'])"
        assert repr(lab) == "Laboratory(3 sites)"
        # loggers and instruments move into the ensemble
        assert "instruments" not in site.config and "loggers" not in site.config
        assert site.instruments["lgr_ugga"].groups == ["lin"]
        assert isinstance(lab.get_site("MOB"), sites.MobileSite)

    def test_get_site_does_not_change_the_config(self):
        lab = Laboratory(self.config)
        lab.get_site("TST")
        assert lab.config["TST"]["instruments"] == self.config["TST"]["instruments"]

    def test_unknown_site(self):
        with pytest.raises(ValueError, match="'XYZ' not found"):
            Laboratory(self.config).get_site("xyz")

    def test_site_without_instruments(self):
        with pytest.raises(ValueError, match="No instruments found for site 'NONE'"):
            Laboratory(self.config).get_site("NONE")

    def test_str(self):
        assert str(Laboratory(self.config)) == "UATAQ Laboratory"


def test_wbb_is_named_the_william_browning_building():
    """The name slv's tables use too (the board, 2026-10-30)."""
    assert uataq.get_site("WBB").config["name"] == "William Browning Building"
