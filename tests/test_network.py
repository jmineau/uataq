"""
Tests for the Network class.
"""

import logging
import warnings
from unittest.mock import MagicMock, patch

import geopandas as gpd
import pandas as pd
import pytest

from uataq import Network, errors, get_site, instruments, laboratory, sites
from uataq.network import _datafile_coverage
from uataq.timerange import TimeRange

from .conftest import JUNE, write_h5


class TestNetworkInitialization:
    """Test Network initialization and validation."""

    def test_network_single_stationary_site(self):
        """Test creating a Network with a single stationary site."""
        net = Network(sites=["WBB"], pollutant="CO2")
        assert net.pollutant == "CO2"
        assert len(net.site_objects) == 1
        assert net.site_objects[0].SID == "WBB"

    def test_network_multiple_sites(self):
        """Test creating a Network with multiple sites."""
        net = Network(sites=["WBB", "SUG", "RPK"], pollutant="CO2")
        assert net.pollutant == "CO2"
        assert len(net.site_objects) == 3
        site_sids = {site.SID for site in net.site_objects}
        assert site_sids == {"WBB", "SUG", "RPK"}

    def test_network_case_insensitive(self):
        """Test that site and pollutant names are case-insensitive."""
        net = Network(sites=["wbb", "sug"], pollutant="co2")
        assert net.pollutant == "CO2"
        assert net.sites == ["WBB", "SUG"]

    def test_network_repeated_site_is_kept_once(self):
        """A site named twice, in two spellings, is one site object (#62)."""
        net = Network(sites=["WBB", "wbb", "SUG", "WBB"], pollutant="CO2")
        assert net.sites == ["WBB", "SUG"]
        assert [site.SID for site in net.site_objects] == ["WBB", "SUG"]

    def test_sites_holds_only_the_sites_kept(self):
        """A site that does not measure the pollutant is not in sites."""
        assert "O3" not in get_site("CSP").pollutants  # CSP measures CO2 and CH4
        net = Network(sites=["WBB", "CSP", "sug"], pollutant="O3")
        assert net.sites == ["WBB"]
        assert net.sites == [site.SID for site in net.site_objects]

        net = Network(sites=["WBB", "CSP", "sug"], pollutant="CO2")
        assert net.sites == ["WBB", "CSP", "SUG"]  # the order given

    def test_a_misspelled_site_raises_and_is_named(self):
        """A site dropped quietly made a partial read look complete (#199)."""
        with pytest.raises(ValueError, match=r"Site 'WBX' not found") as caught:
            Network(sites=["WBB", "WBX"], pollutant="CO2")
        assert "uataq.laboratory.sites" in str(caught.value)

    def test_every_unknown_site_is_named(self):
        with pytest.raises(ValueError, match=r"Sites 'WBX', 'SGU' not found"):
            Network(sites=["WBB", "wbx", "SUG", "sgu"], pollutant="CO2")

    def test_a_misspelled_site_raises_whatever_the_pollutant(self):
        with pytest.raises(ValueError, match="'WBBB' not found"):
            Network(sites=["WBB", "WBBB", "CSP"], pollutant="O3")

    def test_sites_of_all_measure_the_pollutant(self):
        """Looping over sites after Network("all", ...) reaches only sites with the pollutant."""
        net = Network(sites="all", pollutant="CO2")
        assert 0 < len(net.sites) < len(laboratory.sites)
        assert all("CO2" in get_site(sid).pollutants for sid in net.sites)
        assert net.sites == [site.SID for site in net.site_objects]

    @pytest.mark.parametrize("given", ["WBB", "wbb", "Wbb"])
    def test_one_site_id_as_a_string_is_one_site(self, given):
        """A string is one site ID, not a sequence of letters (#173)."""
        net = Network(sites=given, pollutant="CO2")
        assert net.sites == ["WBB"]
        assert [site.SID for site in net.site_objects] == ["WBB"]
        assert repr(net) == repr(Network(sites=["WBB"], pollutant="CO2"))

    def test_one_site_id_with_digits_as_a_string(self):
        """TRX01 is not T, R, X, 0 and 1 (#173)."""
        assert Network(sites="trx01", pollutant="CO2").sites == ["TRX01"]

    def test_a_list_and_a_tuple_of_sites(self):
        assert Network(sites=["WBB", "sug"], pollutant="CO2").sites == ["WBB", "SUG"]
        assert Network(sites=("WBB", "sug"), pollutant="CO2").sites == ["WBB", "SUG"]

    def test_the_string_all_is_every_site_not_a_site_id(self):
        net = Network(sites="all", pollutant="CO2")
        assert len(net.sites) > 1

    def test_an_unknown_site_string_is_named_whole(self):
        """The error names the string given, not its letters (#173)."""
        with pytest.raises(ValueError) as caught:
            Network(sites="WBBB", pollutant="CO2")
        assert str(caught.value).startswith("Site 'WBBB' not found")

    def test_an_empty_string_is_no_sites(self):
        with pytest.raises(ValueError, match="sites cannot be empty"):
            Network(sites="", pollutant="CO2")

    def test_network_empty_sites_list(self):
        """Test that empty sites list raises ValueError."""
        with pytest.raises(ValueError, match="sites cannot be empty"):
            Network(sites=[], pollutant="CO2")

    def test_network_site_not_found(self):
        """A site that is not in the configuration raises, and is named (#199)."""
        with pytest.raises(ValueError, match="Site 'NONEXISTENT' not found"):
            Network(sites=["NONEXISTENT", "WBB"], pollutant="CO2")

    def test_network_pollutant_not_measured(self):
        """Test that sites not measuring the pollutant are excluded."""
        # ASB measures different pollutants than CO2
        net = Network(sites=["ASB", "WBB"], pollutant="CO2")
        # Only WBB should be included
        assert len(net.site_objects) >= 1
        assert any(site.SID == "WBB" for site in net.site_objects)

    def test_network_no_valid_sites(self):
        """Test that error is raised if no sites measure the pollutant."""
        with pytest.raises(ValueError, match="None of the sites given"):
            Network(sites=["CSP"], pollutant="O3")  # CSP measures CO2 and CH4

    def test_no_valid_sites_lists_the_sites_that_measure_it(self):
        """The error lists the configured sites that measure it, not those given (#100)."""
        with pytest.raises(ValueError) as caught:
            Network(sites=["CSP"], pollutant="O3")  # CSP measures CO2 and CH4

        message = str(caught.value)
        assert message.startswith(
            "None of the sites given (CSP) measure O3. Sites that measure it: "
        )
        listed = message.split(": ", 1)[1].rstrip(".").split(", ")
        assert "WBB" in listed
        assert "CSP" not in listed
        assert all("O3" in get_site(sid).pollutants for sid in listed)

    def test_no_valid_sites_for_a_pollutant_no_site_measures(self):
        with pytest.raises(ValueError) as caught:
            Network(sites=["WBB"], pollutant="nh3")

        assert str(caught.value) == (
            "None of the sites given (WBB) measure NH3. "
            "No site in the configuration measures it."
        )

    def test_no_valid_sites_with_many_sites_gives_their_number(self):
        """A long list of sites given is counted, not printed."""
        with pytest.raises(ValueError) as caught:
            Network(sites="all", pollutant="nh3")

        n = len(laboratory.sites)
        assert str(caught.value) == (
            f"None of the {n} sites given measure NH3. "
            "No site in the configuration measures it."
        )


class TestNetworkGroupSelection:
    """Network reads let each instrument pick its own group (#14)."""

    times = pd.date_range("2024-06-01", periods=3, freq="s", name="Time_UTC")

    def fake_read_data(self, calls):
        """Stand in for Site.read_data, recording the requested group."""

        def read_data(site, instruments, group=None, *args, **kwargs):
            instruments = [instruments] if isinstance(instruments, str) else instruments
            calls.append((site.SID, tuple(instruments), group))
            data = {}
            for name in instruments:
                if name == "gps":
                    data[name] = pd.DataFrame(
                        {"Latitude_deg": 40.7, "Longitude_deg": -111.9},
                        index=self.times,
                    )
                else:
                    data[name] = pd.DataFrame(
                        {"O3_ppb": 40.0, "NOx_ppb": 10.0}, index=self.times
                    )
            return data

        return read_data

    def test_horel_only_site_is_read(self):
        """BUS01 is horel-only; forcing the default group (lin) dropped it."""
        calls = []
        with patch.object(sites.Site, "read_data", self.fake_read_data(calls)):
            obs = Network(["BUS01"], "O3").get_obs(time_range="2024-06-01")

        assert len(obs) == len(self.times)
        assert set(obs["SID"]) == {"BUS01"}
        # None reaches Site.read_data, so each instrument resolves its own
        # group; the GPS is then read from the group the obs came from (#42)
        assert all(group is None for _, inst, group in calls if inst != ("gps",))
        assert [group for _, inst, group in calls if inst == ("gps",)] == ["horel"]

    def test_explicit_group_is_passed_through(self):
        calls = []
        with patch.object(sites.Site, "read_data", self.fake_read_data(calls)):
            Network(["BUS01"], "O3", group="horel").get_obs()

        assert {group for _, _, group in calls} == {"horel"}

    def test_mixed_case_pollutant_finds_instruments(self):
        """Instruments declare "NOx"; the network stores "NOX" (#13)."""
        calls = []
        with patch.object(sites.Site, "read_data", self.fake_read_data(calls)):
            obs = Network(["BUS01"], "NOx").get_obs()

        assert ("BUS01", ("2b_405",), None) in calls
        assert "NOx_ppb" in obs.columns


class TestNetworkColumns:
    """Network obs keep concentrations only, one column per name (#13)."""

    times = pd.date_range("2024-06-01", periods=2, freq="s", name="Time_UTC")

    def test_two_instruments_stack_without_duplicate_columns(self):
        """TRX01's lgr_ugga and lgr_ugga_manual_cal both write CO2d_ppm_cal."""
        frame = {
            "CO2d_ppm_cal": [420.0, None],
            "CO2d_ppm_raw": [410.0, 421.0],
            "Cavity_P_torr": [140.0, 140.0],
        }
        data = {
            "lgr_ugga": pd.DataFrame(frame, index=self.times),
            "lgr_ugga_manual_cal": pd.DataFrame(frame, index=self.times),
        }
        net = Network(["WBB"], "CO2")
        with patch.object(sites.Site, "read_data", return_value=data):
            obs = net._read_site_data(net.site_objects[0])

        assert obs.columns.is_unique
        assert {"CO2d_ppm_cal", "CO2d_ppm_raw", "instrument"} <= set(obs.columns)
        assert "Cavity_P_torr" not in obs.columns
        assert sorted(obs["instrument"].unique()) == ["lgr_ugga", "lgr_ugga_manual_cal"]
        assert len(obs) == 4

    def test_no_does_not_pick_up_no2(self):
        data = {
            "teledyne_t200": pd.DataFrame(
                {"NO_ppb": 1.0, "NO2_ppb": 2.0, "NOx_ppb": 3.0, "NO_Slope": 1.0},
                index=self.times,
            )
        }
        net = Network(["WBB"], "NO")
        with patch.object(sites.Site, "read_data", return_value=data):
            obs = net._read_site_data(net.site_objects[0])

        assert [c for c in obs.columns if c.startswith("NO")] == ["NO_ppb"]


@pytest.mark.chpc
class TestNetworkDataRetrieval:
    """
    Test Network data retrieval.

    These read real observations through the lin groupspace, so they need the
    CHPC filesystem. Excluded from CI by ``-m "not chpc"``.
    """

    def test_get_obs_returns_geodataframe(self):
        """Test that get_obs returns a GeoDataFrame."""
        net = Network(sites=["WBB"], pollutant="CO2")
        obs = net.get_obs(time_range="2024-01-01")
        assert isinstance(obs, gpd.GeoDataFrame)

    def test_geodataframe_has_required_columns(self):
        """Test that returned GeoDataFrame has required columns."""
        net = Network(sites=["WBB"], pollutant="CO2")
        obs = net.get_obs(time_range="2024-01-01")

        required_columns = {
            "SID",
            "Latitude_deg",
            "Longitude_deg",
            "zagl_m",
            "geometry",
        }
        assert required_columns.issubset(set(obs.columns))

    def test_geodataframe_has_correct_crs(self):
        """Test that GeoDataFrame has correct CRS."""
        net = Network(sites=["WBB"], pollutant="CO2")
        obs = net.get_obs(time_range="2024-01-01")
        assert obs.crs == "EPSG:4326"

    def test_time_index(self):
        """Test that returned DataFrame has Time_UTC as index."""
        net = Network(sites=["WBB"], pollutant="CO2")
        obs = net.get_obs(time_range="2024-01-01")
        assert obs.index.name == "Time_UTC"
        assert pd.api.types.is_datetime64_any_dtype(obs.index)

    def test_stationary_site_constant_coordinates(self):
        """Test that stationary site has constant coordinates."""
        net = Network(sites=["WBB"], pollutant="CO2")
        obs = net.get_obs(time_range="2024-01-01")

        # WBB is stationary, so all rows should have the same coordinates
        assert obs["Latitude_deg"].nunique() == 1
        assert obs["Longitude_deg"].nunique() == 1

    def test_sid_column_present(self):
        """Test that SID column distinguishes sites."""
        net = Network(sites=["WBB", "SUG"], pollutant="CO2")
        obs = net.get_obs(time_range="2024-01-01")

        assert "SID" in obs.columns
        site_ids = obs["SID"].unique()
        assert len(site_ids) == 2

    def test_pollutant_column_present(self):
        """Test that pollutant columns are present in result."""
        net = Network(sites=["WBB"], pollutant="CO2")
        obs = net.get_obs(time_range="2024-01-01")

        # At least one column should contain CO2
        co2_cols = [col for col in obs.columns if "CO2" in col.upper()]
        assert len(co2_cols) > 0

    def test_time_range_filtering(self):
        """Test that time_range parameter filters data correctly."""
        net = Network(sites=["WBB"], pollutant="CO2")
        obs = net.get_obs(time_range=["2024-01-01", "2024-01-02"])

        # Check that all timestamps are within range
        assert obs.index.min() >= pd.Timestamp("2024-01-01")
        # The end of the day on 2024-01-02 is included (23:59:58)
        assert obs.index.max() < pd.Timestamp("2024-01-03")

    def test_num_processes_parameter(self):
        """Test that num_processes parameter is accepted."""
        net = Network(sites=["WBB"], pollutant="CO2")
        # Just test that it doesn't error
        obs = net.get_obs(time_range="2024-01-01", num_processes=2)
        assert isinstance(obs, gpd.GeoDataFrame)


class TestNetworkReprAndStr:
    """Test Network string representations."""

    def test_repr(self):
        """Test __repr__ method."""
        net = Network(sites=["WBB"], pollutant="CO2")
        repr_str = repr(net)
        assert "Network" in repr_str
        assert "CO2" in repr_str
        assert "WBB" in repr_str

    def test_str(self):
        """Test __str__ method."""
        net = Network(sites=["WBB"], pollutant="CO2")
        str_str = str(net)
        assert "Network" in str_str
        assert "CO2" in str_str


class TestNetworkGetObsErrors:
    """A site that can't be read is skipped; no readable site is an error."""

    @staticmethod
    def frame(value):
        times = pd.date_range("2024-06-01", periods=2, freq="h", name="Time_UTC")
        return pd.DataFrame(
            {"CO2d_ppm_cal": value, "Latitude_deg": 40.7, "Longitude_deg": -111.8},
            index=times,
        )

    def test_unreadable_site_is_skipped(self, caplog):
        def read(self, site, time_range=None, num_processes=1):
            if site.SID == "SUG":
                raise errors.ReaderError("no files")
            return TestNetworkGetObsErrors.frame(420.0).assign(SID=site.SID)

        net = Network(["WBB", "SUG"], "CO2")
        with (
            patch.object(Network, "_read_site_data", read),
            caplog.at_level(logging.WARNING, logger="uataq"),
            pytest.warns(errors.DroppedPollutantWarning, match="at SUG"),
        ):
            obs = net.get_obs()

        assert set(obs["SID"]) == {"WBB"}
        assert "SUG" in caplog.text

    def test_the_log_says_which_files_a_site_has(self, caplog):
        """A site's reason, with the periods it has files for, is in the warning."""
        net = Network(["WBB"], "CO2")
        site = net.site_objects[0]
        message = (
            "No files found within the specified time range "
            "(files run from 2014-02 to 2026-10, with gaps)."
        )
        with (
            patch.object(
                site.instruments["lgr_ugga"],
                "read_data",
                side_effect=errors.ReaderError(message),
            ),
            caplog.at_level(logging.WARNING, logger="uataq"),
            pytest.raises(errors.ReaderError, match="No data found for CO2 in any"),
        ):
            net.get_obs("2021-08")

        assert (
            "Error reading data from WBB: No final data found for CO2 at WBB: "
            f"lgr_ugga in lin groupspace: {message[:-1]}."
        ) in caplog.text

    @pytest.mark.parametrize("sites", [["WBB", "SUG"], "all"])
    def test_a_site_with_no_data_warns_only_when_named(self, sites):
        def read(self, site, time_range=None, num_processes=1):
            if site.SID != "WBB":
                raise errors.ReaderError("no files")
            return TestNetworkGetObsErrors.frame(420.0).assign(SID=site.SID)

        net = Network(sites, "CO2")
        with (
            patch.object(Network, "_read_site_data", read),
            warnings.catch_warnings(record=True) as caught,
        ):
            warnings.simplefilter("always")
            obs = net.get_obs("2024-06-01")

        assert set(obs["SID"]) == {"WBB"}
        messages = [str(w.message) for w in caught]
        if sites == "all":
            assert messages == []
        else:
            assert len(messages) == 1
            assert "at SUG" in messages[0] and "no files" in messages[0]
            assert caught[0].category is errors.DroppedPollutantWarning
            assert caught[0].filename == __file__

    def test_named_sites_with_data_do_not_warn(self):
        net = Network(["WBB", "SUG"], "CO2")
        with (
            patch.object(
                Network,
                "_read_site_data",
                lambda self, site, time_range=None, num_processes=1: (
                    TestNetworkGetObsErrors.frame(420.0).assign(SID=site.SID)
                ),
            ),
            warnings.catch_warnings(),
        ):
            warnings.simplefilter("error")
            net.get_obs("2024-06-01")

    def test_no_readable_site(self):
        net = Network(["WBB", "SUG"], "CO2")
        with (
            patch.object(
                Network, "_read_site_data", side_effect=errors.ReaderError("none")
            ),
            pytest.raises(errors.ReaderError, match="No data found for CO2"),
        ):
            net.get_obs()

    def test_no_readable_site_says_why(self):
        """The error carries each site's reason, the first three of them (#285)."""

        def read(self, site, time_range=None, num_processes=1):
            raise errors.ReaderError(f"{site.SID} reason")

        net = Network(["WBB", "SUG", "CSP", "HPL"], "CO2")
        with (
            patch.object(Network, "_read_site_data", read),
            pytest.raises(errors.ReaderError) as excinfo,
        ):
            net.get_obs()

        assert str(excinfo.value) == (
            "No data found for CO2 in any site. WBB: WBB reason; SUG: SUG reason; "
            "CSP: CSP reason; and 1 more"
        )


class TestNetworkEmptyResult:
    """Files for the range with no rows in them: an empty table and a warning (#63)."""

    @staticmethod
    def read_data(rows_at=()):
        """Stand in for Site.read_data: rows at the sites named, none elsewhere."""

        def read_data(self, instruments, *args, **kwargs):
            times = pd.date_range("2024-03-04", periods=2 * (self.SID in rows_at))
            frame = pd.DataFrame(
                {"CO2d_ppm_cal": [420.0, 421.0][: len(times)]}, index=times
            )
            return {name: frame for name in instruments}

        return read_data

    def test_every_empty_site_warns_once(self):
        """The warning is Site.get_obs's: the network adds none of its own."""
        net = Network(["WBB", "SUG"], "CO2")
        with (
            patch.object(sites.Site, "read_data", self.read_data()),
            pytest.warns(errors.EmptyResultWarning) as caught,
        ):
            obs = net.get_obs("2024-03-04")

        assert len(obs) == 0
        messages = [str(w.message) for w in caught]
        assert [m.split(" (")[0] for m in messages] == [
            "No final data found for CO2 at WBB",
            "No final data found for CO2 at SUG",
        ]
        assert "(2024-03-04 00:00:00 to 2024-03-04 23:59:59.999999999)" in messages[0]
        assert "exist but hold no data in that range" in messages[0]

    def test_only_the_empty_site_warns(self):
        net = Network(["WBB", "SUG"], "CO2")
        with (
            patch.object(sites.Site, "read_data", self.read_data(rows_at={"SUG"})),
            pytest.warns(errors.EmptyResultWarning) as caught,
        ):
            obs = net.get_obs("2024-03-04")

        assert set(obs["SID"]) == {"SUG"}
        assert [str(w.message).split(" (")[0] for w in caught] == [
            "No final data found for CO2 at WBB"
        ]

    def test_mobile_only_network_returns_an_empty_table(self):
        """BUS01's files hold no rows in the range: no KeyError on its location (#250)."""
        with (
            patch.object(sites.Site, "read_data", self.read_data()),
            pytest.warns(errors.EmptyResultWarning),
        ):
            obs = Network(["BUS01"], "O3").get_obs("2024-03-04")

        assert len(obs) == 0
        assert {"SID", "Latitude_deg", "Longitude_deg", "zagl_m", "geometry"} <= set(
            obs.columns
        )


class TestNetworkRowOrder:
    """Rows on one timestamp keep the site order in every session, as Site.get_obs does (#74)."""

    def test_rows_on_one_timestamp_keep_the_site_order(self):
        """The default sort (quicksort) swaps tied rows; a stable one cannot."""
        times = pd.date_range("2024-06-01", periods=1000, freq="min", name="Time_UTC")

        def read_site_data(site, time_range=None, num_processes=1):
            return pd.DataFrame(
                {
                    "SID": site.SID,
                    "Latitude_deg": 40.7,
                    "Longitude_deg": -111.9,
                    "zagl": 1.0,
                    "instrument": "lgr_ugga",
                    "CO2d_ppm_cal": 420.0,
                },
                index=times,
            )

        net = Network(["WBB", "SUG"], "CO2")
        with patch.object(Network, "_read_site_data", side_effect=read_site_data):
            obs = net.get_obs()

        assert obs.index.is_monotonic_increasing
        assert obs["SID"].tolist() == ["WBB", "SUG"] * 1000

    def test_get_obs_builds_the_geodataframe(self):
        """Geometry is longitude, latitude in EPSG:4326, sorted by time."""

        def read_site_data(site, time_range=None, num_processes=1):
            lon = {"WBB": -111.85, "SUG": -111.9}[site.SID]
            times = pd.to_datetime(["2024-06-01 00:02", "2024-06-01 00:01"])
            return pd.DataFrame(
                {
                    "SID": site.SID,
                    "Latitude_deg": [40.7, 40.8],
                    "Longitude_deg": [lon, lon + 0.1],
                    "zagl": 1.0,
                    "instrument": "lgr_ugga",
                    "CO2d_ppm_cal": 420.0,
                },
                index=pd.Index(times, name="Time_UTC"),
            )

        net = Network(["WBB", "SUG"], "CO2")
        with patch.object(Network, "_read_site_data", side_effect=read_site_data):
            obs = net.get_obs()

        assert isinstance(obs, gpd.GeoDataFrame)
        assert obs.crs == "EPSG:4326"
        assert obs.index.is_monotonic_increasing
        assert obs.geometry.x.tolist() == obs["Longitude_deg"].tolist()
        assert obs.geometry.y.tolist() == obs["Latitude_deg"].tolist()


class TestReadSiteData:
    """One site's rows: concentrations, coordinates and height."""

    times = pd.date_range("2024-06-01", periods=2, freq="h", name="Time_UTC")

    def test_stationary_site_gets_its_configured_location(self):
        net = Network(["WBB"], "CO2")
        site = net.site_objects[0]
        data = {"lgr_ugga": pd.DataFrame({"CO2d_ppm_cal": [420.0, 421.0]}, self.times)}
        with patch.object(sites.Site, "read_data", return_value=data):
            obs = net._read_site_data(site)

        assert (obs["Latitude_deg"] == site.config["latitude"]).all()
        assert (obs["Longitude_deg"] == site.config["longitude"]).all()
        assert (obs["zagl_m"] == site.config["zagl"]).all()
        assert (obs["SID"] == "WBB").all()
        assert obs["CO2d_ppm_cal"].tolist() == [420.0, 421.0]

    def test_stationary_site_without_coordinates(self):
        net = Network(["WBB"], "CO2")
        site = net.site_objects[0]
        del site.config["latitude"]  # get_site hands out its own copy
        data = {"lgr_ugga": pd.DataFrame({"CO2d_ppm_cal": [420.0, 421.0]}, self.times)}
        with (
            patch.object(sites.Site, "read_data", return_value=data),
            pytest.raises(ValueError, match="missing latitude or longitude"),
        ):
            net._read_site_data(site)


class TestReadsThroughGetObs:
    """A network table is Site.get_obs's rows, plus SID, coordinates and zagl_m (#225)."""

    times = pd.date_range("2024-06-01", periods=3, freq="s", name="Time_UTC")

    def test_fixed_site_rows_equal_get_obs(self):
        site = get_site("WBB")
        frame = pd.DataFrame(
            {"CO2d_ppm_cal": [420.0, 421.0, 422.0], "Cavity_P_torr": 140.0},
            self.times,
        )
        with patch.object(sites.Site, "read_data", return_value={"lgr_ugga": frame}):
            rows = site.get_obs("CO2", time_range="2024-06-01")
            obs = Network(["WBB"], "CO2").get_obs("2024-06-01")

        assert list(obs.columns) == [
            *rows.columns,
            "SID",
            "Latitude_deg",
            "Longitude_deg",
            "zagl_m",
            "geometry",
        ]
        pd.testing.assert_frame_equal(obs[list(rows.columns)], rows)
        assert (obs["SID"] == "WBB").all()
        assert (obs["Latitude_deg"] == site.config["latitude"]).all()
        assert (obs["zagl_m"] == site.config["zagl"]).all()

    def test_mobile_site_rows_equal_get_obs(self):
        site = get_site("BUS01")

        def read_data(self, instruments, *args, **kwargs):
            instruments = [instruments] if isinstance(instruments, str) else instruments
            return {
                name: pd.DataFrame(
                    {"Latitude_deg": 40.7, "Longitude_deg": -111.9}
                    if name == "gps"
                    else {"O3_ppb": 40.0},
                    index=TestReadsThroughGetObs.times,
                )
                for name in instruments
            }

        with patch.object(sites.Site, "read_data", read_data):
            rows = site.get_obs("O3", time_range="2024-06-01")
            obs = Network(["BUS01"], "O3").get_obs("2024-06-01")

        assert len(rows) == len(obs) == len(self.times)
        assert (obs["SID"] == "BUS01").all()
        assert obs["zagl_m"].isna().all()  # BUS01 has no zagl in the config
        # SID sits after instrument, before the GPS columns, as it always did
        columns = list(obs.columns)
        assert columns.index("SID") == columns.index("instrument") + 1
        pd.testing.assert_frame_equal(
            obs.drop(columns=["SID", "zagl_m", "geometry"]),
            rows.drop(columns="geometry"),
        )

    def test_vehicle_with_only_raw_files_is_left_out(self, horel_dir):
        """BUS01's PM2.5 in a month with a raw esampler file and no finalized one."""
        write_h5(
            horel_dir / "uutrax" / "esampler" / "BUS01_2024_06_esampler.h5",
            {"EPOCHTIME": [JUNE, JUNE + 5], "PM25": [5.0, 6.0]},
        )
        with pytest.raises(errors.ReaderError, match="No data found for PM2.5 in any"):
            Network(["BUS01"], "PM2.5").get_obs("2024-06-01")

    def test_named_vehicle_with_only_raw_files_warns(self, horel_dir):
        write_h5(
            horel_dir / "uutrax" / "esampler" / "BUS01_2024_06_esampler.h5",
            {"EPOCHTIME": [JUNE, JUNE + 5], "PM25": [5.0, 6.0]},
        )
        real = sites.Site.read_data

        def read_data(self, instruments, *args, **kwargs):
            if self.SID == "BUS01":
                return real(self, instruments, *args, **kwargs)
            frame = pd.DataFrame(
                {"PM2.5_ugm3": [7.0]}, pd.DatetimeIndex(["2024-06-01"])
            )
            return {name: frame.rename_axis("Time_UTC") for name in instruments}

        net = Network(["SUG", "BUS01"], "PM2.5")
        with (
            patch.object(sites.Site, "read_data", read_data),
            pytest.warns(errors.DroppedPollutantWarning, match="leaves out BUS01"),
        ):
            obs = net.get_obs("2024-06-01")

        assert set(obs["SID"]) == {"SUG"}


class TestAvailabilityGroups:
    """Which archives get_availability looks in."""

    def groups_checked(self, monkeypatch, **network_kwargs) -> set[str]:
        calls = []

        def get_datafiles(self, group, level, time_range, file_pattern=None):
            calls.append(group)
            return []

        monkeypatch.setattr(instruments.Instrument, "get_datafiles", get_datafiles)
        Network(["TRX01"], "O3", **network_kwargs).get_availability(
            ["2016-01-01", "2016-01-02"], levels=["raw"]
        )
        return set(calls)

    def test_every_operating_group_without_a_group(self, monkeypatch):
        """TRX01 ozone is in both the lin and horel archives."""
        assert self.groups_checked(monkeypatch) == {"lin", "horel"}

    def test_only_the_named_group(self, monkeypatch):
        assert self.groups_checked(monkeypatch, group="horel") == {"horel"}


class TestAvailabilityLevels:
    """The levels get_availability checks."""

    def levels_checked(self, monkeypatch, levels) -> set[str]:
        calls = []

        def get_datafiles(self, group, level, time_range, file_pattern=None):
            calls.append(level)
            return []

        monkeypatch.setattr(instruments.Instrument, "get_datafiles", get_datafiles)
        Network(["WBB"], "CO2").get_availability(
            ["2024-06-01", "2024-06-02"], levels=levels
        )
        return set(calls)

    def test_a_level_as_a_string_is_one_level(self, monkeypatch):
        """A string is one level, not a sequence of letters (#173)."""
        assert self.levels_checked(monkeypatch, "final") == {"final"}
        assert self.levels_checked(monkeypatch, ["final"]) == {"final"}

    def test_an_unknown_level_string_is_named_whole(self):
        with pytest.raises(ValueError, match=r"Invalid level\(s\) \{'finl'\}"):
            Network(["WBB"], "CO2").get_availability(levels="finl")


def test_coverage_drops_rows_stamped_in_the_future(caplog):
    """A corrupt timestamp in the far future must not become a bin."""
    future = pd.Timestamp.now() + pd.Timedelta(days=400)
    data = pd.DataFrame(
        {
            "Time_UTC": [pd.Timestamp("2024-06-01 12:00"), future],
            "O3_ppb": [40.0, 41.0],
        }
    )
    datafile = MagicMock()
    datafile.parse.return_value = data
    instrument = MagicMock()
    instrument.standardize_data.side_effect = lambda group, data: data
    task = ("WBB", instrument, "lin", "raw", datafile, "O3", "D", TimeRange())

    with caplog.at_level(logging.WARNING, logger="uataq"):
        SID, level, bins, *_ = _datafile_coverage(task)

    assert (SID, level) == ("WBB", "raw")
    assert list(bins) == [pd.Period("2024-06-01", freq="D")]
    assert "after now" in caplog.text


@pytest.mark.parametrize(
    ("time_range", "days"),
    [
        # a row at a datetime stop is in the range, so its day is a bin (#241)
        (TimeRange(start="2024-06-01", stop=pd.Timestamp("2024-06-02")), 2),
        # a day string stops before the next midnight: one bin
        (TimeRange("2024-06-01"), 1),
    ],
)
def test_coverage_counts_a_row_at_the_stop(time_range, days):
    times = pd.to_datetime(["2024-06-01 12:00", "2024-06-02 00:00"])
    datafile = MagicMock()
    datafile.parse.return_value = pd.DataFrame({"Time_UTC": times, "O3_ppb": 40.0})
    instrument = MagicMock()
    instrument.standardize_data.side_effect = lambda group, data: data
    task = ("WBB", instrument, "lin", "raw", datafile, "O3", "D", time_range)
    assert len(_datafile_coverage(task)[2]) == days


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
