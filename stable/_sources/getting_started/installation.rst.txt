Installation
============

uataq reads the UATAQ data archive, and the archive lives on CHPC. So you
install and use uataq on CHPC. This page takes you from a fresh login to a
first read of real data in about five minutes.

Run the commands on a *login node*, the computer you land on when you ``ssh``
in. Login nodes are for light work: installing, editing, small reads. Bigger
jobs go to a compute node through *Slurm*, CHPC's job scheduler (see
:ref:`install-slurm`). If CHPC is new to you, start with
`CHPC's documentation <https://www.chpc.utah.edu/documentation/>`_.

What you need
-------------

* **A CHPC account.** The archive is stored in the Lin and Horel groups' spaces,
  and any CHPC account can read it: you do not need to be in either group.
* **Python 3.11 or newer.** The Python you get when you log in (``python3``) is
  version 3.6.8, which is too old, and ``pip install`` fails on it with an
  unhelpful error (see :ref:`install-errors`). Step 2 loads a newer Python from
  CHPC.

That is all. You do not set any environment variable: uataq already knows where
the archive is. (To read a copy of it, see :ref:`env-vars`.)

Install
-------

1. **Check that you can read the archive.**

   .. code-block:: bash

      ls /uufs/chpc.utah.edu/common/home/lin-group25/measurements/data

   You should see a folder for each site the lin group records (``asb``,
   ``csp``, ``dbk``, and so on through ``wbb``), and a few other folders that
   are not uataq sites. If you get an error instead, you do not have access
   yet. See `What you need`_.

2. **Load a newer Python.** CHPC installs its software as *modules*, and
   ``module load`` turns one on for your current session.

   .. code-block:: bash

      module load python
      python3 --version

   The second command should print ``Python 3.11`` or newer (``Python 3.11.3``
   in October 2026).

3. **Make a virtual environment.** A virtual environment is a folder with its
   own copy of Python and its own packages. What you install for uataq stays
   there and does not disturb anything else.

   .. code-block:: bash

      python3 -m venv ~/venvs/uataq
      source ~/venvs/uataq/bin/activate

   ``(uataq)`` now appears at the start of your prompt. The folder takes about
   0.4 GB. Keep it in your home directory, not in scratch: CHPC deletes scratch
   files that go unused for 60 days.

4. **Install uataq.** ``pip`` is Python's installer. uataq is not on PyPI (the
   usual package index), so you point pip at its GitHub repository. The
   tag at the end of the address (``@|release_tag|``) names a release, the newest
   when this page was written (:ref:`install-update` shows how to find a newer
   one).

   .. code-block:: bash

      pip install git+https://github.com/jmineau/uataq.git@|release_tag|

   pip prints a long list while it works (about two minutes). The last line
   that matters starts with ``Successfully installed``. A notice about a new
   pip release after it is harmless.

5. **Check that it reads real data.** This reads one day of CO2 from the WBB
   site (William Browning Building, on the University of Utah campus):

   .. code-block:: bash

      python -c "import uataq; print(uataq.get_obs('WBB', 'CO2', time_range='2025-06-02'))"

   It takes a couple of seconds and prints a table:

   .. code-block:: text

                           CO2d_ppm_cal  CO2d_ppm_raw instrument
      Time_UTC
      2025-06-02 00:00:01    431.852558      434.8026   lgr_ugga
      2025-06-02 00:00:11    431.612346      434.5594   lgr_ugga
      2025-06-02 00:00:21    431.812938      434.7615   lgr_ugga
      2025-06-02 00:00:30    431.939531      434.8889   lgr_ugga
      2025-06-02 00:00:40    432.130721      435.0815   lgr_ugga
      ...                           ...           ...        ...
      2025-06-02 23:59:20    429.260744      431.1932   lgr_ugga
      2025-06-02 23:59:29    429.139982      431.0713   lgr_ugga
      2025-06-02 23:59:39    429.083069      431.0138   lgr_ugga
      2025-06-02 23:59:49    429.033293      430.9635   lgr_ugga
      2025-06-02 23:59:59    429.157492      431.0887   lgr_ugga

      [8390 rows x 3 columns]

   If you see a table like this, the install works and you can read the
   archive. (The row count can change if the data are reprocessed.)
   ``import uataq`` alone is not a good test: it can succeed even when the
   archive is out of reach, so this step reads some data.

Next, read :doc:`/getting_started/first_data`.

Other Pythons
^^^^^^^^^^^^^

``module load python`` gives CHPC's default Python. Any version from 3.11 up
works. ``module spider python`` lists the others. The steps above were tried
with the modules ``python/3.11.3`` (the default), ``python/3.12.12``,
``python/3.13.5`` and ``python/3.14.5``. For 3.14.5, CHPC wants
``module load gcc/13.4.0 python/3.14.5``.

If you already use conda, make an environment with Python 3.11 or newer and
run step 4's ``pip install`` inside it. This works too, and the environment
takes 0.6 GB in ``~/.conda/envs``:

.. code-block:: bash

   module load miniforge3
   conda create -y -n uataq python=3.12
   conda activate uataq

Each time you log in
--------------------

Activate the environment before you use uataq:

.. code-block:: bash

   source ~/venvs/uataq/bin/activate

You do not need ``module load python`` again: the environment remembers which
Python it uses. If it ever stops working after CHPC changes its modules, delete
the folder (``rm -rf ~/venvs/uataq``) and redo steps 2 to 4.

.. _install-jupyter:

Use uataq in Jupyter
--------------------

CHPC runs Jupyter in your browser through
`Open OnDemand <https://ondemand.chpc.utah.edu>`_. To use your uataq environment
there, install Jupyter into it once:

.. code-block:: bash

   source ~/venvs/uataq/bin/activate
   pip install jupyterlab

It takes a minute or two and about 0.25 GB more. Then open the Jupyter app in
Open OnDemand, choose **Custom (Environment setup below)** as the Python version,
and enter these two lines in the environment setup box:

.. code-block:: bash

   module load python
   source ~/venvs/uataq/bin/activate

Your notebooks then run the environment's Python, with uataq. (The two lines
are CHPC's instructions for a custom environment; the environment itself was
tested up to a Jupyter kernel that imports uataq.)

.. _install-extras:

Plotting
--------

uataq itself does not draw anything except :meth:`Network.plot_availability`,
which needs matplotlib. Install uataq with the ``viz`` extra to get it (``pip``
needs the quotes around the name):

.. code-block:: bash

   pip install "uataq[viz] @ git+https://github.com/jmineau/uataq.git@|release_tag|"

Without it, ``plot_availability`` raises an ``ImportError`` that says so. If
uataq is already installed, ``pip install matplotlib`` is enough.

.. _install-update:

Update uataq, or pin a version
------------------------------

Step 4 names a release by its tag. Each release has a tag of the form
``vYYYY.M.PATCH``. `The releases page <https://github.com/jmineau/uataq/releases>`_
lists them, newest first. To update later, run step 4's command again with
``--upgrade`` (``pip install --upgrade git+...``) and the newest tag.

For results you will publish, keep the tag you installed and write the version
down. ``pip show uataq`` prints the version you have:

.. code-block:: bash

   pip show uataq

To try changes made since the last release, leave off the ``@`` and the tag.
That installs the code on the ``main`` branch, which these docs may not yet
describe (the version switcher in the header has a ``dev`` copy that does).

.. _install-slurm:

Use uataq in a Slurm job
------------------------

A login node is for light work, such as a year of one site's CO2 and CH4 at the
``final`` level (how long that takes: :ref:`large-reads`). For several years or
many sites, the ``raw`` level, or reads in several processes, write a job
script. The job only has to activate the environment:

.. code-block:: bash

   #!/bin/bash
   #SBATCH --account=lin-np
   #SBATCH --partition=lin-np
   #SBATCH --nodes=1
   #SBATCH --ntasks=1
   #SBATCH --mem=8G
   #SBATCH --time=00:30:00

   source ~/venvs/uataq/bin/activate
   python my_script.py

Save it as ``my_job.sh`` and submit it with ``sbatch my_job.sh``. ``lin-np`` is
the Lin group's own set of compute nodes. If ``sbatch`` refuses the account,
``mychpc batch`` lists the accounts and partitions you can use. See
`CHPC's Slurm guide <https://www.chpc.utah.edu/documentation/software/slurm.php>`_
for the rest.

.. _install-errors:

If something goes wrong
-----------------------

``pip install`` ends with ``FileNotFoundError: ... setup.py``
   You are on CHPC's system Python 3.6, which cannot install uataq. Run
   ``module load python``, delete the environment if you made it before that
   (``rm -rf ~/venvs/uataq``), and redo steps 2 to 4.

``FileNotFoundError`` naming ``LINGROUP_MEASUREMENTS_DIR`` or ``UATAQ_HOREL_DIR``
   See :ref:`env-vars`.

The ``ls`` in step 1, or the read in step 5, fails
   You are probably not on CHPC: the archive is only there. Log in to a CHPC
   login node (see `What you need`_) and run the step again.

The steps on this page were last checked in October 2026 on a Notchpeak login
node.
