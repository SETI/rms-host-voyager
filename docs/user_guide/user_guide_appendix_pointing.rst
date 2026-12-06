===================================================
Appendix: Timing and Pointing of Voyager ISS Images
===================================================

The time and the pointing of a Voyager ISS image come from two sources that can disagree.
This appendix describes how they differ and why the host takes each from the source that
it does. :doc:`user_guide_geometry` states what the host does.

Terms
=====

FDS count
    The count of the Voyager Flight Data Subsystem clock, written "hhhhh:mm:ddd": an FDS
    hour of 48 minutes, an FDS minute of 48 seconds (0--59), and a tick of 60 ms
    (1--800). The count wraps every 65536 FDS hours, so the same count recurs in each
    *partition* of the clock. An image's number, such as C3450201, is its FDS hour and
    minute, 34502:01.

``STOP_TIME``
    The close of the shutter in UTC, as given by the PDS3 label and the supplemental
    index to 1/100 s. ``IMAGE_TIME`` in the raw image index is the same time to the
    second.

``SPACECRAFT_CLOCK_STOP_COUNT``
    The FDS count of the image, as given by the label and the supplemental index. It is
    "hhhhh:mm:001", the image number, for nearly every image.

C kernel
    The SPICE files ``vg1_*_version1_type1_iss_sedr.bc`` and
    ``vg2_*_version1_type1_iss_sedr.bc``, which give the orientation of each
    spacecraft's scan platform, and so of both cameras, as discrete records stamped in
    FDS ticks.

The difference between the two times
====================================

The SPICE clock kernel converts an FDS count to a time. The image's clock stop count
converts to a time that is typically a second after its ``STOP_TIME``. For many images
the count falls a whole number of FDS minutes later, such as 48, 96, 240, or 768 s, and
for a few it falls earlier, by as much as two hours. For C3450201, ``STOP_TIME`` is
1980-10-29T05:57:22.00, while its count, 34502:01:001, converts to 06:10:10.7, 768.7 s
later.

An image has at most one record in the C kernel, stamped at its own clock stop count.
A lookup by time near ``STOP_TIME`` returns the record nearest that time within the
lookup's tolerance. Where the count and ``STOP_TIME`` differ, that is often the record
of another image, sometimes no record at all, and the image's own only when no other
record lies nearer.

Why the host uses these sources
===============================

The record stamped at the image's count holds that image's pointing
--------------------------------------------------------------------

The C kernels were built by stamping each image's pointing at the image's FDS count
rather than at the close of its shutter. The contents of each record are right; its time
stamp is not. The host therefore finds the record by the count, and never by the time.

``STOP_TIME`` is the close of the shutter
-----------------------------------------

Near Voyager 1's closest approach to Saturn, an error in the time moves each moon by a
different amount, while an error in the pointing moves every body in the image together.
Fitting each moon's predicted lit disk to an image separately, using the image's own
record for the pointing, needs the same shift for every moon when the time is
``STOP_TIME``, and different shifts when the time is the count's. The host therefore
takes the time from ``STOP_TIME``, and from the count only when no label or index row
gives a time.

The label's clock count is the right one
----------------------------------------

Where the PDS3 label and the VICAR header give different clock counts, the header's is
usually one or two FDS minutes later, and the C kernels lack a record at the header's
count and hold the image's pointing at the label's. The label's count wins.

Consequences
============

A lookup of the C kernel by time, whether a call to ``ckgp`` at mid-exposure or a frame
such as a :class:`~oops.frame.SpiceType1Frame`, gives a neighboring image's pointing, or
none, for many of the images whose count and ``STOP_TIME`` differ. Geometry computed
from a neighboring image's pointing is wrong.
