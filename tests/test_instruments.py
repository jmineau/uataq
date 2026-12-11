"""
Tests for the Instrument classes.
"""

import copy
import pickle

import pandas as pd
import pytest

import uataq
from uataq import errors, filesystem, instruments


def concrete(groups, name="crds", SID="WBB", config=None):
    """Make an instrument with one logger per group, named ``<group>-logger``."""

    class Concrete(instruments.Instrument):
        model = "test_model"

    return Concrete(
        SID=SID,
        name=name,
        loggers={g: f"{g}-logger" for g in groups},
        config=config or {},
    )


def test_an_instrument_knows_its_groups_and_loggers():
    inst = concrete(["horel", "lin"])
    assert inst.groups == ["horel", "lin"]
    assert inst.loggers == {"horel-logger", "lin-logger"}
    assert str(inst) == "crds@WBB"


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
        assert repr(ensemble) == (
            f"InstrumentEnsemble(SID='WBB', instruments={ensemble.names})"
        )

    def test_a_missing_instrument_is_an_attribute_error(self, ensemble):
        """Not KeyError, so hasattr and getattr with a default work (#210)."""
        assert not hasattr(ensemble, "nope")
        assert getattr(ensemble, "nope", None) is None

    def test_copy_and_pickle(self, ensemble):
        """Copy and pickle look names up before __init__ has run (#210)."""
        assert copy.deepcopy(ensemble).names == ensemble.names
        assert pickle.loads(pickle.dumps(ensemble)).names == ensemble.names


class TestResolveGroup:
    """Instrument.resolve_group: pick the group that operates the instrument (uataq#3)."""

    @staticmethod
    def make(groups, name="gps"):
        return concrete(groups, name=name, SID="TEST")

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


def installed(installation_date="2016-02-04", removal_date=None, name="metone_es642"):
    """Make an instrument installed from ``installation_date`` to ``removal_date``."""
    return concrete(
        ["horel"],
        name=name,
        SID="TEST",
        config={"installation_date": installation_date, "removal_date": removal_date},
    )


#: One nanosecond: a clipped range ends this much before the removal date
NS = pd.Timedelta(1, "ns")
T = pd.Timestamp
INSTALL = T("2016-02-04")
REMOVAL = T("2025-01-03")
SECOND = pd.Timedelta("1s")

#: A request includes its end, ``[start, end]``, and the installed window
#: excludes its removal date, ``[installation, removal)`` (#37). So a request
#: that starts at the removal date shares no instant with the installation and
#: raises (None) rather than clip to an empty range, while one that ends at the
#: installation date holds that one instant. Each row is the instrument's
#: (installation, removal), the request, and the clipped (start, end).
CLIPPING = [
    # An unbounded request ends at the removal date, so a swap does not overlap.
    # The last instant installed: the removal instant is the replacement's.
    ("2016-02-04", "2025-01-03", None, (INSTALL, REMOVAL - NS)),
    (
        "2016-02-04",
        "2025-01-03",
        ("2024-01-01", "2026-01-01"),
        (T("2024-01-01"), REMOVAL - NS),
    ),
    (
        "2025-01-06",
        None,
        ("2016-01-01", "2026-01-01"),
        (T("2025-01-06"), T("2026-01-02") - NS),
    ),
    # A narrower request is left alone; a date-only end runs through that day
    (
        "2016-02-04",
        "2025-01-03",
        ("2020-01-01", "2020-06-01"),
        (T("2020-01-01"), T("2020-06-02") - NS),
    ),
    ("2016-02-04", "2025-01-03", ("2020-01-01", None), (T("2020-01-01"), REMOVAL - NS)),
    ("2016-02-04", None, ("2030-01-01", None), (T("2030-01-01"), None)),
    # Entirely outside the window
    ("2016-02-04", "2025-01-03", ("2025-06-01", "2025-07-01"), None),
    ("2025-01-06", None, ("2016-01-01", "2016-02-01"), None),
    # At the installation date
    ("2016-02-04", "2025-01-03", ("2016-01-01", INSTALL), (INSTALL, INSTALL)),
    ("2016-02-04", "2025-01-03", (None, INSTALL), (INSTALL, INSTALL)),
    ("2016-02-04", "2025-01-03", ("2016-01-01", INSTALL - NS), None),
    ("2016-02-04", None, (None, INSTALL - NS), None),
    ("2016-02-04", "2025-01-03", ("2016-01-01", "2016-02-03"), None),
    (
        "2016-02-04",
        "2025-01-03",
        ("2016-01-01", INSTALL + SECOND),
        (INSTALL, INSTALL + SECOND),
    ),
    ("2016-02-04", None, (None, INSTALL + SECOND), (INSTALL, INSTALL + SECOND)),
    (
        "2016-02-04",
        "2025-01-03",
        "2016-02-04",
        (INSTALL, INSTALL + pd.Timedelta("1D") - NS),
    ),
    # At the removal date
    ("2016-02-04", "2025-01-03", (REMOVAL, "2025-02-01"), None),
    ("2016-02-04", "2025-01-03", (REMOVAL, None), None),
    ("2016-02-04", "2025-01-03", "2025-01-03", None),
    (
        "2016-02-04",
        "2025-01-03",
        (REMOVAL - SECOND, None),
        (REMOVAL - SECOND, REMOVAL - NS),
    ),
    ("2016-02-04", "2025-01-03", (INSTALL, REMOVAL), (INSTALL, REMOVAL - NS)),
    ("2016-02-04", "2025-01-03", "2025-01-02", (T("2025-01-02"), REMOVAL - NS)),
    # At a swap the date belongs to the replacement, installed that instant
    ("2025-01-03", None, "2025-01-03", (REMOVAL, T("2025-01-04") - NS)),
]


@pytest.mark.parametrize(("installation", "removal", "asked", "expected"), CLIPPING)
def test_a_read_is_clipped_to_the_installed_window(
    installation, removal, asked, expected
):
    """Reads are confined to when the instrument was installed (uataq#1)."""
    inst = installed(installation, removal)
    if expected is None:
        with pytest.raises(errors.InactiveInstrumentError):
            inst.clip_to_active(asked)
    else:
        assert tuple(inst.clip_to_active(asked)) == expected


def test_active_range_is_the_config_dates():
    assert tuple(installed(removal_date="2025-01-03").active_range) == (
        INSTALL,
        REMOVAL,
    )
    # `removal_date: null` is an instrument still installed
    assert tuple(installed().active_range) == (INSTALL, None)


def test_swapped_instruments_do_not_overlap():
    """An ES642 and the ES405 that replaced it must not share a window."""
    es642 = installed(removal_date="2025-01-03")
    es405 = installed("2025-01-06", name="metone_es405")
    _, removed = es642.clip_to_active(None)
    installed_from, _ = es405.clip_to_active(None)
    assert removed <= installed_from


def test_plan_reads_raises_at_the_boundary():
    """Site.read_data goes through plan_reads, which must raise too."""
    with pytest.raises(errors.InactiveInstrumentError):
        installed(removal_date="2025-01-03").plan_reads("horel", (REMOVAL, None))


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
