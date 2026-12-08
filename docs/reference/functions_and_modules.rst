Functions and modules
=====================

Each class and function has a page of its own. A class page lists its
attributes and methods, each with a page of its own, and links to what it
inherits from the classes it extends.

Reading data
------------

What each argument means is written once, on :doc:`/reference/input_parameters`.

.. currentmodule:: uataq

.. autosummary::
   :toctree: ../api
   :nosignatures:

   get_obs
   read_data
   get_recent_obs
   get_network_obs
   get_site
   laboratory
   Network

Sites and pollutant columns
---------------------------

The site objects :func:`get_site` returns, and the function that picks a
pollutant's columns out of a table.

.. currentmodule:: uataq.sites

.. autosummary::
   :toctree: ../api
   :nosignatures:

   Site
   MobileSite

.. currentmodule:: uataq.pollutants

.. autosummary::
   :toctree: ../api
   :nosignatures:

   concentration_columns

.. currentmodule:: uataq

Time ranges, errors and warnings
--------------------------------

The time range every reading function takes, and the errors and warnings a read
raises (the warning classes are what you filter).

.. autosummary::
   :toctree: ../api
   :recursive:

   errors
   timerange

SODAR
-----

Wind profiles from the horel group's SODAR stations, which are not UATAQ sites
and are read on their own.

.. autosummary::
   :toctree: ../api
   :recursive:

   sodar

Street View cars
----------------

The Google Street View cars' observations in Salt Lake City (2019 to 2020), a
campaign and not UATAQ sites, read on their own.

.. autosummary::
   :toctree: ../api
   :recursive:

   gsv

Internals
---------

These are not part of the public API (``uataq.__all__`` leaves them out): they
stay importable, but they can change in any release. They are how uataq finds
and parses the files: the configuration the sites are built from, the instrument
classes, each research group's archive (``uataq.filesystem``,
which is internal), the GPS helpers, and the ``uataq.network`` module (``Network``
itself is public; the module also holds the colors ``plot_availability`` uses).
You need these only to change uataq.

.. autosummary::
   :toctree: ../api
   :nosignatures:

   Laboratory

.. autosummary::
   :toctree: ../api
   :recursive:

   instruments
   network
   filesystem
   gps
