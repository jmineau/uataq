"""
Access to the UATAQ filesystem through ``DataFile`` and ``GroupSpace`` objects.

This module is internal: it is not in ``uataq.__all__`` and can change in any
release. Read data through :func:`uataq.read_data` and :func:`uataq.get_obs`.

The UATAQ subpackage operates on the idea that instrument data is collected
differently by each research group, despite potentially being from the same
site or instrument. Furthermore, the format in which data is written, and
therefore read, is dependent on the system that logged the data rather than the
instrument itself. To address this, UATAQ introduces a ``filesystem`` module
which consists of :class:`~uataq.filesystem.core.GroupSpace` and
:class:`~uataq.filesystem.core.DataFile` objects. The
:class:`~uataq.filesystem.core.GroupSpace` objects provide group-specific
methods for working with data from that group, while the
:class:`~uataq.filesystem.core.DataFile` objects handle the actual parsing of
the data files.

Each research group has its own module in ``groupspaces`` where group-specific
code is stored. Each group module must contain a subclass of
:class:`~uataq.filesystem.core.GroupSpace` and define
:class:`~uataq.filesystem.core.DataFile` subclasses for each file format that
the group uses.

All :class:`~uataq.filesystem.core.GroupSpace` objects are stored in the
:data:`~uataq.filesystem.groups` dictionary with the group name as the key.
"""

from uataq import errors

from . import groupspaces
from .core import (
    DataFile,
    GroupSpace,
    cpu_count,
    filter_datafiles,
    levels,
    list_files,
    parse_datafiles,
    worker_count,
)

#: The group a read prefers when it is not told which to use and the instrument
#: has several (see :meth:`uataq.instruments.Instrument.resolve_group`).
DEFAULT_GROUP: str = "lin"

#: The research groups' :class:`~uataq.filesystem.core.GroupSpace` objects, by name.
groups: dict[str, GroupSpace] = {
    "lin": groupspaces.lin.LinGroup(),
    "horel": groupspaces.horel.HorelGroup(),
}

#: Levels of data processing.
levels: dict


def get_group(group: str) -> str:
    """
    Get the group name.

    Parameters
    ----------
    group : str
        The group name.

    Returns
    -------
    str
        The group name.

    Raises
    ------
    uataq.errors.InvalidGroupError
        If no groupspace has that name.
    """
    if group not in groups:
        raise errors.InvalidGroupError(f"Invalid group: {group}")
    return group


__all__ = [
    "groupspaces",
    "DataFile",
    "GroupSpace",
    "cpu_count",
    "groups",
    "levels",
    "list_files",
    "filter_datafiles",
    "parse_datafiles",
    "worker_count",
]
