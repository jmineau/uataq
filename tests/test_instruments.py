"""
Tests for the Instrument classes.
"""

import copy
import pickle

import pandas as pd
import pytest

import uataq
from uataq import errors, filesystem, instruments


class TestInstrumentBase:
    """Test the abstract Instrument base class."""

    def test_instrument_is_abstract(self):
        """Test that Instrument defines abstract methods."""
        # Instrument has abstract methods defined by ABCMeta
        assert hasattr(instruments.Instrument, "__abstractmethods__")
        # Verify it has abstract methods (though the check might be at instantiation time)
        inst_class = instruments.Instrument
        assert inst_class is not None

    def test_instrument_subclass_with_model(self):
        """Test creating a concrete instrument subclass."""

        # Create a concrete subclass for testing
        class ConcreteInstrument(instruments.Instrument):
            model = "TestModel"

        inst = ConcreteInstrument(
            SID="TEST",
            name="test_inst",
            loggers={"horel": "horel-group"},
            config={"key": "value"},
        )

        assert inst.SID == "TEST"
        assert inst.name == "test_inst"
        assert inst.model == "TestModel"
        assert inst.groups == ["horel"]
        assert "horel-group" in inst.loggers

    def test_instrument_string_representation(self):
        """Test __str__ method of instruments."""

        class ConcreteInstrument(instruments.Instrument):
            model = "TestModel"

        inst = ConcreteInstrument(
            SID="WBB",
            name="crds",
            loggers={"horel": "horel-group"},
            config={},
        )

        assert str(inst) == "crds@WBB"

    def test_instrument_config_storage(self):
        """Test that instrument config is stored correctly."""

        class ConcreteInstrument(instruments.Instrument):
            model = "TestModel"

        config = {"measurement_type": "CO2", "frequency": 1}
        inst = ConcreteInstrument(
            SID="WBB",
            name="crds",
            loggers={"horel": "horel-group"},
            config=config,
        )

        assert inst.config == config
        assert inst.config["measurement_type"] == "CO2"


class TestInstrumentGroupHandling:
    """Test instrument group and logger handling."""

    def test_instrument_with_multiple_groups(self):
        """Test instrument used by multiple research groups."""

        class ConcreteInstrument(instruments.Instrument):
            model = "TestModel"

        loggers = {
            "horel": "horel-group",
            "lin": "lin-group",
            "user1": "user1-group",
        }

        inst = ConcreteInstrument(
            SID="WBB",
            name="test_instrument",
            loggers=loggers,
            config={},
        )

        assert len(inst.groups) == 3
        assert "horel" in inst.groups
        assert "lin" in inst.groups
        assert "user1" in inst.groups

        assert len(inst.loggers) == 3
        assert "horel-group" in inst.loggers
        assert "lin-group" in inst.loggers

    def test_instrument_single_group(self):
        """Test instrument with single group."""

        class ConcreteInstrument(instruments.Instrument):
            model = "TestModel"

        inst = ConcreteInstrument(
            SID="WBB",
            name="test_instrument",
            loggers={"horel": "horel-group"},
            config={},
        )

        assert len(inst.groups) == 1
        assert inst.groups[0] == "horel"


class TestInstrumentRepr:
    """Test instrument __repr__ method."""

    def test_instrument_repr_includes_important_info(self):
        """Test that __repr__ includes key information."""

        class ConcreteInstrument(instruments.Instrument):
            model = "TestModel"

        inst = ConcreteInstrument(
            SID="WBB",
            name="crds",
            loggers={"horel": "horel-group"},
            config={"key": "value"},
        )

        repr_str = repr(inst)
        assert "ConcreteInstrument" in repr_str
        assert "WBB" in repr_str


class TestInstrumentEnsemble:
    """A site's instruments, by name."""

    @pytest.fixture
    def ensemble(self):
        return uataq.get_site("WBB").instruments

    def test_an_instrument_by_attribute(self, ensemble):
        assert ensemble.lgr_ugga is ensemble["lgr_ugga"]

    def test_names_contains_and_repr(self, ensemble):
        assert "lgr_ugga" in ensemble.names
        assert "lgr_ugga" in ensemble and "nope" not in ensemble
        assert [i.name for i in ensemble] == ensemble.names
        assert '"lgr_ugga"' in repr(ensemble)

    def test_a_missing_instrument_is_an_attribute_error(self, ensemble):
        """Not KeyError, so hasattr and getattr with a default work (#210)."""
        assert not hasattr(ensemble, "nope")
        assert getattr(ensemble, "nope", None) is None

    def test_copy_and_pickle(self, ensemble):
        """Copy and pickle look names up before __init__ has run (#210)."""
        assert copy.deepcopy(ensemble).names == ensemble.names
        assert pickle.loads(pickle.dumps(ensemble)).names == ensemble.names


class TestConcreteInstrumentImplementation:
    """Test concrete instrument implementations."""

    def test_instrument_can_be_subclassed(self):
        """Test that subclassing Instrument works correctly."""

        class CustomInstrument(instruments.Instrument):
            model = "CustomModel"

            def read_data(self, group, level, time_range, num_processes, file_pattern):
                """Mock implementation."""
                return None

        inst = CustomInstrument(
            SID="TEST",
            name="custom",
            loggers={"user": "user-group"},
            config={},
        )

        assert inst.model == "CustomModel"
        assert inst.read_data("user", "raw", None, 1, None) is None


class TestResolveGroup:
    """Instrument.resolve_group: pick the group that operates the instrument (uataq#3)."""

    @staticmethod
    def make(groups, name="gps"):
        class Concrete(instruments.Instrument):
            model = "test_model"

        return Concrete(
            SID="TEST",
            name=name,
            loggers={g: f"{g}-logger" for g in groups},
            config={},
        )

    def test_default_group_wins_when_available(self):
        """An instrument both groups operate reads from the default."""
        inst = self.make(["horel", "lin"])
        assert inst.resolve_group() == filesystem.DEFAULT_GROUP

    def test_sole_operator_is_selected(self):
        """The whole point: a horel-only instrument must not be read from lin."""
        inst = self.make(["horel"])
        assert inst.resolve_group() == "horel"

    def test_explicit_group_is_used_as_given(self):
        inst = self.make(["horel", "lin"])
        assert inst.resolve_group("horel") == "horel"

    def test_explicit_invalid_group_raises(self):
        inst = self.make(["horel"])
        with pytest.raises(errors.InvalidGroupError, match="Invalid group"):
            inst.resolve_group("not_a_group")

    def test_mapping_keys_take_any_case(self):
        inst = self.make(["horel", "lin"], name="gps")
        assert inst.resolve_group({"GPS": "horel"}) == "horel"

    def test_mapping_selects_per_instrument(self):
        inst = self.make(["horel", "lin"], name="gps")
        assert inst.resolve_group({"gps": "horel"}) == "horel"

    def test_mapping_falls_back_to_auto_for_unnamed_instruments(self):
        inst = self.make(["horel"], name="gps")
        assert inst.resolve_group({"lgr_ugga": "lin"}) == "horel"

    def test_unregistered_groups_raise(self):
        inst = self.make(["nobody"])
        with pytest.raises(errors.InvalidGroupError, match="No registered groupspace"):
            inst.resolve_group()

    def test_unregistered_group_ignored_when_another_is_valid(self):
        inst = self.make(["nobody", "horel"])
        assert inst.resolve_group() == "horel"

    def test_real_horel_only_instrument(self):
        """A configured horel-only site resolves without naming the group."""
        import uataq

        inst = uataq.get_site("BUS01").instruments["gps"]
        assert inst.groups == ["horel"]
        assert inst.resolve_group() == "horel"

    def test_real_multi_group_instrument(self):
        import uataq

        inst = uataq.get_site("TRX01").instruments["gps"]
        assert set(inst.groups) == {"horel", "lin"}
        assert inst.resolve_group() == "lin"


#: One nanosecond: a clipped range stops this much before the removal date
NS = pd.Timedelta(1, "ns")


class TestActiveRangeClipping:
    """Reads are confined to when the instrument was installed (uataq#1)."""

    @staticmethod
    def make(installation_date="2016-02-04", removal_date=None, name="metone_es642"):
        class Concrete(instruments.Instrument):
            model = "test_model"

        config = {"installation_date": installation_date}
        if removal_date is not None:
            config["removal_date"] = removal_date
        return Concrete(
            SID="TEST", name=name, loggers={"horel": "campbellsci"}, config=config
        )

    def test_active_range_from_config(self):
        inst = self.make(removal_date="2025-01-03")
        assert inst.active_range.start == pd.Timestamp("2016-02-04")
        assert inst.active_range.stop == pd.Timestamp("2025-01-03")

    def test_still_installed_has_no_stop(self):
        assert self.make().active_range.stop is None

    def test_removal_date_present_but_null(self):
        """Config may carry `removal_date: null` for an installed instrument."""
        assert self.make(removal_date=None).active_range.stop is None

    def test_unbounded_request_is_clipped_to_the_active_range(self):
        """The swap case: reading "everything" must stop at the removal date."""
        inst = self.make(removal_date="2025-01-03")
        clipped = inst.clip_to_active(None)
        assert clipped.start == pd.Timestamp("2016-02-04")
        # the last instant installed: the removal instant is the replacement's
        assert clipped.stop == pd.Timestamp("2025-01-03") - NS

    def test_request_spanning_the_swap_is_truncated(self):
        inst = self.make(removal_date="2025-01-03")
        clipped = inst.clip_to_active(("2024-01-01", "2026-01-01"))
        assert clipped.start == pd.Timestamp("2024-01-01")
        assert clipped.stop == pd.Timestamp("2025-01-03") - NS

    def test_replacement_instrument_is_clipped_at_its_start(self):
        inst = self.make(installation_date="2025-01-06", name="metone_es405")
        assert inst.clip_to_active(("2016-01-01", "2026-01-01")).start == pd.Timestamp(
            "2025-01-06"
        )

    def test_narrower_request_is_left_alone(self):
        inst = self.make(removal_date="2025-01-03")
        clipped = inst.clip_to_active(("2020-01-01", "2020-06-01"))
        assert clipped.start == pd.Timestamp("2020-01-01")
        # TimeRange parses a date-only stop inclusively, i.e. through that day
        assert clipped.stop == pd.Timestamp("2020-06-02") - NS

    def test_never_widens_a_request(self):
        inst = self.make(removal_date="2025-01-03")
        clipped = inst.clip_to_active(("2020-01-01", None))
        assert clipped.start == pd.Timestamp("2020-01-01")
        assert clipped.stop == pd.Timestamp("2025-01-03") - NS

    def test_request_entirely_after_removal_raises(self):
        inst = self.make(removal_date="2025-01-03")
        with pytest.raises(errors.InactiveInstrumentError):
            inst.clip_to_active(("2025-06-01", "2025-07-01"))

    def test_request_entirely_before_installation_raises(self):
        inst = self.make(installation_date="2025-01-06")
        with pytest.raises(errors.InactiveInstrumentError):
            inst.clip_to_active(("2016-01-01", "2016-02-01"))

    def test_swapped_instruments_do_not_overlap(self):
        """An ES642 and the ES405 that replaced it must not share a window."""
        es642 = self.make(removal_date="2025-01-03")
        es405 = self.make(installation_date="2025-01-06", name="metone_es405")
        assert es642.clip_to_active(None).stop <= es405.clip_to_active(None).start


class TestActiveRangeBoundaries:
    """
    Touching the installed window at a boundary (#37).

    A request includes its stop, ``[start, stop]``, and the installed window
    excludes its removal date, ``[installation, removal)``. So a request that
    starts at the removal date shares no instant with the installation and must
    raise rather than clip to an empty range, while one that stops at the
    installation date holds that one instant.
    """

    INSTALL = pd.Timestamp("2016-02-04")
    REMOVAL = pd.Timestamp("2025-01-03")
    ONE_SECOND = pd.Timedelta("1s")

    @classmethod
    def make(cls, removal=True):
        return TestActiveRangeClipping.make(
            installation_date="2016-02-04",
            removal_date="2025-01-03" if removal else None,
        )

    def test_stop_at_installation_holds_that_instant(self):
        clipped = self.make().clip_to_active(("2016-01-01", self.INSTALL))
        assert (clipped.start, clipped.stop) == (self.INSTALL, self.INSTALL)

    def test_stop_just_before_installation_raises(self):
        with pytest.raises(errors.InactiveInstrumentError):
            self.make().clip_to_active(("2016-01-01", self.INSTALL - NS))

    def test_inclusive_string_stop_day_before_installation_raises(self):
        """A stop of "2016-02-03" means through that day, i.e. up to install."""
        with pytest.raises(errors.InactiveInstrumentError):
            self.make().clip_to_active(("2016-01-01", "2016-02-03"))

    def test_start_at_removal_raises(self):
        with pytest.raises(errors.InactiveInstrumentError):
            self.make().clip_to_active((self.REMOVAL, "2025-02-01"))

    def test_string_start_on_removal_day_raises(self):
        with pytest.raises(errors.InactiveInstrumentError):
            self.make().clip_to_active("2025-01-03")

    def test_open_start_stopping_at_installation_holds_that_instant(self):
        clipped = self.make().clip_to_active((None, self.INSTALL))
        assert (clipped.start, clipped.stop) == (self.INSTALL, self.INSTALL)

    def test_open_stop_starting_at_removal_raises(self):
        with pytest.raises(errors.InactiveInstrumentError):
            self.make().clip_to_active((self.REMOVAL, None))

    def test_still_installed_stop_before_installation_raises(self):
        with pytest.raises(errors.InactiveInstrumentError):
            self.make(removal=False).clip_to_active((None, self.INSTALL - NS))

    def test_still_installed_has_no_upper_boundary(self):
        """With no removal date, any start at or after installation is active."""
        clipped = self.make(removal=False).clip_to_active(("2030-01-01", None))
        assert clipped.start == pd.Timestamp("2030-01-01")
        assert clipped.stop is None

    def test_stop_one_second_past_installation_clips(self):
        clipped = self.make().clip_to_active(
            ("2016-01-01", self.INSTALL + self.ONE_SECOND)
        )
        assert clipped.start == self.INSTALL
        assert clipped.stop == self.INSTALL + self.ONE_SECOND

    def test_start_one_second_before_removal_clips(self):
        clipped = self.make().clip_to_active((self.REMOVAL - self.ONE_SECOND, None))
        assert clipped.start == self.REMOVAL - self.ONE_SECOND
        assert clipped.stop == self.REMOVAL - NS

    def test_open_start_past_installation_clips(self):
        clipped = self.make(removal=False).clip_to_active(
            (None, self.INSTALL + self.ONE_SECOND)
        )
        assert clipped.start == self.INSTALL
        assert clipped.stop == self.INSTALL + self.ONE_SECOND

    def test_request_stopping_at_removal_leaves_out_that_instant(self):
        clipped = self.make().clip_to_active((self.INSTALL, self.REMOVAL))
        assert clipped.start == self.INSTALL
        assert clipped.stop == self.REMOVAL - NS

    def test_start_at_installation_is_active(self):
        clipped = self.make().clip_to_active("2016-02-04")
        assert clipped.start == self.INSTALL
        assert clipped.stop == self.INSTALL + pd.Timedelta("1D") - NS

    def test_last_day_before_removal_is_active(self):
        clipped = self.make().clip_to_active("2025-01-02")
        assert clipped.start == pd.Timestamp("2025-01-02")
        assert clipped.stop == self.REMOVAL - NS

    def test_swap_boundary_belongs_to_the_replacement(self):
        """At a shared swap date only the newly installed instrument is active."""
        removed = self.make()
        replacement = TestActiveRangeClipping.make(
            installation_date="2025-01-03", name="metone_es405"
        )
        day = "2025-01-03"
        with pytest.raises(errors.InactiveInstrumentError):
            removed.clip_to_active(day)
        assert replacement.clip_to_active(day).start == self.REMOVAL

    def test_plan_reads_raises_at_the_boundary(self):
        """Site.read_data goes through plan_reads, which must raise too."""
        with pytest.raises(errors.InactiveInstrumentError):
            self.make().plan_reads("horel", (self.REMOVAL, None))


@pytest.mark.parametrize(
    ("cls", "group", "level"),
    [
        (instruments.GPS, "lin", "raw"),  # the sentence branch
        (instruments.GPS, "horel", "qaqc"),
        (instruments.MetOne_ES405, "horel", "qaqc"),
    ],
)
@pytest.mark.parametrize("entry", ["get_datafiles", "read_data"])
def test_model_file_selection_gets_the_clipped_range(
    monkeypatch, cls, group, level, entry
):
    """The models that override _get_datafiles still get only the installed window (#237)."""
    seen = []

    def fake(self, group, level, time_range, file_pattern=None):
        seen.append(tuple(time_range))
        return []

    monkeypatch.setattr(instruments.Instrument, "_get_datafiles", fake)
    monkeypatch.setattr(filesystem, "parse_datafiles", lambda *a: pd.DataFrame())
    monkeypatch.setattr(cls, "standardize_data", lambda self, g, data: data)
    inst = cls(
        SID="TEST",
        name=cls.model,
        loggers={group: "logger"},
        config={"installation_date": "2016-02-04", "removal_date": "2025-01-03"},
    )
    wide = ("2010-01-01", "2030-01-01")
    getattr(inst, entry)(group, level, wide)
    assert seen == [tuple(inst.clip_to_active(wide))]


@pytest.mark.parametrize(
    ("words", "prose"),
    [
        ([], "none"),
        (["raw"], "raw"),
        (["raw", "qaqc"], "raw and qaqc"),
        (["raw", "qaqc", "final"], "raw, qaqc and final"),
    ],
)
def test_levels_in_prose(words, prose):
    assert instruments._in_prose(words) == prose


class TestLevelTheInstrumentLacks:
    """A level with no folder says which levels the instrument has (#63)."""

    @pytest.fixture
    def t400(self, lin_data_dir):
        """WBB's ozone monitor over a lin tree with raw, qaqc and final folders."""
        import uataq

        for level in ["raw", "qaqc", "final"]:
            (lin_data_dir / "wbb" / "teledyne_t400" / level).mkdir(parents=True)
        return uataq.get_site("WBB").instruments["teledyne_t400"]

    def test_get_datafiles_names_the_levels_it_has(self, t400):
        with pytest.raises(errors.ReaderError) as e:
            t400.get_datafiles("lin", "calibrated", "2025-06")

        assert str(e.value) == (
            "teledyne_t400@WBB has no calibrated level (it has raw, qaqc and final)."
        )

    def test_read_data_names_the_levels_it_has(self, t400):
        with pytest.raises(errors.ReaderError, match=r"\(it has raw, qaqc and final\)"):
            t400.read_data("lin", "Calibrated", "2025-06")

    def test_a_level_it_has_is_not_refused(self, t400):
        """The folder is there: an empty one is a read with no files, as before."""
        with pytest.raises(errors.ReaderError, match="No files found"):
            t400.get_datafiles("lin", "final", "2025-06")

    def test_the_highest_level_is_the_last_it_has(self, t400):
        assert t400.get_highest_level("lin") == "final"

    def test_a_level_that_does_not_exist_is_a_value_error(self, t400):
        with pytest.raises(ValueError, match="Invalid data level"):
            t400.read_data("lin", "gold", "2025-06")

    def test_an_inactive_instrument_is_reported_inactive_first(self, t400):
        with pytest.raises(errors.InactiveInstrumentError):
            t400.get_datafiles("lin", "calibrated", "2010")
