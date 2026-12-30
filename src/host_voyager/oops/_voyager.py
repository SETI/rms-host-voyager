##########################################################################################
# host_voyager/oops/_voyager.py
##########################################################################################
"""The Voyager mission support of the host: the encounter timeline, the periods in which
the cameras imaged each planet, the kernels, and the Paths of the two spacecraft.

:class:`_Voyager` holds them for :class:`~host_voyager.VoyagerISS`, which calls it to
initialize the mission and to time its observations. :func:`_label_dict` gives
the times of a parsed PDS3 label as the text that the label writes.
"""

import datetime as dt
import os
import re

import julian
import spicedb
import cspyce
import oops

from oops.body import Body
from pdsparser import Pds3Label

# The planetary encounters, each running from its start time until the next one begins.
# Voyager 1 flew past Jupiter and Saturn, Voyager 2 past all four planets; the boundaries
# fall in the quiet cruise between encounters, so they serve both spacecraft.
TIMELINE = [
    {'UTC': '1979-01-06T00:00:00', 'target': 'JUPITER'},
    {'UTC': '1980-01-01T00:00:00', 'target': 'SATURN'},
    {'UTC': '1983-01-01T00:00:00', 'target': 'URANUS'},
    {'UTC': '1987-01-01T00:00:00', 'target': 'NEPTUNE'},
]

for _phase in TIMELINE:
    _phase['TDB'] = julian.tdb_from_tai(julian.tai_from_iso(_phase['UTC']))

_ALL_PLANETS = ['MERCURY', 'VENUS', 'EARTH', 'MARS', 'JUPITER', 'SATURN', 'URANUS',
                'NEPTUNE']

# The periods in which each spacecraft's cameras took the VGISS images, one for each
# encounter. A period runs from 30 days before the first image of the encounter to 30
# days after the last, by STOP_TIME in the raw image indexes, except that the two Saturn
# periods begin 30 days before the earliest of the images with no time, which take
# their time from the clock count. The periods cover every raw image. The FDS clock count
# recurs about every six years, in another clock partition, but for every image exactly
# one partition puts its count in one of these periods, the partition that the
# supplemental index gives, so the partition is always taken from these periods.
IMAGING_PERIODS = {
    1: [('1978-11-11', '1979-05-14'),       # Jupiter
        ('1980-02-19', '1981-01-14')],      # Saturn
    2: [('1979-03-16', '1979-08-15'),       # Jupiter
        ('1981-01-19', '1981-10-05'),       # Saturn
        ('1985-10-07', '1986-03-21'),       # Uranus
        ('1989-05-06', '1989-10-29')],      # Neptune
}

_IMAGING_PERIODS_TDB = {
    vgr: [tuple(julian.tdb_from_tai(julian.tai_from_iso(day)) for day in period)
          for period in periods]
    for (vgr, periods) in IMAGING_PERIODS.items()
}


class _Voyager:
    """An instance-free class to hold Voyager-specific parameters.

    Attributes:
        START_TIME (str): The start of the period covered, as an ISO date.
        STOP_TIME (str): The end of the period covered, as an ISO date.
        SPACECRAFT_IDS (dict[int, int]): The NAIF ID of each spacecraft, keyed by its
            number, 1 or 2.
        PATH_IDS (dict[int, str]): The ID of each spacecraft's registered Path, keyed by
            its number.
        ENCOUNTERS (dict[int, tuple[str, ...]]): The abbreviations of the planets each
            spacecraft encountered, as they appear in the names of its SP kernels.
        loaded_instruments (list[str]): The names of the instruments whose kernels have
            been loaded.
        initialized (bool): True after :meth:`initialize` has been called.
    """

    START_TIME = '1978-12-01'
    STOP_TIME  = '1989-10-02'

    SPACECRAFT_IDS = {1: -31, 2: -32}
    PATH_IDS       = {1: 'VOYAGER1', 2: 'VOYAGER2'}
    ENCOUNTERS     = {1: ('JUP', 'SAT'), 2: ('JUP', 'SAT', 'URA', 'NEP')}

    loaded_instruments = []
    initialized = False

    @staticmethod
    def initialize(planets=None, asof=None, irregulars=True):
        """Initialize the Voyager mission internals.

        Defines the Solar System bodies, furnishes the C kernels, the merged cruise
        trajectories (:meth:`_furnish_cruise_spks`) and the SP kernels of every encounter
        for both spacecraft, and defines the Paths of the spacecraft,
        :attr:`PATH_IDS`, relative to the Solar System barycenter. After the first call,
        later calls to this function are ignored.

        Parameters:
            planets (int | list[int], optional): The number of a
                planet, from 1 for Mercury to 9 for Pluto, or a sequence of such numbers,
                such as (6,) for Saturn alone, to pass to
                :meth:`~oops.Body.define_solar_system`, which defines each planet named
                and its moons. None or 0 means all.
            asof (str, optional): Only use SPICE kernels released on or before this date;
                None to ignore. A kind of kernel of which none was released by the date
                is selected as without a date.
            irregulars (bool, optional): True to include the irregular satellites; False
                otherwise.
        """

        if _Voyager.initialized:
            return

        # Make sure the leap seconds have been loaded
        oops.spice.load_leap_seconds()

        # The cruise trajectories go first: the encounter SP kernels cover only weeks
        # around each closest approach, while the cameras imaged each planet for months
        # before it, so these fill the gaps. The planetary and encounter kernels furnished
        # after them take precedence, the planetary ones over the planet barycenters that
        # NAIF merged into these files. Any already furnished are raised above them.
        _Voyager._furnish_cruise_spks(asof)

        Body.define_solar_system(_Voyager.START_TIME, _Voyager.STOP_TIME, asof=asof,
                                 planets=planets, irregulars=irregulars)

        spicedb.open_db()
        try:
            for vgr, naif_id in _Voyager.SPACECRAFT_IDS.items():
                _ = spicedb.furnish_ck(naif_id, asof=asof)
                for planet in _Voyager.ENCOUNTERS[vgr]:
                    _ = spicedb.furnish_spk(naif_id, name=f'%{planet}%', asof=asof)
        finally:
            spicedb.close_db()

        for vgr, path_id in _Voyager.PATH_IDS.items():
            _ = oops.path.SpicePath(f'VOYAGER {vgr}', path_id=path_id)

        _Voyager.initialized = True

    @staticmethod
    def _furnish_cruise_spks(asof):
        """Furnish the merged trajectory of each spacecraft, the kernel sets
        "VG1-SPK-CRUISE" and "VG2-SPK-CRUISE" of the spicedb database.

        The database records each file for its spacecraft alone, so :meth:`used_kernels`
        names it for the spacecraft, not for the planet barycenters it also holds. When
        at least one of them is new, every SP kernel file furnished before them, except a
        file of the two sets, is furnished again after them, in its own load order, so
        that it keeps precedence over them. When both were furnished already, no file is
        furnished again.

        Parameters:
            asof (str | None): Only use SPICE kernels released on or before this date;
                None to ignore. A kernel set of which none was released by the date is
                selected as without a date.

        Raises:
            ValueError: If the database lists no kernel of one of the two sets.
        """

        furnished = spicedb.FURNISHED_ABSPATHS['SPK']
        earlier = list(furnished)

        spicedb.open_db()
        try:
            for (vgr, naif_id) in _Voyager.SPACECRAFT_IDS.items():
                _ = spicedb.furnish_spk(naif_id, name=f'VG{vgr}-SPK-CRUISE', asof=asof)
        finally:
            spicedb.close_db()

        # spicedb skips a kernel that is already furnished, so the planetary kernels of a
        # Solar System that another host defined first would otherwise yield to the
        # planet barycenters in these files, even outside the Voyager mission. The files
        # are reloaded one at a time, in spicedb's list of the furnished files, rather
        # than through their spicedb records: one record can name several files, such as
        # an encounter's planetary and spacecraft files, and furnishing it again would
        # move both after a file loaded between them (issue 40).
        #
        # A cruise file that an earlier call furnished stays where it is, because
        # reloading it would raise it above the planetary kernels.
        if len(furnished) > len(earlier):       # a cruise SPK was added at the end
            cruise_names = {f'VG{vgr}-SPK-CRUISE' for vgr in _Voyager.SPACECRAFT_IDS}
            for abspath in earlier:
                records = spicedb.FURNISHED_INFO.get(os.path.basename(abspath), [])
                if any(record.kernel_name in cruise_names for record in records):
                    continue
                cspyce.unload(abspath)
                cspyce.furnsh(abspath)
                furnished.remove(abspath)
                furnished.append(abspath)

    @staticmethod
    def reset():
        """Reset the internal parameters.

        Can be useful for debugging.
        """

        _Voyager.loaded_instruments = []
        _Voyager.initialized = False

    @staticmethod
    def load_instruments(instruments=None, asof=None):
        """Furnish the instrument, frame and clock kernels of both spacecraft.

        Parameters:
            instruments (list[str], optional): The names of the instruments whose kernels
                to load. On the first call, 'ISS' is always included.
            asof (str, optional): Only use SPICE kernels released on or before this
                date; None to ignore. A kind of kernel of which none was released by the
                date is selected as without a date.
        """

        # Copy so that the caller's list is never modified
        instruments = [] if instruments is None else list(instruments)

        # Load the default instruments on the first pass
        if _Voyager.loaded_instruments == []:
            instruments += ['ISS']

        # Skip instruments that are already loaded, and duplicates
        instruments = [inst for inst in dict.fromkeys(instruments)
                       if inst not in _Voyager.loaded_instruments]

        # On later calls, return quickly if there's nothing to do
        if instruments == []:
            return

        spicedb.open_db()
        try:
            _ = spicedb.furnish_inst(list(_Voyager.SPACECRAFT_IDS.values()),
                                     inst=instruments, asof=asof)
        finally:
            spicedb.close_db()

        _Voyager.loaded_instruments += instruments

    @staticmethod
    def used_kernels(time, vgr, inst, return_all_planets=False, ck=True):
        """The kernels associated with a Voyager observation.

        Parameters:
            time (tuple[float, float]): A (start, stop) tuple of times in seconds TDB.
            vgr (int): The spacecraft number, 1 or 2.
            inst (str): A fragment of the instrument kernel's file name that identifies
                the instrument, such as "issna" or "isswa"; case is ignored.
            return_all_planets (bool, optional): Include kernels for all planets, not just
                the planet of the encounter containing the start time.
            ck (bool, optional): True (default) to include CK (pointing) kernels; False to
                exclude them, e.g. for an observation whose pointing came from a custom
                frame rather than SPICE, where any furnished CK is unrelated to how the
                observation was actually pointed.

        Returns:
            list[str]: The basenames of the furnished kernels that apply to the
            observation.
        """

        if return_all_planets:
            targets = _ALL_PLANETS
        else:
            targets = [_Voyager.encounter(time[0])]

        # The planet, its barycenter, and its moons
        bodies = []
        for target in targets:
            body = cspyce.bodn2c(target)
            bodies += [body // 100, body]
            bodies += getattr(Body, target + '_MOONS_LOADED', [])

        types = None
        if not ck:
            types = [t for t in spicedb.KERNEL_TYPE_SORT_ORDER if t != 'CK']

        # spicedb compares times in seconds TAI
        time_tai = tuple(julian.tai_from_tdb(t) for t in time)
        return spicedb.used_basenames(types=types, time=time_tai, inst=inst,
                                      sc=_Voyager.SPACECRAFT_IDS[vgr], bodies=bodies)

    @staticmethod
    def encounter(tdb):
        """The planet of the encounter containing a time.

        Parameters:
            tdb (float): The time in seconds TDB.

        Returns:
            str: "JUPITER", "SATURN", "URANUS" or "NEPTUNE". A time before the first
            encounter is assigned to Jupiter.
        """

        target = TIMELINE[0]['target']
        for phase in TIMELINE:
            if tdb >= phase['TDB']:
                target = phase['target']
        return target

    @staticmethod
    def sclk_ticks(vgr, count):
        """Encode a Voyager spacecraft clock count as SPICE clock ticks.

        The FDS clock wraps every 65536 FDS hours, so the same count recurs in each clock
        partition. The partition used is the one in which the count falls within one of
        the spacecraft's :data:`IMAGING_PERIODS`. The clock kernels must have been
        furnished, by :meth:`load_instruments`.

        Parameters:
            vgr (int): The spacecraft number, 1 or 2.
            count (str): The FDS count, "hhhhh:mm:ddd".

        Returns:
            float | None: The encoded clock ticks; None if the count falls within the
            imaging periods in no partition or in more than one.
        """

        naif_id = _Voyager.SPACECRAFT_IDS[vgr]
        inside = []
        for part in range(1, len(cspyce.scpart(naif_id)[0]) + 1):
            # cspyce raises ValueError or RuntimeError, depending on its error action
            try:
                ticks = cspyce.scencd(naif_id, f'{part}/{count}')
            except (ValueError, RuntimeError) as err:
                if 'SPICE(NOTINPART)' in str(err):
                    continue
                raise
            tdb = cspyce.sct2e(naif_id, ticks)
            if any(start <= tdb <= stop for (start, stop) in _IMAGING_PERIODS_TDB[vgr]):
                inside.append(ticks)

        return inside[0] if len(inside) == 1 else None

    @staticmethod
    def insert_exposure_sclk(obs, vgr):
        """Insert the spacecraft clock readings of an observation's exposure.

        The subfields `exposure_start_sclk`, `exposure_midtime_sclk` and
        `exposure_end_sclk` are the spacecraft clock at the start, the midtime and the end
        of the observation's own exposure, its times as built, after any override of the
        cadence or time shift. Each is the text that the SPICE routine sce2s gives for the
        time in seconds TDB, with the clock of the spacecraft, partition included, such as
        "2/34502:01:001". A subfield whose time the clock kernel does not cover, for
        which sce2s reports SPICE(VALUEOUTOFRANGE), is not inserted; each of the three is
        decided on its own. The clock kernels must have been furnished, by
        :meth:`load_instruments`.

        Parameters:
            obs (oops.Observation): The observation, which is given the subfields.
            vgr (int): The spacecraft number, 1 or 2.

        Raises:
            KeyError | RuntimeError: If the clock kernel of the spacecraft is not
                loaded; the type depends on the error action of cspyce.
        """

        naif_id = _Voyager.SPACECRAFT_IDS[vgr]
        times = {
            'exposure_start_sclk'  : obs.time[0],
            'exposure_midtime_sclk': obs.midtime,
            'exposure_end_sclk'    : obs.time[1],
        }
        for (key, tdb) in times.items():
            # cspyce raises ValueError or RuntimeError, depending on its error action;
            # only SPICE(VALUEOUTOFRANGE), a time outside every partition, is skipped
            try:
                sclk = cspyce.sce2s(naif_id, float(tdb))
            except (ValueError, RuntimeError) as err:
                if 'SPICE(VALUEOUTOFRANGE)' not in str(err):
                    raise
                continue
            obs.insert_subfield(key, sclk)


# The parts of the source text of a PDS3 sequence or set: a quoted string, a delimiter,
# or the text between them, in which a unit such as <KM/(S*S)> is one part of its
# value even if it holds parentheses
_SOURCE_TOKEN = re.compile(r'"[^"]*"|\'[^\']*\'|[(){},]|(?:[^"\'(){},<]|<[^>]*>)+')


def _label_dict(label, options):
    """The content of a parsed PDS3 label, every date and time as the label writes it.

    Parameters:
        label (Pds3Label): The parsed label. If it was parsed without the source text of
            its values, its content is parsed again, with sources True and the method
            and first_suffix of `options`, for that text.
        options (dict[str, Any]): The PDS3 options of the call, with the method.

    Returns:
        dict[str, Any]: The label as a dictionary, as the parser gives it, except that
        every value that the parser gives as a :class:`datetime.date`,
        :class:`datetime.time` or :class:`datetime.datetime`, at any depth and in a list
        or a set too, is the text that the label writes for it, character for
        character, such as "1996-06-03T17:05:38.015Z". A quoted time is the text inside
        its quotes. The "_source" entries are left out unless `options` gives sources
        True, and then each value has its entry, from the label parsed again if `label`
        lacks them. The parser's "_fmt", "_day" and "_sec" entries beside a time are
        kept.
    """

    sourced = label.dict
    if not any(key.endswith('_source') for key in sourced):
        sourced = Pds3Label(label.content, method=options['method'], sources=True,
                            first_suffix=options.get('first_suffix', True)).dict
    return _with_source_times(label.as_dict(), sourced,
                              keep=options.get('sources', False))


def _with_source_times(dict_, sourced, *, keep):
    """A dictionary of a PDS3 label with its dates and times as the label writes them.

    Parameters:
        dict_ (dict[str, Any]): The dictionary, or that of one object or group of it. It
            is not modified.
        sourced (dict[str, Any]): The same part of the label, parsed with sources True.
        keep (bool): True to keep the "_source" entries, each one taken from `sourced`
            where `dict_` lacks it.

    Returns:
        dict[str, Any]: A copy of `dict_` in which each value that holds a date or a time
        has it as the text of the "_source" entry of its key, and of the key without
        "_list" for the list beside a set. In a set, only the dates and times are
        replaced.
    """

    result = {}
    for (key, value) in dict_.items():
        if key.endswith('_source') and not keep:
            continue
        if isinstance(value, dict):
            value = _with_source_times(value, sourced[key], keep=keep)
        elif _has_time(value):
            name = key[:-5] if key.endswith('_list') and isinstance(value, list) else key
            text = sourced[name + '_source']
            if isinstance(value, (list, set)):
                text = _source_items(text)
            if isinstance(value, set):
                value = _source_set(value, dict_[key + '_list'], text)
            else:
                value = _source_value(value, text)
        result[key] = value
        source_key = key + '_source'
        if keep and source_key in sourced and source_key not in dict_:
            result[source_key] = sourced[source_key]
    return result


def _has_time(value):
    """True if a value of a parsed PDS3 label is a date or a time, or holds one.

    Parameters:
        value (Any): The value.

    Returns:
        bool: True for a :class:`datetime.date`, :class:`datetime.time` or
        :class:`datetime.datetime`, or a list or set that holds one at any depth.
    """

    if isinstance(value, (list, set)):
        return any(_has_time(item) for item in value)
    return isinstance(value, (dt.date, dt.time))


def _source_items(text):
    """The source text of each element of a PDS3 sequence or set.

    Parameters:
        text (str): The source text of the sequence or set, as the parser gives it, such
            as "(2005-001T00:00:00, 2005-002T00:00:00)". A value's unit, such as
            <KM/(S*S)>, is part of the text of its element.

    Returns:
        list: The text of each element, without surrounding blanks; a list of them for
        each inner sequence of a 2-D sequence.
    """

    stack = [[]]
    for token in _SOURCE_TOKEN.findall(text):
        if token in {'(', '{'}:
            stack.append([])
        elif token in {')', '}'}:
            items = stack.pop()
            stack[-1].append(items)
        elif token != ',' and token.strip():
            stack[-1].append(token.strip())
    return stack[0][0]


def _source_set(members, listed, texts):
    """A set of a parsed PDS3 label with each date and time in it as its source text.

    Parameters:
        members (set[Any]): The set, as the parser gives it.
        listed (list[Any]): The members of the set as the parser lists them beside it,
            in the order of the label and without their units.
        texts (list[str]): The source text of each member of `listed`, as
            :func:`_source_items` gives them.

    Returns:
        set[Any]: `members` with each date and time replaced by its source text. Every
        other member, such as a number with its unit, is the member of `members`.
    """

    times = {text for (item, text) in zip(listed, texts, strict=True) if _has_time(item)}
    return {item for item in members if not _has_time(item)} | times


def _source_value(value, source):
    """A value of a parsed PDS3 label with each date and time in it as its source text.

    Parameters:
        value (Any): The value, or a list of values, at any depth.
        source (str | list): The source text of the value, or that of each element of
            the list, as :func:`_source_items` gives them.

    Returns:
        Any: The value with each date and time replaced by its source text.
    """

    if isinstance(value, list):
        return [_source_value(item, text) for (item, text) in zip(value, source,
                                                                  strict=True)]
    if isinstance(value, (dt.date, dt.time)):
        return source
    return value

##########################################################################################
