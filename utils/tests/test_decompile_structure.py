"""Tests for decompile_structure.

The fixtures are small C# files rather than slices of the real decompile,
because what is under test is the shape the parser reports, and a 16 MB file
makes a failure unreadable. The real corpus has its own suite
(`test_structure_corpus.py`), which is where a claim about the *handbook* gets
checked.

Two distinctions carry the design and each has its own test: `None` means
nothing is known about a file while `Structure(elements=())` means it was
parsed and holds nothing, and `params` is `None` for a member that has no
parameter list at all while a nullary method's is `()`. Collapsing either turns
an open question into a silent verdict.
"""

import json

import decompile_structure
import pytest
from citation_notation import Citation
from citation_notation import parse
from citation_notation import render
from decompile_structure import Structure
from decompile_structure import describe
from decompile_structure import locate
from decompile_structure import structure_of

SIMPLE = """\
using System;

namespace Pug
{
    public class Foo
    {
        private int bar;

        public void Baz(int a, string b)
        {
            bar = a;
        }

        public void Baz()
        {
        }
    }
}
"""


def write(tmp_path, text, name="A.decompiled.cs"):
    """Write `text` to `name` under `tmp_path` and return the path."""
    path = tmp_path / name
    path.write_text(text)
    return path


def test_a_type_and_its_members_are_all_elements(tmp_path):
    """One element per type and one per member, so both anchor tiers exist."""
    s = structure_of(write(tmp_path, SIMPLE))
    assert s is not None
    named = [(e.type_name, e.member) for e in s.elements]
    assert ("Foo", None) in named
    assert ("Foo", "bar") in named
    assert named.count(("Foo", "Baz")) == 2


def test_members_carry_parameter_types_and_types_carry_none(tmp_path):
    """A nullary method's params are (), a field's and a type's are None."""
    s = structure_of(write(tmp_path, SIMPLE))
    assert s is not None
    by_name = {(e.member, e.params) for e in s.elements}
    assert ("Baz", ("int", "string")) in by_name
    assert ("Baz", ()) in by_name
    assert (None, None) in by_name
    assert ("bar", None) in by_name


def test_elements_are_ordered_and_members_nest_inside_their_type(tmp_path):
    """describe() picks the innermost element, which needs both to hold."""
    s = structure_of(write(tmp_path, SIMPLE))
    assert s is not None
    assert [e.start for e in s.elements] == sorted(e.start for e in s.elements)
    foo = next(e for e in s.elements if e.member is None)
    for member in (e for e in s.elements if e.member):
        assert foo.start <= member.start
        assert member.end <= foo.end


def test_an_explicit_interface_implementation_keeps_its_qualifier(tmp_path):
    """Two members share a name and a parameter list; only the qualifier differs.

    tree-sitter's `name` field returns `Serialize` for both, so a layer reading
    only that field would merge them and measure a citation to either against
    the other.
    """
    text = """\
class RpcSerializer : IRpcCommandSerializer<Rpc>
{
    public void Serialize(int a) { }
    void IRpcCommandSerializer<Rpc>.Serialize(int a) { }
}
"""
    s = structure_of(write(tmp_path, text))
    assert s is not None
    assert {e.member for e in s.elements if e.member} == {
        "Serialize",
        "IRpcCommandSerializer<Rpc>.Serialize",
    }


def test_an_empty_file_is_parsed_and_empty_not_unknown(tmp_path):
    """Review Focus 4: () is a verdict about the file, None is the absence of one."""
    assert structure_of(write(tmp_path, "")) == Structure(elements=(), error_ranges=())


def test_a_truncated_declaration_appears_in_error_ranges(tmp_path):
    """A caller may only say "not checking the location here" if it is told."""
    s = structure_of(write(tmp_path, "class Foo {\n    public void Baz(\n"))
    assert s is not None
    assert s.error_ranges


def test_a_non_csharp_file_is_unknown(tmp_path):
    """A `.prefab` is cited by line and has no elements to know about."""
    assert structure_of(write(tmp_path, "x: 1\n", name="Thing.prefab")) is None


def test_a_missing_path_is_unknown(tmp_path):
    """An unreadable path is the other way nothing is known."""
    assert structure_of(tmp_path / "absent.decompiled.cs") is None


def test_a_second_call_does_not_reparse(tmp_path, monkeypatch):
    """A cache hit does not reach the parser at all.

    The whole point: 12.2 s for the 26 cited C# sources is not a price a
    pre-commit gate can pay once per run, let alone per citation.
    """
    path = write(tmp_path, SIMPLE)
    cache = tmp_path / "cache"
    first = structure_of(path, cache_dir=cache)
    calls = []
    monkeypatch.setattr(decompile_structure, "_parse", lambda p: calls.append(p))
    assert structure_of(path, cache_dir=cache) == first
    assert calls == []


def test_a_changed_mtime_reparses(tmp_path):
    """A regenerated decompile must not keep serving the old index."""
    path = write(tmp_path, SIMPLE)
    cache = tmp_path / "cache"
    structure_of(path, cache_dir=cache)
    path.write_text(SIMPLE.replace("Baz", "Qux"))
    s = structure_of(path, cache_dir=cache)
    assert s is not None
    assert "Qux" in {e.member for e in s.elements if e.member}


def test_the_build_identity_is_recorded_but_not_part_of_the_key(tmp_path, monkeypatch):
    """The key is the file's identity; the build travels along for diagnostics.

    A decompile regenerated without a version change is the failure this
    arrangement exists to avoid, so the build must not be able to decide a hit.
    """
    path = write(tmp_path, SIMPLE)
    cache = tmp_path / "cache"
    structure_of(path, cache_dir=cache)
    entry = next(cache.iterdir())
    assert "build" in json.loads(entry.read_text())

    stored = json.loads(entry.read_text())
    stored["build"] = "9.9.9.9-ffff"
    entry.write_text(json.dumps(stored))
    calls = []
    monkeypatch.setattr(decompile_structure, "_parse", lambda p: calls.append(p))
    assert structure_of(path, cache_dir=cache) is not None
    assert calls == []


def test_an_entry_in_an_older_shape_is_reparsed_not_raised_on(tmp_path):
    """Review Focus 2: Element will gain fields, and old entries must not crash.

    The file's own identity is left intact, so the entry still looks fresh and
    the decoder is the thing under test. Blanking the size as well would make
    this pass through the staleness check without ever reaching it.
    """
    path = write(tmp_path, SIMPLE)
    cache = tmp_path / "cache"
    structure_of(path, cache_dir=cache)
    entry = next(cache.iterdir())
    stored = json.loads(entry.read_text())
    stored["elements"] = [{"unexpected": 1}]
    entry.write_text(json.dumps(stored))
    assert structure_of(path, cache_dir=cache) is not None


def test_a_truncated_entry_is_reparsed_not_read_as_complete(tmp_path):
    """Review Focus 5: the main checkout and a worktree share one cache directory."""
    path = write(tmp_path, SIMPLE)
    cache = tmp_path / "cache"
    expected = structure_of(path, cache_dir=cache)
    entry = next(cache.iterdir())
    half = entry.read_text()
    entry.write_text(half[: len(half) // 2])
    assert structure_of(path, cache_dir=cache) == expected


def test_the_environment_overrides_the_default_location(tmp_path, monkeypatch):
    """An environment variable decides where the cache lives.

    `CK_STRUCTURE_CACHE`, read at call time rather than at import, so a machine
    or a test can move it. The design spec says `.envrc` sets it; nothing does
    yet, and wiring that is the next plan's business.
    """
    monkeypatch.setenv("CK_STRUCTURE_CACHE", str(tmp_path / "elsewhere"))
    structure_of(write(tmp_path, SIMPLE))
    assert (tmp_path / "elsewhere").is_dir()


def test_describe_prefers_the_member_over_the_type(tmp_path):
    """The innermost anchor wins, because it is exposed to the least."""
    s = structure_of(write(tmp_path, SIMPLE))
    body = SIMPLE.splitlines().index("            bar = a;") + 1
    c = describe(s, body, "A")
    assert (c.type_name, c.member) == ("Foo", "Baz(int, …)")


def test_describe_falls_back_to_the_type_between_members(tmp_path):
    """The type tier: inside a class, inside none of its members."""
    s = structure_of(write(tmp_path, SIMPLE))
    brace = SIMPLE.splitlines().index("    {") + 1
    c = describe(s, brace, "A")
    assert (c.type_name, c.member) == ("Foo", None)


def test_describe_falls_back_to_absolute_outside_every_type(tmp_path):
    """The escape hatch, and only here: a `using` line has nothing to name."""
    s = structure_of(write(tmp_path, SIMPLE))
    c = describe(s, 1, "A")
    assert (c.type_name, c.member, c.first) == (None, None, 1)


def test_describe_uses_the_bare_name_when_it_is_unique(tmp_path):
    """No parameter list where the name alone identifies the member."""
    s = structure_of(write(tmp_path, SIMPLE))
    field = SIMPLE.splitlines().index("        private int bar;") + 1
    assert describe(s, field, "A").member == "bar"


def test_describe_adds_the_shortest_unique_prefix_with_an_ellipsis(tmp_path):
    """One type separates these overloads, so the other two are elided."""
    text = """\
class Foo
{
    void Baz(int a, string b, bool c) { }
    void Baz(long a, string b, bool c) { }
}
"""
    s = structure_of(write(tmp_path, text))
    assert describe(s, 3, "A").member == "Baz(int, …)"


def test_describe_omits_the_ellipsis_when_the_prefix_is_the_whole_list(tmp_path):
    """Nothing was left out, so nothing claims to have been."""
    text = """\
class Foo
{
    void Baz(int a) { }
    void Baz(long a) { }
}
"""
    s = structure_of(write(tmp_path, text))
    assert describe(s, 3, "A").member == "Baz(int)"


def test_locate_is_the_inverse_of_describe(tmp_path):
    """Every line of the fixture round trips, the escape hatch included.

    An inverse relationship, not a check on the data: `describe` falls back to
    a tier `locate` can always invert, so this goes red when the two stop
    agreeing -- `_forms` changed on one side only -- and not when an element's
    extent is wrong. `test_structure_corpus.py`'s module docstring has the
    measurements that establish which is which.
    """
    s = structure_of(write(tmp_path, SIMPLE))
    for line in range(1, len(SIMPLE.splitlines()) + 1):
        c = describe(s, line, "A")
        assert locate(s, c) == line, f"round trip broke at line {line}"


def test_locate_returns_none_for_an_absent_member(tmp_path):
    """A renamed or removed member is the third drift outcome, not a silent hit."""
    s = structure_of(write(tmp_path, SIMPLE))
    assert locate(s, Citation("A", "Foo", "Gone", 1, 1)) is None


def test_locate_returns_none_when_the_offset_leaves_the_element(tmp_path):
    """Review Focus 3: never clamp, never hand back a line outside the element."""
    s = structure_of(write(tmp_path, SIMPLE))
    assert locate(s, Citation("A", "Foo", "Baz(int, …)", 1, 400)) is None
    assert locate(s, Citation("A", "Foo", "Baz(int, …)", 400, 400)) is None


def test_locate_resolves_a_whole_element_citation_to_its_first_line(tmp_path):
    """`Assembly:Class` and `Assembly:Class:member` are grammar forms too.

    They carry no line, so locate has to answer with the element's own first
    line rather than raising on the missing offset.
    """
    s = structure_of(write(tmp_path, SIMPLE))
    assert locate(s, Citation("A", "Foo", None, None, None)) == 5
    assert locate(s, Citation("A", "Foo", "bar", None, None)) == 7


def test_a_namespace_level_member_falls_back_to_an_absolute_citation(tmp_path):
    """A member with no enclosing type cannot be spelled, so it is not claimed.

    `Assembly:member:N` would re-parse as the *type* tier and break the round
    trip, so describe reaches for the escape hatch instead of inventing a form.
    """
    s = structure_of(write(tmp_path, "delegate void Handler(int a);\n"))
    c = describe(s, 1, "A")
    assert (c.type_name, c.member, c.first) == (None, None, 1)
    assert locate(s, c) == 1


def test_an_entry_from_a_different_code_version_is_reparsed(tmp_path):
    """A semantic change keeps the entry's shape and must still invalidate it.

    Found in the wild while building this: qualifying nested type names left
    `type_name` a string, so the decoder accepted entries written before the
    change and served an index that no longer matched the code. The file had
    not moved, so neither size nor mtime noticed. Only a stamp of what wrote
    the entry can catch that class of staleness.
    """
    path = write(tmp_path, SIMPLE)
    cache = tmp_path / "cache"
    structure_of(path, cache_dir=cache)
    entry = next(cache.iterdir())
    stored = json.loads(entry.read_text())
    assert stored["format"] == decompile_structure.CACHE_FORMAT
    stored["format"] = decompile_structure.CACHE_FORMAT - 1
    entry.write_text(json.dumps(stored))
    calls = []
    monkeypatch_target = decompile_structure._parse
    decompile_structure._parse = lambda p: calls.append(p) or monkeypatch_target(p)
    try:
        assert structure_of(path, cache_dir=cache) is not None
    finally:
        decompile_structure._parse = monkeypatch_target
    assert calls == [path]


def test_the_three_declarations_with_no_identifier_are_still_named(tmp_path):
    """An operator, a conversion and an indexer have no name in C# syntax.

    They are 162 of the corpus's 157,134 member nodes -- 0.1 %, but 100 % of
    those three kinds, where every other kind is fully named. Listing them as
    members while being unable to name them left their lines anchored on the
    enclosing type instead, which for a large type is most of the precision
    this design exists for. Each is spelled the way the decompile spells it.
    """
    text = """\
class Wrapper
{
    public static implicit operator Wrapper(int v) { return null; }
    public static bool operator ==(Wrapper a, Wrapper b) { return false; }
    public int this[int i] { get { return i; } }
}
"""
    s = structure_of(write(tmp_path, text))
    assert s is not None
    assert {e.member for e in s.elements if e.member} == {
        "operator Wrapper",
        "operator ==",
        "this",
    }


def test_an_indexer_is_disambiguated_by_its_parameter_list(tmp_path):
    """Two indexers differ only in their parameters, which is what `this` has."""
    text = """\
class Wrapper
{
    public int this[int i] { get { return i; } }
    public int this[string s] { get { return 0; } }
}
"""
    s = structure_of(write(tmp_path, text))
    assert describe(s, 3, "A").member == "this(int)"
    assert describe(s, 4, "A").member == "this(string)"


def test_a_parameter_type_with_an_alias_qualifier_stays_spellable(tmp_path):
    """`global::` carries a colon, which the citation grammar splits fields on.

    Three real declarations in the cited assemblies have one, so this is not a
    hypothetical: `describe` would emit a token `parse` rejects, and the
    migration would write it into a chapter for the gate to refuse. The
    qualifier means nothing a citation needs, so it is dropped.
    """
    text = """\
class Foo
{
    void Baz(global::System.Int32 a, int b) { }
    void Baz(long a, int b) { }
}
"""
    s = structure_of(write(tmp_path, text))
    citation = describe(s, 3, "A")
    assert citation.member is not None
    assert ":" not in citation.member
    assert parse(render(citation)) == citation


def test_an_unwritable_cache_directory_does_not_fail_the_run(tmp_path):
    """The cache is an optimisation; failing to write one must not fail a gate.

    Nothing imports this module yet; the consumer it is for is
    `check_citation_style.py`'s structural half, which is a pre-commit hook. So
    an unwritable or unreachable cache directory has to cost time, not the
    commit.
    """
    path = write(tmp_path, SIMPLE)
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    blocked.chmod(0o500)
    try:
        assert structure_of(path, cache_dir=blocked / "sub") is not None
    finally:
        blocked.chmod(0o700)


def test_describe_expresses_a_range_inside_one_element(tmp_path):
    """127 of the handbook's citations are ranges; they must survive migration.

    An absolute range can move at one end while the other holds. A relative one
    travels with its element, which is the sturdiness the design claims for it
    — and claiming it requires being able to write one.
    """
    s = structure_of(write(tmp_path, SIMPLE))
    citation = describe(s, 10, "A", last=11)
    assert (citation.member, citation.first, citation.last) == ("Baz(int, …)", 2, 3)
    assert locate(s, citation) == 10


def test_describe_widens_to_the_type_when_a_range_leaves_the_member(tmp_path):
    """A span crossing two members is anchored on what contains both.

    Five real range citations do exactly this. Anchoring on the first line's
    member would describe a range reaching past the element it names, which
    `locate` then refuses — so the citation has to name something wider.
    """
    s = structure_of(write(tmp_path, SIMPLE))
    citation = describe(s, 12, "A", last=14)
    assert (citation.type_name, citation.member) == ("Foo", None)
    assert locate(s, citation) == 12


@pytest.mark.parametrize("payload", ["null", "[1, 2, 3]", "17", '"text"'])
def test_a_cache_entry_that_is_not_an_object_is_reparsed(tmp_path, payload):
    """Valid JSON of the wrong kind must not escape as an AttributeError.

    `structure_of` documents that it returns None when nothing is known and a
    Structure otherwise; a corrupt entry made it raise instead, out of a
    function a pre-commit hook calls.
    """
    path = write(tmp_path, SIMPLE)
    cache = tmp_path / "cache"
    structure_of(path, cache_dir=cache)
    next(cache.iterdir()).write_text(payload)
    assert structure_of(path, cache_dir=cache) is not None


def test_a_cache_entry_in_the_wrong_order_does_not_misplace_an_anchor(tmp_path):
    """`_enclosing` bisects over member starts, so their order is an invariant.

    Nothing in a JSON file enforces it. Read back unsorted, the bisect lands on
    the wrong element and the citation anchors somewhere else entirely -- with
    the round trip still green, because describe and locate would agree on the
    same wrong element. So the decoder restores the order rather than trusting
    the file.
    """
    path = write(tmp_path, SIMPLE)
    cache = tmp_path / "cache"
    expected = structure_of(path, cache_dir=cache)
    assert expected is not None
    entry = next(cache.iterdir())
    stored = json.loads(entry.read_text())
    stored["elements"] = list(reversed(stored["elements"]))
    entry.write_text(json.dumps(stored))
    reloaded = structure_of(path, cache_dir=cache)
    assert reloaded is not None
    assert reloaded.elements == expected.elements


def test_a_burst_generated_name_does_not_end_its_type(tmp_path):
    """Burst names its helpers with a `$`, which C# does not allow in an identifier.

    The decompile spells them as they are, the grammar lost its place there, and
    every member after the nested type had no enclosing type any more.
    """
    path = write(
        tmp_path,
        """\
struct Job
{
    internal delegate void Run_0000037A$PostfixBurstDelegate(int a);

    internal static class Run_0000037A$BurstDirectCall
    {
        private static int Get()
        {
            return Compile<Run_0000037A$PostfixBurstDelegate>();
        }
    }

    public static void Run(int a)
    {
        Run_0000037A$BurstDirectCall.Get();
    }
}
""",
    )
    s = structure_of(path)
    assert s.error_ranges == ()
    assert [(e.type_name, e.member, e.start) for e in s.elements] == [
        ("Job", None, 1),
        ("Job", "Run_0000037A$PostfixBurstDelegate", 3),
        ("Job.Run_0000037A$BurstDirectCall", None, 5),
        ("Job.Run_0000037A$BurstDirectCall", "Get", 7),
        ("Job", "Run", 13),
    ]
    for line in (9, 15):
        written = render(describe(s, line, "A"))
        assert locate(s, parse(written)) == line


def test_dereferencing_a_parenthesised_pointer_is_no_error(tmp_path):
    """`*(int*)(p + 4)`, which the grammar does not know.

    One is a local error. A large file full of them came out as a single one
    from its first line to its last, with 33 of its 930 types.
    """
    path = write(
        tmp_path,
        """\
class Foo
{
    public unsafe static int Read(byte* p, int n)
    {
        int first = *(int*)p;
        F(ref *(int*)p, **(int**)p);
        return n * (*(int*)(p + 4));
    }

    public unsafe static explicit operator byte*(Foo f)
    {
        return *(byte**)(&f);
    }

    public unsafe ref int Value => ref *(int*)(void*)_p;

    private byte* _p;
}
""",
    )
    s = structure_of(path)
    assert s.error_ranges == ()
    assert [(e.member, e.params, e.start, e.end) for e in s.members] == [
        ("Read", ("byte*", "int"), 3, 8),
        ("operator byte*", ("Foo",), 10, 13),
        ("Value", None, 15, 15),
        ("_p", None, 17, 17),
    ]


def test_a_multiplication_operator_keeps_its_name(tmp_path):
    """Its `*` stands before a parenthesis as well, and is the name and not a dereference."""
    path = write(
        tmp_path,
        """\
struct Foo
{
    public static Foo operator *(Foo a, Foo b)
    {
        return a * (b);
    }

    public static Foo operator ~(Foo a) { return a; }
}
""",
    )
    s = structure_of(path)
    assert s.error_ranges == ()
    assert [e.member for e in s.members] == ["operator *", "operator ~"]


def test_assigning_to_the_result_of_a_call_does_not_end_a_type(tmp_path):
    """Legal for a `ref` return, and two in a row closed the type around the nested one.

    `EntityComponentStore` lost 5,130 of its 5,518 lines that way, while every
    type in the file was found.
    """
    path = write(
        tmp_path,
        """\
class Outer
{
    struct Inner
    {
        void A()
        {
            s.Data.ElementAt(0) = -1L;
            s.Data.ElementAt((int)n) |= F(1);
            *(int*)(p + 4) = 4;
            (a, b) = (b, a);
        }

        void B() { }
    }

    void C(int n = 1) { if (F(n) == 2) { } }
}
""",
    )
    s = structure_of(path)
    assert s.error_ranges == ()
    assert [(e.type_name, e.member, e.start, e.end) for e in s.elements] == [
        ("Outer", None, 1, 17),
        ("Outer.Inner", None, 3, 14),
        ("Outer.Inner", "A", 5, 11),
        ("Outer.Inner", "B", 13, 13),
        ("Outer", "C", 16, 16),
    ]


def test_a_parameter_called_async_does_not_join_two_methods(tmp_path):
    """The grammar takes it for the keyword, also where nothing but a name can stand."""
    path = write(
        tmp_path,
        """\
class Foo
{
    int A(bool async)
    {
        if (async)
        {
            return 1;
        }
        return 2;
    }

    async Task B() { await F(async () => 1); }
}
""",
    )
    s = structure_of(path)
    assert s.error_ranges == ()
    assert [(e.member, e.start, e.end) for e in s.members] == [("A", 3, 10), ("B", 12, 12)]


def test_an_interpolated_string_keeps_its_dollar(tmp_path):
    """There the `$` is syntax. Taken for part of a name, the braces would be plain text."""
    path = write(
        tmp_path,
        """\
class Foo
{
    string A(int n) { return $"{n} \\"of\\" {B("}")}" + $@"\\{n}"; }

    string B(string s) { return s; }
}
""",
    )
    s = structure_of(path)
    assert s.error_ranges == ()
    assert [e.member for e in s.members] == ["A", "B"]
