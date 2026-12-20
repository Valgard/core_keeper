"""Read the objects and their positions out of a Core Keeper world file.

    uv run utils/world_file.py <n>.world.gzip                  # counts per object
    uv run utils/world_file.py <n>.world.gzip MapMarker --positions

Read-only, and exact where a byte scan is not: every object is taken from the
component arrays the file itself declares, so nothing that merely looks like an
object record is reported. Listed is what stands in the world, not what lies in
a chest or an inventory. What the file contains and why it is laid out this way
is docs/ck/savegame-formats.md.

The offsets inside a chunk are not in the file. They follow from the size of
every component beside an object, so one wrong size makes all of them wrong.
A game update can cause that in two ways, and both stop the run:

- A new type has a hash this tool does not know. The error names the hash;
  how to add it is above SAVED_TYPES.
- A known type has grown or shrunk. A pinned one keeps its hash, so this shows
  only in the data: the game zeroes the unused end of every array when it
  saves, and with a wrong size something else is found there.

A damaged file is refused where the damage shows in its structure. A flipped bit
in a value does not: the format has no checksum.
"""

import argparse
import re
import signal
import struct
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import brotli
from check_citation_drift import DEFAULT_DECOMPILE

MAGIC = b"DOTSBIN!"
FORMAT_VERSION = 77
# WorldVersionSerializedCD.CURRENT_VERSION of 1.3.1.3, the build the table is from.
KNOWN_WORLD_VERSION = 16

_CHUNK = 16384
_CHUNK_HEADER = 64
_CHUNK_DATA = _CHUNK - _CHUNK_HEADER
_MAX_ENTITIES = 128
_MAX_NAME = 61  # a FixedString64Bytes: two bytes of length, 61 of text, a zero
_NODE_HEADER = 72
_TYPE_INDEX = 0x1FFFFFFF  # the bit above marks a chunk component, of which no object has one

# The node ids of Unity.Entities' SerializeUtility.
_ARCHETYPES = "F5364E1CCB62466A9883F6F9554D4F0C"
_CHUNKS = "2EA7CE3325F04D7A84CEAB46790C628A"


class WorldFileError(Exception):
    """The file is not a world this module can read exactly."""


# --- The hash of a component type -------------------------------------------
#
# Unity identifies a type by a hash over its definition. Pugstorm pins most of
# the saved ones to a constant; the rest are derived here from what the
# decompile shows, so that the table below can be checked by reading it.

_MASK = (1 << 64) - 1
_PRIME = 1099511628211
_BASIS = 14695981039346656037


def _combine(value, other):
    return ((value ^ other) * _PRIME) & _MASK


def _hash_bytes(data):
    value = _BASIS
    for byte in data:
        value = _combine(value, byte)
    return value


def _hash_name(name, assembly, namespace=""):
    space = _combine(_BASIS, _hash_bytes(namespace.encode("utf-16-le"))) if namespace else _BASIS
    value = _combine(space, _hash_bytes(name.encode("utf-16-le")))
    return _combine(value, _hash_bytes(assembly.encode("utf-16-le")))


def _hash_struct(name, assembly, fields, namespace="", offsets=None):
    """`offsets` is for fields with a FieldOffset; the four bytes are the type version, 0."""
    value = _combine(_hash_name(name, assembly, namespace), _hash_bytes(bytes(4)))
    for index, field in enumerate(fields):
        part = _combine(field, index)
        if offsets:
            part = _combine(part, offsets[index])
        value = _combine(value, part)
    return value


def _primitive(name):
    return _hash_name(name, "mscorlib", "System")


_COMPONENTS = "Pug.ECS.Components"
_LOOTING = "LootingProgress.Components"
_MATH = "Unity.Mathematics"

_INT = _primitive("Int32")
_UINT = _primitive("UInt32")
_FLOAT = _primitive("Single")
_SBYTE = _primitive("SByte")
_SHORT = _primitive("Int16")
_LONG = _primitive("Int64")
_INT2 = _hash_struct("int2", _MATH, [_INT, _INT], _MATH)
_FLOAT2 = _hash_struct("float2", _MATH, [_FLOAT, _FLOAT], _MATH)
_UINT4 = _hash_struct("uint4", _MATH, [_UINT] * 4, _MATH)
_HASH128 = _hash_struct("Hash128", "Unity.Entities", [_UINT4], "Unity.Entities")
_GUID = _hash_struct(
    "Guid", "mscorlib", [_INT, _SHORT, _SHORT, *[_primitive("Byte")] * 8], "System"
)
_ADDRESS = _hash_struct("DataBlockAddress", "ScriptableData", [_GUID, _LONG, _LONG], "", [0, 0, 8])
_OBJECT_ID = _hash_name("ObjectID", "Pug.Base")
# These three are pinned, but to the hash of their definition, so either is right here.
_RECORD = _hash_struct("ObjectDataSerializedCD", _COMPONENTS, [_OBJECT_ID, _INT, _INT])
_CONTAINED = _hash_struct("ContainedObjectsSerializedBuffer", _COMPONENTS, [_RECORD])
_AUX_INDEX = _hash_struct("ContainedObjectsAuxIndexSerializedBuffer", _COMPONENTS, [_INT])
_CONDITION = _hash_struct("ConditionSerialized", _COMPONENTS, [_INT, _INT, _FLOAT, _FLOAT])
_LOOT_ID = _hash_name("LootProgressID", _LOOTING, _LOOTING)


# --- The types that stand beside an object ----------------------------------
#
# What the save job of 1.3.1.3 writes there (SerializeObjectJob), a few of
# Unity's and the game's own, and nothing else. To add one:
#
# 1. Search the decompile for OverrideTypeHash(<hash>uL). Found: _pinned, with
#    the value of ForcedMemoryOrdering as the order if the type has one.
# 2. Not found: the type is not pinned. Try the structs with "Serialized" in
#    their name that are new in this build with _derived until the hash is the
#    one from the error. Its fields go in order of declaration; an enum counts
#    by its name alone.
# 3. The size is that of the C# struct, alignment included, and 0 for an empty
#    one. A buffer takes the size of one element and buffer=True.
# 4. Run the tests with a decompile at hand. They compare every row with it.
#
# Not covered, since no row needs it: InternalBufferCapacity,
# MaximumChunkCapacity, TypeVersion, and the type flags that sort before the
# memory order (a field of type Entity, a non-empty enableable component).


@dataclass(frozen=True)
class SavedType:
    """One component type as the game declares it.

    `size` is that of the struct, `order` its place among the arrays of a chunk,
    and `pinned` says that the hash is a constant in the game's source.
    """

    name: str
    hash: int
    order: int
    size: int
    is_buffer: bool = False
    pinned: bool = True

    @property
    def slot(self):
        """What one entity takes in a chunk: a buffer is its header plus 128 bytes' worth."""
        return 16 + 128 // self.size * self.size if self.is_buffer else self.size


def _pinned(name, size, type_hash, order=None, buffer=False):
    return SavedType(name, type_hash, order or type_hash, size, buffer)


def _derived(name, size, fields, assembly=_COMPONENTS, namespace="", order=None, buffer=False):
    type_hash = _hash_struct(name, assembly, fields, namespace)
    return SavedType(name, type_hash, order or type_hash, size, buffer, pinned=False)


_OBJECT = _pinned("ObjectDataSerializedCD", 12, 1510908940499422986, 4854830781492898327)
_POSITION = _pinned("Translation", 12, 5560902727204706568, 11830366659655493054)
_NAME = _pinned("NameSerializedCD", 64, 18221140013894219486, 9923282613123898873)
_SERVER_GUID = _pinned("ServerGuidCD", 16, 13966412220673641327, 15786110304336860764)
_WORLD_VERSION = _pinned("WorldVersionSerializedCD", 4, 8017971940887369152, 3060899870865786024)

SAVED_TYPES = [
    _OBJECT,
    _POSITION,
    _NAME,
    _SERVER_GUID,
    _WORLD_VERSION,
    _pinned("ActiveEquipmentPresetSerializedCD", 4, 7474316307185981995, 8843759668018188945),
    _pinned("BreedStateSerializedCD", 4, 4485583542073257979, 18362501804100791937),
    _pinned("BreedToggleSerializedCD", 4, 3386982922340789878),
    _pinned("CharacterGuidSerializedCD", 16, 13551751101155193141, 15774323510541663350),
    _pinned("ClaimedByCharacterGuidSerializedCD", 16, 10437320314668727757, 2590167599983830990),
    _pinned("ClaimedByPlayerGuidSerializedCD", 16, 5201058450301913387, 1526787339524341736),
    _pinned("GrowingSerializedCD", 8, 4073445497772281464, 12343954618917922255),
    _pinned("HealthSerializedCD", 4, 9718905805775528276, 1933861636573918204),
    _pinned("HungerSerializedCD", 4, 5988274651001308395, 3874981196126545681),
    _pinned("LootTableSerializedCD", 4, 15506877059273323975, 10675777891542292791),
    _pinned("MountCommandStateSerialized", 4, 15613047479081964298),
    _pinned("PaintableObjectSerializedCD", 4, 1301047133137499053, 2406913203039094111),
    _pinned("PlayerGuidSerializedCD", 16, 13313812645501089251, 2238760741437376544),
    _pinned("PlayerSerializedCD", 16, 2024114433828824476, 16104261336207737813),
    _pinned("RotationSerializedCD", 12, 7953502142579949517, 14048376630969704601),
    _pinned("SnakeBossSegmentSerializedCD", 8, 9457240999318900283, 17952618990926802762),
    _pinned("SpawnPointCD", 12, 8528839500490394020, 2077958247423801706),
    # Tags: empty structs, which take no space in a chunk.
    _pinned("CustomSceneObjectSerializedCD", 0, 1820367538491280042, 13374821791400726150),
    _pinned("HasBeenDiscoveredSerializedCD", 0, 5806688351848277550, 12208087281339309002),
    _pinned("ScannedObjectSerializedCD", 0, 9865552183794383597, 14914280361071134031),
    _pinned("RemoveAfterSerialize", 0, 8089487776991448321),
    _pinned("Simulate", 0, 2308415037858323387),
    _pinned(
        "ConditionsSerializedBuffer", 16, 10190325920577701639, 6682437030782645294, buffer=True
    ),
    _pinned(
        "ContainedObjectsSerializedBuffer",
        12,
        8817826183114497276,
        4322402440950630264,
        buffer=True,
    ),
    _pinned(
        "ContainedObjectsAuxIndexSerializedBuffer",
        4,
        14567693678096925962,
        4323303741478397406,
        buffer=True,
    ),
    _pinned("DescriptionSerializedBuffer", 1, 2145835212504974577, buffer=True),
    _pinned("DropsLootSerializedBuffer", 8, 12149353869256961210, 2075879875591593823, buffer=True),
    _pinned("ModDataSerializedBuffer", 1, 10109926262566656105, buffer=True),
    _pinned("ModRecordSerializedBuffer", 24, 15738105327598314619, buffer=True),
    # 24 rather than 20 bytes: the address is built on two longs.
    _derived("MapMarkerCustomDataSerializedCD", 24, [_ADDRESS, _INT]),
    _derived("EquippedSaddleSerializedCD", 8, [_OBJECT_ID, _INT]),
    _derived("ImmunityZoneShapeSerializedCD", 20, [_INT2, _INT, _FLOAT, _FLOAT]),
    _derived("MoveeSerialized", 12, [_FLOAT2, _INT]),
    _derived("MoverOrchestratorSerialized", 8, [_SBYTE, _INT]),
    _derived("PlayerLastSessionSerializedCD", 16, [_HASH128]),
    _derived("LootProgressSerialized", 4, [_LOOT_ID], _LOOTING, _LOOTING),
    _derived("AffixSerializedBuffer", 24, [_CONDITION, _INT, _FLOAT], buffer=True),
    _derived("CraftingSlotByConsumedObjectsSerialized", 16, [_CONTAINED, _AUX_INDEX], buffer=True),
    _derived("CraftingSlotByRecipesSerialized", 4, [_INT], buffer=True),
    _derived("CraftingSlotTimerSerialized", 4, [_FLOAT], buffer=True),
    _derived("FilteringSerializedBuffer", 12, [_INT, _OBJECT_ID, _INT], buffer=True),
    _derived(
        "RemainingLootProgressBufferSerialized",
        16,
        [_INT, _CONTAINED],
        _LOOTING,
        _LOOTING,
        buffer=True,
    ),
]

_BY_HASH = {saved.hash: saved for saved in SAVED_TYPES}


# --- The file ---------------------------------------------------------------


@dataclass(frozen=True)
class SavedObject:
    """One object as the file holds it; `name` is empty where it has none."""

    object_id: int
    amount: int
    variation: int
    x: float
    y: float
    z: float
    name: str = ""


def _aligned(size):
    return (size + 63) & ~63


def _swapped(raw):
    """Unity writes a Hash128 with the two hex digits of every byte swapped."""
    return "".join(f"{byte & 15:x}{byte >> 4:x}" for byte in raw)


def _layout(saved_types):
    """The capacity of a chunk and the (type, start, end) of each array in it.

    As Unity computes it on load, for types without the flags named above
    SAVED_TYPES.
    """
    arrays = sorted((s for s in saved_types if s.size), key=lambda s: (s.is_buffer, s.order))
    sizes = [8, *(s.slot for s in arrays)]  # the entities themselves come first
    capacity = _CHUNK_DATA // sum(sizes)
    while sum(_aligned(size * capacity) for size in sizes) > _CHUNK_DATA:
        capacity -= 1
    capacity = min(capacity, _MAX_ENTITIES)
    starts, start = [], _aligned(8 * capacity)
    for saved in arrays:
        starts.append(start)
        start += _aligned(saved.slot * capacity)
    ends = [*starts[1:], _CHUNK_DATA]
    return capacity, list(zip(arrays, starts, ends, strict=True))


class World:
    """A decompressed world file, read on demand. Open one with `read`, which checks the header."""

    def __init__(self, raw):
        """Read the tables; `raw` is the decompressed file."""
        self._raw = raw
        nodes = self._nodes()
        for node in (_ARCHETYPES, _CHUNKS):
            if node not in nodes:
                raise WorldFileError("not a complete world file: a section is missing")
        self._archetypes = self._read_archetypes(*nodes[_ARCHETYPES])
        self._chunks = self._read_chunks(*nodes[_CHUNKS])

    def _nodes(self):
        """The data offset and size of every node, by id."""
        (start,) = struct.unpack_from("<q", self._raw, 104)
        found, pending, seen = {}, [0], set()
        while pending:
            at = start + pending.pop()
            if at in seen:
                raise WorldFileError("the file is damaged: its section table refers back to itself")
            seen.add(at)
            node_id = _swapped(self._raw[at + 8 : at + 24]).upper()
            size, sibling, children = struct.unpack_from("<iii", self._raw, at + 24)
            found[node_id] = struct.unpack_from("<qq", self._raw, at + 56)
            if sibling > 0:
                pending.append(sibling)
            if children:
                pending.append(at - start + (size or _NODE_HEADER))
        return found

    def _read_archetypes(self, at, _size):
        def take(fmt):
            nonlocal at
            values = struct.unpack_from(f"<{fmt}", self._raw, at)
            at += struct.calcsize(f"<{fmt}")
            return values

        hashes = take(f"{take('i')[0]}Q")
        archetypes = []
        for _ in range(take("i")[0]):
            entities, types = take("ii")
            archetypes.append((entities, [hashes[i & _TYPE_INDEX] for i in take(f"{types}i")]))
        return archetypes

    def _read_chunks(self, at, size):
        """Where the data of every chunk starts and its entity count, per archetype."""
        chunks = [[] for _ in self._archetypes]
        for start in range(at, at + size, _CHUNK):
            (archetype,) = struct.unpack_from("<i", self._raw, start)
            (count,) = struct.unpack_from("<i", self._raw, start + 16)
            chunks[archetype].append((start + _CHUNK_HEADER, count))
        return chunks

    def _rows(self, *wanted):
        """For every entity carrying all of `wanted`: its types' offsets in the file."""
        needed = {saved.hash for saved in wanted}
        rows = [
            (entities, hashes, chunks)
            for (entities, hashes), chunks in zip(self._archetypes, self._chunks, strict=True)
            if needed <= set(hashes)
        ]
        if unknown := {h for _, hashes, _ in rows for h in hashes} - _BY_HASH.keys():
            raise WorldFileError(
                "this tool does not know these types, so it cannot compute where anything beside "
                f"them lies: {', '.join(map(str, sorted(unknown)))}. How to add one is written "
                "above SAVED_TYPES in utils/world_file.py"
            )
        for entities, hashes, chunks in rows:
            capacity, arrays = _layout([_BY_HASH[h] for h in hashes])
            if entities != sum(count for _, count in chunks):
                raise WorldFileError(
                    f"an archetype declares {entities} entities, its chunks hold another number"
                )
            for start, count in chunks:
                if count > capacity or self._has_leftovers(start, count, arrays):
                    raise WorldFileError(
                        "a chunk does not have the layout computed for it, so the file is damaged "
                        "or one of these types has another size in this build: "
                        + ", ".join(saved.name for saved, _, _ in arrays)
                    )
                for slot in range(count):
                    yield {s: start + at + slot * s.slot for s, at, _ in arrays}

    def _has_leftovers(self, start, count, arrays):
        """Whether anything stands behind the last entity of an array.

        The game zeroes that space when it saves, so there is something only if
        an array does not lie where it was computed. A full chunk has next to
        no such space, but few archetypes have full chunks only.
        """
        for saved, begin, end in arrays:
            unused = start + begin + count * saved.slot
            if self._raw.count(0, unused, start + end) != start + end - unused:
                return True
        return False

    @property
    def guid(self):
        """The world's GUID, spelled the way its worldinfo spells it; None without one."""
        for row in self._rows(_SERVER_GUID):
            return _swapped(self._raw[row[_SERVER_GUID] : row[_SERVER_GUID] + 16])
        return None

    @property
    def version(self):
        """The version the game gave the world when it saved it; None without one."""
        for row in self._rows(_WORLD_VERSION):
            return struct.unpack_from("<i", self._raw, row[_WORLD_VERSION])[0]
        return None

    def objects(self):
        """Every object that has a position, in file order."""
        present = {h for _, hashes in self._archetypes for h in hashes}
        for saved, role in ((_OBJECT, "object"), (_POSITION, "position")):
            if saved.hash not in present:
                raise WorldFileError(
                    f"no {role} type: {saved.name} is not in this file, though every world has "
                    "objects. The build that wrote it probably uses another type"
                )
        for row in self._rows(_OBJECT, _POSITION):
            name = ""
            if _NAME in row:
                (length,) = struct.unpack_from("<H", self._raw, row[_NAME])
                if length > _MAX_NAME:
                    raise WorldFileError(f"the file is damaged: a name of {length} bytes")
                text = self._raw[row[_NAME] + 2 : row[_NAME] + 2 + length]
                name = text.decode(errors="replace")
            yield SavedObject(
                *struct.unpack_from("<iii", self._raw, row[_OBJECT]),
                *struct.unpack_from("<fff", self._raw, row[_POSITION]),
                name,
            )


def read(path):
    """Open a world file, compressed as the game writes it or already unpacked."""
    raw = Path(path).read_bytes()
    if not raw.startswith(MAGIC):
        try:
            raw = brotli.decompress(raw)
        except brotli.error as error:
            if raw.startswith(b"\x1f\x8b"):
                problem = "compressed with gzip, which the game accepts and this tool does not"
            else:
                problem = "cannot be unpacked: no world file, or one that is cut off or damaged"
            raise WorldFileError(f"{path}: {problem}") from error
    if not raw.startswith(MAGIC) or len(raw) < 152:
        raise WorldFileError(f"{path}: not a world file")
    (version,) = struct.unpack_from("<i", raw, 8)
    if version != FORMAT_VERSION:
        raise WorldFileError(f"{path}: format version {version}, only {FORMAT_VERSION} is known")
    try:
        return World(raw)
    except (struct.error, IndexError) as error:
        raise WorldFileError(f"{path}: cut off or damaged ({error})") from error


def object_names(decompile):
    """The game's ObjectID enum as {number: name}."""
    source = Path(decompile) / "Pug.Base.decompiled.cs"
    text = source.read_text(errors="replace")
    match = re.search(r"enum ObjectID\b[^{]*\{(.*?)\n\s*\}", text, re.S)
    if not match:
        raise WorldFileError(f"{source}: no ObjectID enum found")
    return {int(n): name for name, n in re.findall(r"(\w+) = (-?\d+)", match[1])}


def _wanted_ids(wanted, names):
    by_name = {name.casefold(): number for number, name in names.items()}
    ids = set()
    for item in wanted:
        number = int(item) if re.fullmatch(r"-?[0-9]+", item) else by_name.get(item.casefold())
        if number is None:
            raise WorldFileError(
                f"no ObjectID is called {item}"
                + ("" if names else "; without names, use its number")
            )
        ids.add(number)
    return ids


def _printable(name):
    """A name as one cell: a tab or line break in it would break the table."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in name)


def _warn(text):
    print(f"warning: {text}", file=sys.stderr)


def main(argv=None):
    """Print the counts, or with --positions one line per object."""
    parser = argparse.ArgumentParser(description="List the objects in a Core Keeper world file.")
    parser.add_argument("world", help="a worlds/<n>.world.gzip, or the same unpacked")
    parser.add_argument("object", nargs="*", help="ObjectID names or numbers; all without any")
    parser.add_argument("--positions", action="store_true", help="one line per object")
    parser.add_argument("--decompile", help=f"where the names are (default: {DEFAULT_DECOMPILE})")
    args = parser.parse_args(argv)
    try:
        names = {}
        if args.decompile or DEFAULT_DECOMPILE.is_dir():
            names = object_names(args.decompile or DEFAULT_DECOMPILE)
        else:
            _warn(f"no decompile at {DEFAULT_DECOMPILE}, so ids only")
        ids = _wanted_ids(args.object, names)
        world = read(args.world)
        found = [o for o in world.objects() if not ids or o.object_id in ids]
        guid, version = world.guid, world.version
    except (WorldFileError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"world {guid or 'without a GUID'}, {len(found)} object(s)", file=sys.stderr)
    if version is not None and version > KNOWN_WORLD_VERSION:
        _warn(
            f"world version {version} is newer than the {KNOWN_WORLD_VERSION} this tool was "
            "written for; objects kept under a new type would be missing"
        )
    if names and (foreign := sorted(ids - names.keys())):
        _warn(f"not in the game's ObjectID enum: {', '.join(map(str, foreign))}")
    if args.positions:
        print("id", "object", "amount", "variation", "x", "z", "name", sep="\t")
        for o in found:
            place = (f"{o.x:.9g}", f"{o.z:.9g}", _printable(o.name))
            print(o.object_id, names.get(o.object_id, ""), o.amount, o.variation, *place, sep="\t")
    else:
        counts = Counter(o.object_id for o in found)
        print("id", "object", "count", sep="\t")
        for number in sorted(counts.keys() | ids):
            print(number, names.get(number, ""), counts[number], sep="\t")
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # end quietly under `| head`
    sys.exit(main())
