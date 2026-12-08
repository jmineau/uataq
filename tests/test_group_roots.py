"""
Tests for the group-space roots set by an environment variable.

``horel`` and ``lin`` both name their folders through ``core._env_dir``: the
variable is read when a name is used, and each name is a path under the root.
"""

import os

import pytest

from uataq.filesystem import core
from uataq.filesystem.groupspaces import horel, lin

HOME = core.HOME

#: (module, variable, default root, {name: path under the root})
GROUPS = [
    pytest.param(
        horel,
        "UATAQ_HOREL_DIR",
        os.path.join(HOME, "horel-group"),
        {
            "HOREL_DIR": "",
            "UUTRAX_DIR": "uutrax",
            "UUTRAX_PILOT_DIR": "uutrax_pilot",
            "MESOWEST_DIR": os.path.join("oper", "mesowest"),
        },
        id="horel",
    ),
    pytest.param(
        lin,
        "LINGROUP_MEASUREMENTS_DIR",
        os.path.join(HOME, "lin-group25", "measurements"),
        {
            "MEASUREMENTS_DIR": "",
            "CONFIG_DIR": os.path.join("pipeline", "config"),
            "DATA_DIR": "data",
        },
        id="lin",
    ),
]


def paths(module, names):
    return {name: getattr(module, name) for name in names}


@pytest.mark.parametrize(("module", "env", "default", "names"), GROUPS)
class TestGroupRoot:
    """The variable sets the group root, read when it is used."""

    def test_default_is_the_dedicated_space(
        self, monkeypatch, module, env, default, names
    ):
        monkeypatch.delenv(env, raising=False)
        assert paths(module, names) == {
            name: os.path.join(default, sub) if sub else default
            for name, sub in names.items()
        }

    def test_empty_variable_is_unset(self, monkeypatch, module, env, default, names):
        monkeypatch.setenv(env, "")
        root = next(name for name, sub in names.items() if not sub)
        assert getattr(module, root) == default

    def test_variable_moves_all_names(
        self, tmp_path, monkeypatch, module, env, default, names
    ):
        monkeypatch.setenv(env, str(tmp_path))
        assert paths(module, names) == {
            name: str(tmp_path / sub) if sub else str(tmp_path)
            for name, sub in names.items()
        }

    def test_set_after_import_takes_effect(
        self, tmp_path, monkeypatch, module, env, default, names
    ):
        """The names are not fixed at import: each read follows the variable."""
        name = next(n for n, sub in names.items() if sub)
        monkeypatch.delenv(env, raising=False)
        before = getattr(module, name)
        monkeypatch.setenv(env, str(tmp_path))
        moved = getattr(module, name)
        monkeypatch.delenv(env)
        assert (before, moved, getattr(module, name)) == (
            os.path.join(default, names[name]),
            str(tmp_path / names[name]),
            before,
        )

    def test_missing_directory_names_the_variable(
        self, tmp_path, monkeypatch, module, env, default, names
    ):
        monkeypatch.setenv(env, str(tmp_path / "nowhere"))
        with pytest.raises(FileNotFoundError, match=env) as err:
            getattr(module, next(iter(names)))
        assert "nowhere" in str(err.value)

    def test_names_are_listed(self, module, env, default, names):
        assert set(names) <= set(dir(module))

    def test_unknown_name_is_an_attribute_error(self, module, env, default, names):
        with pytest.raises(AttributeError):
            _ = module.NOT_A_NAME
