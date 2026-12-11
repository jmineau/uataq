"""
Group space adapters, each describing one research group's on-disk layout.

One module per group; ``uataq.filesystem.groups`` builds each group's
:class:`~uataq.filesystem.core.GroupSpace`.
"""

from . import horel, lin

__all__ = ["horel", "lin"]
