=====
Setup
=====

Installation
============

The package needs Python 3.11 or later and installs from PyPI:

.. code-block:: sh

   pip install rms-host-voyager

It brings in OOPS (``rms-oops``) and the readers that the host uses for PDS3 labels,
VICAR files, and PDS3 index tables.

SPICE kernels
=============

The geometry of every image comes from the Voyager SPICE kernels. The host reads them
through ``spicedb``, which is distributed with OOPS and finds them with two environment
variables:

``SPICE_PATH``
    The directory that holds the kernels, as a local path or a URL. If it is not set,
    ``$OOPS_RESOURCES/SPICE`` is used.

``SPICE_SQLITE_DB_NAME``
    The SQLite database that lists the kernels. If it is not set, ``SPICE.db`` in the
    ``SPICE_PATH`` directory is used.

The kernels and the database are the ones that OOPS itself uses. The
`rms-oops README <https://github.com/SETI/rms-oops#environment-variables>`_ describes
these variables and the ``SPICE`` directory of ``$OOPS_RESOURCES`` that holds them.

For both spacecraft, the host takes these kernels from the database:

- the scan platform C kernels;
- NAIF's merged trajectory of each spacecraft for the whole mission, the kernel sets
  ``VG1-SPK-CRUISE`` and ``VG2-SPK-CRUISE``;
- the ephemerides of each planetary encounter: for each planet a spacecraft passed, the
  kernel set whose name holds ``JUP``, ``SAT``, ``URA``, or ``NEP`` and that the database
  ranks highest, by load priority and then by release date;
- the instrument, frame, and spacecraft clock kernels.

The encounter ephemerides cover only a few weeks around each closest approach, while the
cameras imaged each planet for months before it, and the merged trajectories fill those
months. Where the encounter and planetary ephemerides cover a time, they take precedence
over the merged trajectories. So do ephemerides that were loaded before the host started,
such as those of another mission's host: the host loads them again after the merged
trajectories, keeping their order. If the database lacks either merged trajectory or the
ephemerides of an encounter, initialization fails with :exc:`ValueError`.

Registering the host
====================

The host classes import lazily. ``import host_voyager`` gives access to
:class:`~host_voyager.oops.iss.VoyagerISS` without importing OOPS until the class is
first used. Importing ``host_voyager.oops`` registers the host with
:class:`~oops.host.Host`, so that :meth:`oops.host.Host.from_file` recognizes a Voyager
ISS image:

.. code-block:: python

   import oops
   import host_voyager.oops

   obs = oops.Host.from_file('VGISS_6109/DATA/C34502XX/C3450201_GEOMED.IMG')

Initialization
==============

The first call to :meth:`~host_voyager.oops.iss.VoyagerISS.from_file` or
:meth:`~host_voyager.oops.iss.VoyagerISS.from_index` loads the kernels and defines the
cameras' fields of view. To choose the bodies that OOPS defines, or to use only the
kernels that existed before a given date, call
:meth:`~host_voyager.oops.iss.VoyagerISS.initialize` before opening the first image.
All of its arguments are keywords:

``planets``
    One planet number, from 1 for Mercury to 9 for Pluto, or a sequence of them. OOPS
    defines each planet named and its moons. None, the default, or 0 means all the
    planets.

``asof``
    A date, as text. The SPICE kernels are chosen from those released by that date.
    When a request for kernels finds none released by then, the request is made again
    without the date, except for the C kernels: a date before which no C kernel of a
    spacecraft had been released makes initialization fail with :exc:`ValueError`. None,
    the default, ignores the date.

``irregulars``
    True, the default, to define the irregular satellites too, False to leave them out.

This call defines only Saturn, planet 6, and its moons:

.. code-block:: python

   from host_voyager import VoyagerISS

   VoyagerISS.initialize(planets=(6,))

Later calls to :meth:`~host_voyager.oops.iss.VoyagerISS.initialize` have no effect.

Image files and indexes
=======================

Each image file, PDS3 label, or index is passed by its path or URL, so no environment
variable is needed to find it. A remote file is retrieved and cached when it is read.
