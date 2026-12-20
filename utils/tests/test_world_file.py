"""Reading objects out of a synthetic world file.

The fixture writes every array at an offset spelled out as a number, taken from
real saves, and never asks `world_file` where something belongs. A fixture that
reused the layout computation would agree with it whatever it computed.
"""

import gzip
import re
import struct

import brotli
import pytest
import world_file
from check_citation_drift import DEFAULT_DECOMPILE

OBJECT = 1510908940499422986
TRANSLATION = 5560902727204706568
NAME = 18221140013894219486
SIMULATE = 2308415037858323387
SCENE_TAG = 1820367538491280042
SCANNED = 9865552183794383597
SERVER_GUID = 13966412220673641327
HEALTH = 9718905805775528276
WORLD_VERSION = 8017971940887369152
CONDITIONS = 10190325920577701639
GROWING = 4073445497772281464
DROPS_LOOT = 12149353869256961210
# Not pinned in the game; the value is the one found in real files.
MARKER_ICON = 11449595106796930770
UNKNOWN = 123456789

NODE_WORLD = "E9FDFDEB4775443ABB236D4858232894"
NODE_ARCHETYPES = "F5364E1CCB62466A9883F6F9554D4F0C"
NODE_CHUNKS = "2EA7CE3325F04D7A84CEAB46790C628A"


def _swapped(text):
    return bytes(int(text[i + 1] + text[i], 16) for i in range(0, 32, 2))


def _node(node_id, size, next_sibling, children, offset, length):
    head = struct.pack("<Q16siii", 0, _swapped(node_id), size, next_sibling, children)
    return (head + bytes(4) + struct.pack("<qiiqq", -1, 0, 0, offset, length)).ljust(size, b"\0")


def chunk(archetype, count, arrays, first_entity=0):
    """One chunk; `arrays` maps an offset behind the chunk header to its bytes."""
    body = bytearray(16384)
    struct.pack_into("<i", body, 0, archetype)
    struct.pack_into("<i", body, 16, count)
    for slot in range(count):
        struct.pack_into("<ii", body, 64 + 8 * slot, first_entity + slot, 1)
    for offset, data in arrays.items():
        body[64 + offset : 64 + offset + len(data)] = data
    return bytes(body)


def world(archetypes, chunks, version=77):
    """A decompressed world file; `archetypes` is [(entity count, [type hash])]."""
    types = list(dict.fromkeys(h for _, hashes in archetypes for h in hashes))
    table = struct.pack("<i", len(types)) + b"".join(struct.pack("<Q", h) for h in types)
    table += struct.pack("<i", len(archetypes))
    for count, hashes in archetypes:
        table += struct.pack("<ii", count, len(hashes))
        table += b"".join(struct.pack("<i", types.index(h)) for h in hashes)
    data = table + b"".join(chunks)
    nodes_at = 152 + len(data)
    nodes = _node("0" * 32, 72, -1, 1, -1, 0)
    nodes += _node(NODE_WORLD, 72, -1, 2, -1, 0)
    nodes += _node(NODE_ARCHETYPES, 80, 224, 0, 152, len(table))
    nodes += _node(NODE_CHUNKS, 80, -1, 0, 152 + len(table), 16384 * len(chunks))
    header = bytearray(152)
    struct.pack_into("<8sii", header, 0, b"DOTSBIN!", version, 152)
    struct.pack_into("<qi", header, 104, nodes_at, len(nodes))
    return bytes(header) + data + nodes


def records(*rows):
    """Object records: (id, amount, variation) each."""
    return b"".join(struct.pack("<iii", *row) for row in rows)


def positions(*rows):
    """Positions: (x, y, z) each."""
    return b"".join(struct.pack("<fff", *row) for row in rows)


@pytest.fixture
def save(tmp_path):
    """Write a world file and return its path."""

    def write(raw, compress=True):
        path = tmp_path / "0.world.gzip"
        path.write_bytes(brotli.compress(raw, quality=1) if compress else raw)
        return path

    return write


def test_plain_objects_have_their_position_1536_behind_the_record(save):
    """Object and position arrays adjoin: 128 entities of 12 bytes."""
    raw = world(
        [(2, [OBJECT, TRANSLATION, SIMULATE])],
        [
            chunk(
                0,
                2,
                {
                    1024: records((2200, 1, 0), (5606, 1, 3)),
                    2560: positions((4, 0, -7), (1.5, 0, 2)),
                },
            )
        ],
    )

    found = list(world_file.read(save(raw)).objects())

    assert [(o.object_id, o.amount, o.variation) for o in found] == [(2200, 1, 0), (5606, 1, 3)]
    assert [(o.x, o.y, o.z) for o in found] == [(4, 0, -7), (1.5, 0, 2)]


def test_a_player_marker_has_its_position_12800_behind_the_record(save):
    """Name and icon lie between: 128 x (12 + 64 + 24)."""
    name = struct.pack("<H", 4) + b"Zinn"
    raw = world(
        [(1, [MARKER_ICON, NAME, OBJECT, TRANSLATION, SIMULATE])],
        [
            chunk(
                0, 1, {1024: records((2402, 1, 0)), 2560: name, 13824: positions((57.5, 0, 348.75))}
            )
        ],
    )

    (marker,) = world_file.read(save(raw)).objects()

    assert (marker.object_id, marker.x, marker.z, marker.name) == (2402, 57.5, 348.75, "Zinn")


def test_an_entity_that_looks_like_a_marker_is_not_reported(save):
    """Entity 2402 at the end of a chunk reads (2402, 1, 0) to a byte scan."""
    body = chunk(0, 1, {1024: records((2200, 1, 0)), 2560: positions((0, 0, 0))}, first_entity=2402)
    raw = world([(1, [OBJECT, TRANSLATION])], [body])
    assert raw.count(struct.pack("<iii", 2402, 1, 0)) == 1

    assert [o.object_id for o in world_file.read(save(raw)).objects()] == [2200]


def test_a_buffer_lowers_the_capacity_and_moves_every_array(save):
    """Entity 8 + health 4 + object 12 + position 12 + conditions 144 = 180 bytes."""
    raw = world(
        [(1, [HEALTH, OBJECT, TRANSLATION, CONDITIONS])],
        # 90 entities fit: 768 entity, 384 health, 1088 object, then the position.
        [chunk(0, 1, {1152: records((2201, 1, 0)), 2240: positions((9, 0, 9))})],
    )

    (found,) = world_file.read(save(raw)).objects()

    assert (found.object_id, found.x, found.z) == (2201, 9, 9)


def test_padding_can_cost_an_entity(save):
    """86 entities fit by division, but their padded arrays take 16384 bytes; 85 fit."""
    raw = world(
        [(1, [HEALTH, OBJECT, TRANSLATION, GROWING, DROPS_LOOT])],
        [chunk(0, 1, {1088: records((5606, 1, 0)), 2112: positions((3, 0, 8))})],
    )

    (found,) = world_file.read(save(raw)).objects()

    assert (found.object_id, found.x, found.z) == (5606, 3, 8)


@pytest.mark.parametrize(("count", "fits"), [(90, True), (91, False)])
def test_a_full_chunk_is_read_and_an_overfull_one_refused(save, count, fits):
    """The capacity is 90 with these components."""
    arrays = {1152: records(*[(2201, 1, 0)] * 90), 2240: positions(*[(9, 0, 9)] * 90)}
    raw = world([(count, [HEALTH, OBJECT, TRANSLATION, CONDITIONS])], [chunk(0, count, arrays)])
    objects = world_file.read(save(raw)).objects()

    if fits:
        assert len(list(objects)) == 90
    else:
        with pytest.raises(world_file.WorldFileError, match="layout"):
            list(objects)


def test_the_objects_of_one_kind_can_span_chunks(save):
    """Every chunk of an archetype counts, in the order of the file."""
    raw = world(
        [(2, [OBJECT, TRANSLATION])],
        [chunk(0, 1, {1024: records((i, 1, 0)), 2560: positions((i, 0, 0))}) for i in (7, 8)],
    )

    assert [(o.object_id, o.x) for o in world_file.read(save(raw)).objects()] == [(7, 7), (8, 8)]


def test_a_name_is_utf_8(save):
    """Its length counts bytes, not letters."""
    text = "Süd".encode()
    arrays = {1024: records((2402, 1, 0)), 2560: struct.pack("<H", len(text)) + text}
    raw = world([(1, [NAME, OBJECT, TRANSLATION])], [chunk(0, 1, arrays)])

    (found,) = world_file.read(save(raw)).objects()

    assert found.name == "Süd"


def test_tags_take_no_space(save):
    """An echo marker up to world version 12 lies like a plain object."""
    raw = world(
        [(1, [OBJECT, TRANSLATION, SCENE_TAG, SIMULATE])],
        [chunk(0, 1, {1024: records((2402, 1, 34)), 2560: positions((267, 0, 606))})],
    )

    (found,) = world_file.read(save(raw)).objects()

    assert (found.variation, found.z) == (34, 606)


def test_an_unknown_type_beside_an_object_is_an_error_that_names_it(save):
    """Its size is unknown, so every offset in the chunk would be a guess."""
    raw = world([(1, [OBJECT, TRANSLATION, UNKNOWN])], [chunk(0, 1, {})])

    with pytest.raises(world_file.WorldFileError, match=str(UNKNOWN)):
        list(world_file.read(save(raw)).objects())


def test_an_unknown_type_elsewhere_does_not_matter(save):
    """Archetypes without objects are never laid out."""
    raw = world(
        [(1, [UNKNOWN]), (1, [OBJECT, TRANSLATION])],
        [chunk(0, 1, {}), chunk(1, 1, {1024: records((2200, 1, 0)), 2560: positions((1, 0, 1))})],
    )

    assert [o.object_id for o in world_file.read(save(raw)).objects()] == [2200]


def test_scan_records_without_a_position_are_not_objects(save):
    """They note that something was scanned, not that it stands somewhere."""
    raw = world(
        [(1, [OBJECT, SCANNED]), (1, [OBJECT, TRANSLATION])],
        [
            chunk(0, 1, {1024: records((3003, 1, 0))}),
            chunk(1, 1, {1024: records((2200, 1, 0)), 2560: positions((1, 0, 1))}),
        ],
    )

    assert [o.object_id for o in world_file.read(save(raw)).objects()] == [2200]


@pytest.mark.parametrize("known", [OBJECT, TRANSLATION])
def test_a_world_without_the_object_or_position_type_is_an_error(save, known):
    """A build that replaces one of the two must not read as an empty world."""
    raw = world([(1, [known, UNKNOWN])], [chunk(0, 1, {})])

    with pytest.raises(world_file.WorldFileError, match=r"no (object|position) type"):
        list(world_file.read(save(raw)).objects())


def test_data_behind_the_last_entity_means_a_wrong_size(save):
    """The game zeroes that space on save, so something there belongs to an array.

    Here the position sits where it would if the record had grown by four
    bytes, which is how a pinned type changes: under the same hash.
    """
    raw = world(
        [(1, [OBJECT, TRANSLATION])],
        [chunk(0, 1, {1024: records((2200, 1, 0)), 3072: positions((4, 0, -7))})],
    )

    with pytest.raises(world_file.WorldFileError, match="ObjectDataSerializedCD, Translation"):
        list(world_file.read(save(raw)).objects())


def test_a_gzip_world_is_refused_by_name(tmp_path):
    """The game still accepts one; this tool does not, and says so."""
    path = tmp_path / "0.world.gzip"
    path.write_bytes(gzip.compress(world([], [])))

    with pytest.raises(world_file.WorldFileError, match="compressed with gzip"):
        world_file.read(path)


def test_an_entity_count_that_disagrees_with_the_chunks_is_an_error(save):
    """Otherwise a damaged file would come out as a shorter list."""
    raw = world([(2, [OBJECT, TRANSLATION])], [chunk(0, 1, {})])

    with pytest.raises(world_file.WorldFileError, match="2 entities"):
        list(world_file.read(save(raw)).objects())


def test_the_world_guid_is_spelled_as_worldinfo_spells_it(save):
    """On disk the two hex digits of every byte are swapped."""
    guid = "c9ade5c554baa1c71d353eb9bc94dfe8"
    raw = world([(1, [SERVER_GUID])], [chunk(0, 1, {1024: _swapped(guid)})])

    assert world_file.read(save(raw)).guid == guid


def test_an_already_decompressed_file_is_read_too(save):
    """The magic decides, not the file name."""
    raw = world([(1, [OBJECT, TRANSLATION])], [chunk(0, 1, {1024: records((2200, 1, 0))})])

    assert len(list(world_file.read(save(raw, compress=False)).objects())) == 1


@pytest.mark.parametrize("raw", [b"", b"not a world", b"DOTSBIN!"])
def test_something_else_is_refused(save, raw):
    """Empty, foreign and cut off after the magic."""
    with pytest.raises(world_file.WorldFileError):
        world_file.read(save(raw))


@pytest.mark.parametrize("raw", [b"", b"not a world", brotli.compress(b"x" * 999)[:-3]])
def test_what_cannot_be_unpacked_is_refused(save, raw):
    """Written as it is: the fixture's own compression would hide this branch."""
    with pytest.raises(world_file.WorldFileError, match="cannot be unpacked"):
        world_file.read(save(raw, compress=False))


def test_a_file_cut_off_after_unpacking_is_refused(save):
    """The section table stands at the end, so it is the first thing missing."""
    raw = world([(1, [OBJECT, TRANSLATION])], [chunk(0, 1, {})])

    with pytest.raises(world_file.WorldFileError, match="cut off"):
        world_file.read(save(raw[:-300], compress=False))


@pytest.mark.parametrize("version", [76, 78])
def test_another_format_version_is_refused(save, version):
    """76 has another layout, and what 78 will have nobody knows."""
    with pytest.raises(world_file.WorldFileError, match=f"format version {version}"):
        world_file.read(save(world([], [], version=version)))


# Each stands in the type table of at least one real save.
DERIVED = {
    "MapMarkerCustomDataSerializedCD": 11449595106796930770,
    "ImmunityZoneShapeSerializedCD": 1711326603933823152,
    "MoveeSerialized": 10483360771428382674,
    "MoverOrchestratorSerialized": 16465058749744464032,
    "PlayerLastSessionSerializedCD": 13065925958758916928,
    "LootProgressSerialized": 11819307832116321342,
    "CraftingSlotByConsumedObjectsSerialized": 4547195218907207341,
    "CraftingSlotByRecipesSerialized": 15474012472996566401,
    "CraftingSlotTimerSerialized": 15759000181413222894,
    "FilteringSerializedBuffer": 12528051109628694772,
    "RemainingLootProgressBufferSerialized": 10525115824745692023,
}


@pytest.mark.parametrize(("name", "expected"), DERIVED.items())
def test_the_hash_of_an_unpinned_type_follows_from_its_definition(name, expected):
    """The values were found in real files, not computed for this test."""
    assert {t.name: t.hash for t in world_file.SAVED_TYPES}[name] == expected


def test_a_section_table_that_refers_back_to_itself_is_an_error(save):
    """One damaged offset would otherwise keep the tool running for ever."""
    raw = bytearray(world([(1, [OBJECT, TRANSLATION])], [chunk(0, 1, {})]))
    (nodes,) = struct.unpack_from("<q", raw, 104)
    struct.pack_into("<i", raw, nodes + 144 + 28, 144)  # the archetypes' next sibling

    with pytest.raises(world_file.WorldFileError, match="refers back"):
        world_file.read(save(bytes(raw)))


def test_a_name_longer_than_its_field_is_an_error(save):
    """The field holds 61 bytes; more would print the entities after it."""
    raw = world(
        [(1, [NAME, OBJECT, TRANSLATION])],
        [chunk(0, 1, {1024: records((2402, 1, 0)), 2560: struct.pack("<H", 62) + b"x" * 62})],
    )

    with pytest.raises(world_file.WorldFileError, match="name"):
        list(world_file.read(save(raw)).objects())


@pytest.fixture
def two_boulders(save):
    """A world with two copper boulders."""
    both = chunk(
        0,
        2,
        {
            1024: records((2200, 1, 0), (2200, 1, 0)),
            2560: positions((4, 0, -7), (-1234.5678, 0, 2)),
        },
    )
    return str(save(world([(2, [OBJECT, TRANSLATION])], [both])))


@pytest.fixture
def decompile(tmp_path):
    """A decompile that knows two objects."""
    source = "public enum ObjectID\n{\n\tCopperOreBoulder = 2200,\n\tAmberBoulder = 5606\n}\n"
    (tmp_path / "Pug.Base.decompiled.cs").write_text(source)
    return str(tmp_path)


def test_the_command_counts_per_object(two_boulders, decompile, capsys):
    """An object asked for and not there gets its own line with 0."""
    arguments = [two_boulders, "copperoreboulder", "5606", "--decompile", decompile]

    assert world_file.main(arguments) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [
        "2200\tCopperOreBoulder\t2",
        "5606\tAmberBoulder\t0",
    ]


def test_the_command_lists_positions_unrounded(two_boulders, decompile, capsys):
    """Six digits would move an object far from the origin."""
    assert world_file.main([two_boulders, "--positions", "--decompile", decompile]) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [
        "2200\tCopperOreBoulder\t1\t0\t4\t-7\t",
        "2200\tCopperOreBoulder\t1\t0\t-1234.56775\t2\t",
    ]


def test_an_id_the_game_does_not_know_is_pointed_out(two_boulders, decompile, capsys):
    """Not an error: the items of a mod have ids outside the enum."""
    assert world_file.main([two_boulders, "22000", "--decompile", decompile]) == 0
    assert "22000" in capsys.readouterr().err


@pytest.mark.parametrize("item", ["CoperOreBoulder", "²", "--5"])
def test_the_command_refuses_a_name_it_cannot_resolve(two_boulders, decompile, capsys, item):
    """A typo must not read as "this world has none"."""
    assert world_file.main([two_boulders, "--decompile", decompile, "--", item]) == 1
    assert item in capsys.readouterr().err


def test_a_decompile_asked_for_must_be_there(two_boulders, capsys):
    """Dropping every name without a word would look like a finding."""
    assert world_file.main([two_boulders, "--decompile", "/nonexistent"]) == 1
    assert "/nonexistent" in capsys.readouterr().err


def test_without_any_decompile_the_ids_are_listed(two_boulders, monkeypatch, tmp_path, capsys):
    """The names are a convenience; the positions do not depend on them."""
    monkeypatch.setattr(world_file, "DEFAULT_DECOMPILE", tmp_path / "missing")

    assert world_file.main([two_boulders]) == 0
    output = capsys.readouterr()
    assert "2200\t\t2" in output.out
    assert "ids only" in output.err


@pytest.mark.parametrize(("version", "warned"), [(16, False), (17, True)])
def test_a_newer_world_version_is_pointed_out(save, capsys, decompile, version, warned):
    """A newer build may keep some objects under a type of its own."""
    raw = world(
        [(1, [OBJECT, TRANSLATION]), (1, [WORLD_VERSION])],
        [
            chunk(0, 1, {1024: records((2200, 1, 0))}),
            chunk(1, 1, {1024: struct.pack("<i", version)}),
        ],
    )

    assert world_file.main([str(save(raw)), "--decompile", decompile]) == 0
    assert ("newer" in capsys.readouterr().err) == warned


def test_no_two_types_share_a_hash():
    """The later one would win without a word."""
    assert len({t.hash for t in world_file.SAVED_TYPES}) == len(world_file.SAVED_TYPES)


# Size and alignment of the field types that are not declared in the decompile,
# or only with private fields.
SIZES = {
    "byte": (1, 1),
    "sbyte": (1, 1),
    "int": (4, 4),
    "float": (4, 4),
    "ulong": (8, 8),
    "float2": (8, 4),
    "float3": (12, 4),
    "int2": (8, 4),
    "Unity.Entities.Hash128": (16, 4),
    "FixedString64Bytes": (64, 2),
    "DataBlockAddress": (16, 8),
}


def _declarations(source):
    """Every struct and enum as {name: (attributes, what follows the name, field types)}."""
    found, attributes, fields = {}, [], []
    for line in source.splitlines():
        if line.lstrip().startswith("["):
            attributes.append(line)
            continue
        if match := re.match(r"\s*\w+ (?:struct|enum) (\w+)(.*)", line):
            fields = []
            found.setdefault(match[1], ("".join(attributes), match[2], fields))
        elif match := re.match(r"\s*public ([\w.]+) \w+;", line):
            fields.append(match[1])
        attributes = []
    return found


def _measure(declared, name):
    """(size, alignment) of a type, as C# lays it out."""
    if name in SIZES:
        return SIZES[name]
    _, base, fields = declared[name]
    if base.strip(" :") in SIZES:  # an enum with its type spelled out
        return SIZES[base.strip(" :")]
    if not base:
        return SIZES["int"]
    size, align = 0, 1
    for field in fields:
        part, own = _measure(declared, field)
        size, align = -(-size // own) * own + part, max(align, own)
    return -(-size // align) * align, align


@pytest.mark.skipif(not DEFAULT_DECOMPILE.is_dir(), reason="no decompile on this machine")
def test_every_row_matches_the_decompile():
    """Hash, memory order, kind and size: a wrong order or size moves every offset."""
    assemblies = (
        "Pug.ECS.Components",
        "Pug.ECS.States.Components",
        "Pug.Other",
        "Pug.Base",
        "LootingProgress.Components",
        "Unity.Entities",
    )
    declared = _declarations(
        "\n".join(
            (DEFAULT_DECOMPILE / f"{name}.decompiled.cs").read_text(errors="replace")
            for name in assemblies
        )
    )
    for saved in world_file.SAVED_TYPES:
        attributes, interfaces, _ = declared[saved.name]
        pin = re.search(r"OverrideTypeHash\((\d+)uL\)", attributes)
        order = re.search(r"ForcedMemoryOrdering\((\d+)uL\)", attributes)
        capacity = re.search(r"InternalBufferCapacity\((\d+)\)", attributes)
        size, _ = _measure(declared, saved.name)
        is_buffer = "IBufferElementData" in interfaces
        inline = int(capacity[1]) if capacity else 128 // size if is_buffer else 0
        assert bool(pin) == saved.pinned, saved.name
        assert not pin or int(pin[1]) == saved.hash, saved.name
        assert saved.order == (int(order[1]) if order else saved.hash), saved.name
        assert saved.is_buffer == is_buffer, saved.name
        assert saved.slot == (16 + inline * size if is_buffer else size), saved.name
