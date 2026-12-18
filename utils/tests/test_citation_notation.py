"""Tests for citation_notation.

The cases are the five forms the grammar defines plus the third tier
(`Assembly:Class:7`), each checked in both directions at once: a form that
parses but does not render back is the failure that would make a migration
rewrite citations into something the checker no longer recognises.

The two single-case tests are the inputs that defeat a parser written over
punctuation rather than field position — a parameter list carrying a comma
inside a generic argument, and an explicitly interface-qualified member name
carrying a dot. Both are real shapes from the decompile, not invented ones.
"""

import pytest
from citation_notation import Citation
from citation_notation import find
from citation_notation import parse
from citation_notation import render
from citation_notation import tier

FORMS = [
    ("Pug.Other:Foo:Bar:7", Citation("Pug.Other", "Foo", "Bar", 7, 7)),
    ("Pug.Other:Foo:Bar:7-12", Citation("Pug.Other", "Foo", "Bar", 7, 12)),
    ("Pug.Other:Foo:Bar", Citation("Pug.Other", "Foo", "Bar", None, None)),
    ("Pug.Other:Foo", Citation("Pug.Other", "Foo", None, None, None)),
    ("Pug.Other:7", Citation("Pug.Other", None, None, 7, 7)),
    ("Pug.Other:Foo:7", Citation("Pug.Other", "Foo", None, 7, 7)),
    (
        "DedicatedServer/Pug.Other:Foo:Bar:7",
        Citation("DedicatedServer/Pug.Other", "Foo", "Bar", 7, 7),
    ),
    (
        "ControlMappingMenu.prefab:2459",
        Citation("ControlMappingMenu.prefab", None, None, 2459, 2459),
    ),
]


@pytest.mark.parametrize(("form", "expected"), FORMS)
def test_every_form_parses_and_renders_back(form, expected):
    """Each grammar form parses to its Citation and renders back unchanged."""
    assert parse(form) == expected
    assert render(expected) == form


def test_a_parameter_list_keeps_a_comma_inside_a_generic_argument():
    """A comma inside `Dictionary<int, string>` does not split the member.

    The case that refutes any parser phrased over punctuation: these are exactly
    the members whose signatures are worth spelling out, so losing them would
    cost the disambiguation the parameter list exists for.
    """
    form = "Pug.Other:Foo:Bar(Dictionary<int, string>, …):7"
    citation = parse(form)
    assert citation is not None
    assert render(citation) == form
    assert citation.member == "Bar(Dictionary<int, string>, …)"


def test_an_explicit_interface_qualifier_survives_the_round_trip():
    """A member name may carry an `Interface<T>.` qualifier and a dot with it.

    `RpcSerializer` holds both `Serialize` and
    `IRpcCommandSerializer<Rpc>.Serialize` with identical parameter types, so
    the qualifier is the only thing telling the two apart.
    """
    form = "Pug.Other:RpcSerializer:IRpcCommandSerializer<Rpc>.Serialize:3"
    assert render(parse(form)) == form


@pytest.mark.parametrize(
    ("form", "expected"),
    [
        ("Pug.Other:Foo:Bar:7", "member"),
        ("Pug.Other:Foo:7", "type"),
        ("Pug.Other:Foo", "type"),
        ("Pug.Other:7", "absolute"),
    ],
)
def test_tier_reports_the_anchor_not_the_line(form, expected):
    """The tier follows what is named, so a line does not change it."""
    assert tier(parse(form)) == expected


@pytest.mark.parametrize(
    "form",
    ["Pug.Other", ":419767", "Pug.Other:Foo:Bar:7-", "Pug.Other:Foo:Bar:12-7", ""],
)
def test_malformed_tokens_parse_to_none(form):
    """A token that is not a citation yields None rather than raising.

    The first two are the abbreviations `docs/ck/reverse-engineering.md` bans;
    the last two are a truncated and a reversed range. Checkers walk prose, so
    a near-miss is the normal case and must not be an exception.
    """
    assert parse(form) is None


@pytest.mark.parametrize(
    ("label", "fields"),
    [
        ("a member with no enclosing type", ("A", None, "Bar", 1, 1)),
        ("a location with only one end", ("A", "Foo", "Bar", None, 5)),
        ("a location with only a start", ("A", "Foo", "Bar", 5, None)),
        ("a reversed range", ("A", "Foo", "Bar", 3, 1)),
        ("a line before the first", ("A", "Foo", "Bar", 0, 0)),
        ("no assembly", ("", "Foo", "Bar", 1, 1)),
    ],
)
def test_a_citation_the_grammar_cannot_express_is_refused(label, fields):
    """Each of these used to be constructible, and each lied in its own way.

    Measured before the invariants existed: `first=None, last=5` made `locate`
    return the element's first line and `render` drop the end silently; a
    reversed range made `locate` return a line with no relation to the citation;
    a member with no type rendered `A:Bar:1`, which parses back as the *type*
    tier. Two of the three were silent, which is why this is a constructor
    check and not a documented convention.
    """
    with pytest.raises(ValueError):
        Citation(*fields)


def test_a_line_number_below_one_is_not_a_citation():
    """`A:0` is well-formed and names nothing; a 1-based grammar has no line 0."""
    assert parse("Pug.Other:0") is None
    assert parse("Pug.Other:Foo:Bar:0") is None


def test_finds_a_citation_in_either_grammar():
    """Both notations are live during the migration, so both must be found."""
    text = "see `Pug.Other:441234` and `Pug.Other:Foo:Bar:7` for the call"
    assert [token for token, _ in find(text)] == ["Pug.Other:441234", "Pug.Other:Foo:Bar:7"]


def test_finds_both_grammars_on_one_line_in_order():
    """A migrating chapter carries both, and the order is the report's order."""
    text = "`A:Foo:Bar:1` then `A:9` then `A:Baz:2-4`"
    assert [c.member for _, c in find(text)] == ["Bar", None, None]
    assert [c.first for _, c in find(text)] == [1, 9, 2]


def test_a_citation_broken_across_lines_is_found_by_nobody():
    """One answer whether the caller passes a line or a whole file.

    A member specification can carry a space, so the wrapping fixer can break
    a citation at one -- and the tail of a name field excluded a backtick, a
    colon, a brace and a slash, but not a newline. So `find` over a whole
    text matched the broken token while `find` per line did not, and nine
    callers on this path are split between the two readings: the drift
    checker, both halves of the style checker and the migration tool read
    lines; `verify_status.normalise` and the corpus fixture read whole files.

    Four docstrings claimed that sharing this function made those callers
    agree by construction. Sharing the function is not what decides it -- the
    granularity of the input was -- and the consequence was a chain: a broken
    citation is absent from the chapter census, so the migration tool deletes
    its snapshot record, which is the only proof that the anchored form
    points at the line the claim was weighed against.

    `locate` cannot place such a token anyway, so excluding the newline loses
    nothing. The one place that may see a broken citation is the wrapping
    gate's own detector, which is written for exactly that and reports it.
    """
    broken = "reads the platform (`DedicatedServer/Pug.Other:Foo:Bar(string,\nstring):1`)."

    assert find(broken) == []
    assert [token for line in broken.splitlines() for token, _ in find(line)] == []


def test_a_unity_fileid_is_not_a_citation():
    """`{fileID: 123456}` is Unity's own reference syntax, not a line reference."""
    assert find("the prefab points at `{fileID: 2456}`") == []


def test_a_doc_to_doc_line_reference_is_not_a_citation():
    """`docs/ck/index.md:12` names a file in this repository, not an assembly."""
    assert find("see `docs/ck/index.md:12`") == []


def test_finds_a_citation_whose_assembly_name_starts_with_a_digit():
    """`0Harmony` is a real assembly, and a letter-first pattern made it invisible.

    Every `0Harmony:` citation in the handbook went unseen by the style
    checker, the drift check and the anchoring tool alike -- none of them was
    ever captured, and a green drift run said nothing about them (found
    2026-12-18). Fails against an assembly pattern that requires a letter as
    its first character.
    """
    cited = "0Harmony:HarmonyManipulator:WritePrefixes:22-58"
    expected = Citation("0Harmony", "HarmonyManipulator", "WritePrefixes", 22, 58)
    assert find(f"(`{cited}`)") == [(cited, expected)]


def test_finds_a_citation_whose_assembly_name_carries_hyphens():
    """`Assembly-CSharp-firstpass` is a real assembly name with two hyphens.

    The decompile parity test covers this too, but skips wherever there is no
    decompile; this one runs everywhere. Fails against an assembly pattern
    without its hyphen-joined segments.
    """
    cited = "Assembly-CSharp-firstpass:1234"
    assert find(f"(`{cited}`)") == [
        (cited, Citation("Assembly-CSharp-firstpass", None, None, 1234, 1234))
    ]


def test_a_number_pair_is_not_a_citation():
    """The boundary of the fix above: a leading digit is allowed only before a letter.

    Opening the first character to any digit would read `1:1` (an aspect
    ratio) as line 1 of an assembly named `1` -- a well-formed citation, so
    `find` would return it, the drift check would fail on an assembly it
    cannot resolve, and `anchor_citations` would refuse the whole chapter.
    """
    assert find("a `1:1` logo beside a `16:9` screenshot") == []


@pytest.mark.parametrize(
    "token",
    [
        "A:Foo:operator ==:3",
        "A:Foo:Take(byte[]):3",
        "A:Foo:this(int):2",
        "A:Foo:IRpc<T>.Serialize:1",
        "A:Foo:Bar(Dictionary<int, string>, …):7",
        "A:Foo:op_Implicit(A?):1",
    ],
)
def test_every_shape_describe_can_write_is_also_found(token):
    """`parse` accepting a form is not enough; `find` has to see it in prose.

    The gap this closes was real and silent: an earlier field pattern listed
    what a member name may contain, which left `operator ==` and
    `Take(byte[])` parseable but undiscoverable. The style checker, the drift
    corpus and the normaliser all went quiet on such a citation, and the
    snapshot then reported it as "no longer cited anywhere" -- advice to delete
    the last record of what the line said. 45 members in the cited assemblies
    carry a character the old pattern refused.
    """
    assert [t for t, _ in find(f"see `{token}` here")] == [token]


@pytest.mark.parametrize(
    "token",
    ["modId:0", "fileId:0", "requiredOn:0", "{fileID: 2456}", "docs/ck/index.md:12"],
)
def test_a_manifest_field_or_a_path_is_still_not_found(token):
    """Widening what a name may hold must not widen what counts as a citation.

    `modId:0` is the shape that mattered: it used to match, fail `parse`, and
    be reported by the *blocking* half as a malformed citation -- a false red
    on prose that is not a citation at all. A line is 1-based, so the location
    cannot begin with a zero.
    """
    assert find(f"see `{token}` here") == []


def test_a_malformed_token_is_dropped_not_returned():
    """`parse` is the judge; a candidate it refuses never reaches the caller.

    Reporting a malformed token is the style checker's job, and it reads
    `FINDER` directly for exactly that -- this function answers only with
    citations.
    """
    assert find("`Pug.Other:Foo:Bar:12-7`") == []


def test_text_with_no_citations_finds_nothing():
    """A backticked word and a bare number are prose, not references."""
    assert find("ordinary prose with a `backticked` word and a number 441234") == []
