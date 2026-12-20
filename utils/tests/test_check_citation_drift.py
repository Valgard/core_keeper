"""Tests for check_citation_drift.

The cases are the citation forms the handbook actually contains, not invented
ones: the single-line majority, the range form, and — since 2026-09-01 — the
shapes it resolves beyond a plain assembly name: a `DedicatedServer/`
prefixed citation against that tree's own copy, an asset citation (`.prefab`)
found by name under `Resources/Assets/`, and — since 2026-09-22 — a `.cs`
citation naming a file in an open-source dependency's own clone, which sits
beside the decompile rather than inside it. What still resolves to
nothing is a citation naming neither shape: a bare `DedicatedServer:NNNN`
with no assembly named inside it, an asset name matching zero or more than
one file, and a doc-to-doc line reference that must never be mistaken for a
citation in the first place — the regression the `DedicatedServer/` prefix
regex change could have introduced.
"""

import json
import re

import check_citation_drift as mod
import pytest
from citation_notation import ASSEMBLY
from citation_notation import parse


def test_extracts_a_single_line_citation():
    """A single-line citation's first and last line are the same number.

    The baseline shape every other extract() test varies from.
    """
    assert mod.extract("see `Pug.Other:441234` for the call") == [("Pug.Other", 441234, 441234)]


def test_extracts_a_range_citation_as_first_and_last():
    """A `first-last` range keeps both ends, not just the first number.

    The regex's optional group could otherwise drop the last one.
    """
    assert mod.extract("(`WorldGen:2836-2839`)") == [("WorldGen", 2836, 2839)]


def test_keeps_document_order_and_finds_every_occurrence():
    """Repeating a citation yields two entries in the order they appear, not one.

    A set-based implementation would silently collapse the duplicate and
    lose the second occurrence's position.
    """
    text = "`Pug.Base:1563` then `PugMod.Loader:783` then `Pug.Base:1563` again"
    assert mod.extract(text) == [
        ("Pug.Base", 1563, 1563),
        ("PugMod.Loader", 783, 783),
        ("Pug.Base", 1563, 1563),
    ]


def test_ignores_unity_fileid_which_is_not_a_citation():
    """`fileID: 11400000` is a Unity object id, not a source line.

    It appears throughout the handbook's YAML examples and has no
    backtick-delimited `Assembly:NNNN` shape, so it must not be mistaken for
    a citation.
    """
    assert mod.extract("`fileID: 11400000` and m_Name") == []


def test_ignores_a_bare_number_in_prose():
    """A bare number outside backticks is not a citation.

    Only the backtick-delimited `Assembly:NNNN` shape counts — a line count
    mentioned in prose must not match.
    """
    assert mod.extract("roughly 124940 lines in") == []


def test_extracts_a_dedicated_server_citation_with_its_prefix():
    """Pins that the `DedicatedServer/` prefix is captured as part of the assembly name.

    It is not stripped out or split into a separate group.
    """
    assert mod.extract("(`DedicatedServer/Pug.Other:263259-263262`)") == [
        ("DedicatedServer/Pug.Other", 263259, 263262)
    ]


def test_extracts_a_citation_whose_assembly_starts_with_a_digit():
    """`0Harmony` has to match `CITATION`, or `relocate_citations` never renumbers it.

    `CITATION` is the absolute-tier pattern `relocate_citations` rewrites after
    a game update. The drift run itself finds citations through
    `citation_notation.find`; its digit test is in test_citation_notation.
    """
    assert mod.extract("(`0Harmony:10287-10323`)") == [("0Harmony", 10287, 10323)]


def test_every_decompiled_assembly_name_can_be_cited():
    """Parity with the decompile: an assembly the tools cannot spell is cited invisibly.

    The `0Harmony` defect was one instance of a class -- a real assembly name
    the pattern cannot express -- and the class had a second member nobody had
    cited yet: `Assembly-CSharp` and `Assembly-CSharp-firstpass`, whose hyphens
    the character class did not admit. Checking the pattern against the names
    the decompile actually has closes the class instead of the instance.
    Prefab names are deliberately not part of it: some carry spaces and
    parentheses, which no citation pattern can admit without matching prose.
    """
    roots = [mod.DEFAULT_DECOMPILE, mod.DEFAULT_DECOMPILE / "DedicatedServer"]
    names = sorted(
        {
            p.name.removesuffix(".decompiled.cs")
            for r in roots
            if r.is_dir()
            for p in r.glob("*.decompiled.cs")
        }
    )
    if not names:
        pytest.skip(
            f"no decompile at {mod.DEFAULT_DECOMPILE} -- the parity guard below did NOT run"
        )

    assert [name for name in names if not re.fullmatch(ASSEMBLY, name)] == []


def test_a_number_pair_is_not_extracted_as_a_citation():
    """The boundary of the digit fix: `1:1` is a ratio, not line 1 of an assembly `1`."""
    assert mod.extract("a `1:1` logo beside a `16:9` screenshot") == []


def test_a_doc_to_doc_line_reference_is_not_mistaken_for_a_citation():
    """Guards against the regression a careless fix would introduce.

    Widening the assembly character class to allow "/" in general (rather
    than anchoring the `DedicatedServer/` prefix specifically) would also
    swallow a documentation cross-reference shaped like this one.
    """
    assert mod.extract("see `docs/ck/platforms.md:119` for the format") == []


def make_decompile(tmp_path, name, lines):
    """Build a decompile tree with one `<name>.decompiled.cs` file holding `lines`.

    `mkdir(exist_ok=True)` lets a caller invoke this more than once against
    the same `tmp_path` to add a second assembly to one tree.
    """
    tree = tmp_path / "decompile"
    tree.mkdir(exist_ok=True)
    (tree / f"{name}.decompiled.cs").write_text("\n".join(lines) + "\n")
    return tree


def test_resolves_a_single_line_to_its_stripped_text(tmp_path):
    """resolve() strips each returned line before comparing it.

    A decompiled file's leading indentation is not part of what a
    comparison sees.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["zero", "  public void Foo()", "two"])
    assert mod.resolve("Pug.Other", 2, 2, tree) == ["public void Foo()"]


def test_resolves_a_range_inclusive_of_both_ends(tmp_path):
    """A `first..last` range includes the last line, not just up to it.

    An off-by-one here would silently drop the final line of every
    multi-line citation.
    """
    tree = make_decompile(tmp_path, "WorldGen", ["a", "b", "c", "d", "e"])
    assert mod.resolve("WorldGen", 2, 4, tree) == ["b", "c", "d"]


def test_an_unknown_assembly_resolves_to_none(tmp_path):
    """Neither shape matches anything in this bare tree.

    No Resources/Assets subtree for the prefab name to be found under, and
    "DedicatedServer" alone (no assembly named inside it) is the pre-fix form
    that was never meant to resolve. Both must be reportable, distinguishable
    from an empty file.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a"])
    assert mod.resolve("ControlMappingMenu.prefab", 2456, 2457, tree) is None
    assert mod.resolve("DedicatedServer", 263259, 263262, tree) is None


def test_resolves_a_dedicated_server_citation_from_its_own_tree(tmp_path):
    """The fix is entirely in extract()'s regex.

    The assembly string already carries the embedded "/", and Path's own join
    lands it in the right subdirectory with no extra branch in resolve()
    needed.
    """
    tree = tmp_path / "decompile"
    server = tree / "DedicatedServer"
    server.mkdir(parents=True)
    (server / "Pug.Other.decompiled.cs").write_text("a\nb\nc\n")
    assert mod.resolve("DedicatedServer/Pug.Other", 2, 2, tree) == ["b"]


def test_resolves_an_asset_citation_by_name_under_resources_assets(tmp_path):
    """A `.prefab` citation is found by filename anywhere under `Resources/Assets/`.

    It is found by filename, not by the path segments the citation omits.
    """
    tree = tmp_path / "decompile"
    gameobject = tree / "Resources" / "Assets" / "GameObject"
    gameobject.mkdir(parents=True)
    (gameobject / "ControlMappingMenu.prefab").write_text("a\nb\nc\nd\n")
    assert mod.resolve("ControlMappingMenu.prefab", 2, 3, tree) == ["b", "c"]


def test_an_asset_name_matching_two_files_resolves_to_none(tmp_path):
    """Never guess between them.

    Reported as unresolvable, the same as a citation that matches no file at all.
    """
    tree = tmp_path / "decompile"
    one = tree / "Resources" / "Assets" / "GameObject"
    two = tree / "Resources" / "Assets" / "Prefabs"
    one.mkdir(parents=True)
    two.mkdir(parents=True)
    (one / "Foo.prefab").write_text("a\n")
    (two / "Foo.prefab").write_text("b\n")
    assert mod.resolve("Foo.prefab", 1, 1, tree) is None


def test_an_unrecognised_asset_extension_is_not_searched_for(tmp_path):
    """`.prefab` is the only extension the handbook has cited by name-and-line so far.

    A name ending in something else must fall through to unresolvable
    rather than triggering a Resources/Assets search that was never asked
    for.
    """
    tree = tmp_path / "decompile"
    other = tree / "Resources" / "Assets" / "Material"
    other.mkdir(parents=True)
    (other / "Foo.mat").write_text("a\n")
    assert mod.resolve("Foo.mat", 1, 1, tree) is None


@pytest.mark.parametrize(("first", "last"), [(900, 900), (2, 5), (3, 3)])
def test_a_span_past_the_end_of_the_file_does_not_resolve(tmp_path, first, last):
    """A span the file does not hold in full resolves to nothing, not to what is left of it.

    This used to return the slice: `[]` for a line past the end, and whatever
    was left for a range that ran over it. Both are values a capture can
    record, and a recorded one compares equal to itself on every later run --
    so a mistyped line number would be confirmed forever. An anchored citation never
    had the gap, because `locate` refuses an offset that leaves its element.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
    assert mod.resolve("Pug.Other", first, last, tree) is None


def test_a_span_ending_on_the_last_line_still_resolves(tmp_path):
    """The boundary of the rule above, which an off-by-one would take with it."""
    tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
    assert mod.resolve("Pug.Other", 1, 2, tree) == ["a", "b"]


def test_source_for_resolves_a_decompiled_assembly(tmp_path):
    """The plain case: an assembly name is a file beside the decompile root."""
    tree = make_decompile(tmp_path, "Pug.Other", ["a"])
    assert mod.source_for("Pug.Other", tree) == tree / "Pug.Other.decompiled.cs"


def test_source_for_resolves_a_dedicated_server_assembly(tmp_path):
    """The embedded "/" lands the join in the server tree with no branch of its own."""
    tree = tmp_path / "decompile"
    server = tree / "DedicatedServer"
    server.mkdir(parents=True)
    (server / "Pug.Other.decompiled.cs").write_text("a\n")
    assert mod.source_for("DedicatedServer/Pug.Other", tree) == server / "Pug.Other.decompiled.cs"


def test_source_for_resolves_an_asset_by_name(tmp_path):
    """An asset citation states a filename, so the path segments are searched for."""
    tree = tmp_path / "decompile"
    assets = tree / "Resources" / "Assets" / "GameObject"
    assets.mkdir(parents=True)
    (assets / "ControlMappingMenu.prefab").write_text("a\n")
    assert mod.source_for("ControlMappingMenu.prefab", tree) == assets / "ControlMappingMenu.prefab"


def test_source_for_resolves_a_dependency_source_in_a_clone(tmp_path):
    """A `.cs` citation names a file in a dependency's own clone, not an assembly.

    This is the branch `relocate_citations.source_for` never had, which is how a
    design measurement once put `LocalizationModule.cs` in the wrong anchor tier.
    """
    tree = tmp_path / "decompile"
    module = tree / "CoreLib-source-1.0" / "Submodules" / "Localization"
    module.mkdir(parents=True)
    (module / "LocalizationModule.cs").write_text("a\n")
    assert mod.source_for("LocalizationModule.cs", tree) == (module / "LocalizationModule.cs")


def test_source_for_refuses_an_ambiguous_asset_name(tmp_path):
    """Two files of that name means the citation named neither. Never guess."""
    tree = tmp_path / "decompile"
    for sub in ("A", "B"):
        directory = tree / "Resources" / "Assets" / sub
        directory.mkdir(parents=True)
        (directory / "Thing.prefab").write_text("a\n")
    assert mod.source_for("Thing.prefab", tree) is None


def test_source_for_returns_none_for_an_unknown_name(tmp_path):
    """A name matching no branch resolves to nothing rather than a missing path."""
    tree = tmp_path / "decompile"
    tree.mkdir()
    assert mod.source_for("Nope.Missing", tree) is None


def test_resolve_still_returns_stripped_lines(tmp_path):
    """The regression guard for the extraction: resolve()'s own contract is unchanged.

    `source_for` was lifted out of this function's three branches, so this test
    is what proves the lift moved code rather than behaviour.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["  first", "  second"])
    assert mod.resolve("Pug.Other", 1, 2, tree) == ["first", "second"]


def write_chapter(root, name, text):
    """Write a handbook chapter at `docs/ck/<name>` under `root`, creating the tree if needed."""
    docs = root / "docs" / "ck"
    docs.mkdir(parents=True, exist_ok=True)
    (docs / name).write_text(text)


def test_collects_every_citation_keyed_as_written(tmp_path):
    """collect() keys the corpus by the citation exactly as the prose writes it.

    It walks every chapter under docs/ck/, resolves each citation, and keys
    the corpus as (`Pug.Other:2`, `Pug.Other:3-4`) — not by chapter, line
    number, or some other identity two different citations might share.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a", "b", "c", "d"])
    write_chapter(tmp_path, "one.md", "see `Pug.Other:2` and `Pug.Other:3-4`\n")

    corpus, problems, cited = mod.collect(tmp_path, tree)

    assert corpus == {"Pug.Other:2": ["b"], "Pug.Other:3-4": ["c", "d"]}
    assert problems == []
    assert cited == {"Pug.Other:2", "Pug.Other:3-4"}


def test_reports_an_unresolvable_citation_with_its_location(tmp_path):
    """An unresolvable citation is reported with its chapter, line number and text.

    The message says "no decompiled assembly" — and the citation is still
    recorded in `cited`, which is what lets compare() later tell a citation
    that vanished from the corpus apart from one that merely broke.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a"])
    write_chapter(tmp_path, "ui.md", "line one\nsee `ControlMappingMenu.prefab:2456-2457`\n")

    corpus, problems, cited = mod.collect(tmp_path, tree)

    assert corpus == {}
    assert len(problems) == 1
    assert "ui.md:2" in problems[0]
    assert "ControlMappingMenu.prefab:2456-2457" in problems[0]
    assert "no decompiled assembly" in problems[0]
    # Unresolvable, but still seen — this is what lets compare() tell a
    # citation that vanished apart from one that merely broke.
    assert cited == {"ControlMappingMenu.prefab:2456-2457"}


def test_the_same_citation_twice_collapses_to_one_entry(tmp_path):
    """Two sentences may cite the same line.

    The snapshot is keyed by citation, so this is one entry, not a conflict.
    """
    tree = make_decompile(tmp_path, "Pug.Base", ["a", "b"])
    write_chapter(tmp_path, "one.md", "`Pug.Base:2`\n")
    write_chapter(tmp_path, "two.md", "also `Pug.Base:2`\n")

    corpus, problems, cited = mod.collect(tmp_path, tree)

    assert corpus == {"Pug.Base:2": ["b"]}
    assert problems == []
    assert cited == {"Pug.Base:2"}


def test_no_drift_reports_nothing():
    """Baseline: when the corpus matches the snapshot exactly, compare() reports nothing."""
    assert mod.compare({"Pug.Other:2": ["b"]}, {"Pug.Other:2": ["b"]}, {"Pug.Other:2"}) == []


def test_a_changed_line_is_reported_with_both_texts():
    """A citation whose text changed is reported with both the old and the new text.

    That is what makes the drift readable without opening the file.
    """
    problems = mod.compare({"Pug.Other:2": ["now()"]}, {"Pug.Other:2": ["then()"]}, {"Pug.Other:2"})
    assert len(problems) == 1
    assert "Pug.Other:2" in problems[0]
    assert "then()" in problems[0] and "now()" in problems[0]


def test_a_citation_missing_from_the_snapshot_is_reported_as_unrecorded():
    """A citation collect() resolved but the snapshot has never seen is reported as unrecorded.

    Distinct from a citation whose text changed.
    """
    problems = mod.compare({"Pug.Base:9": ["x"]}, {}, {"Pug.Base:9"})
    assert len(problems) == 1
    assert "not in the snapshot" in problems[0]


def test_a_snapshot_entry_no_longer_cited_is_reported_as_stale():
    """Not an error in the handbook — a sentence was removed or reworded.

    It is reported so --capture is a deliberate act rather than silent
    bookkeeping. `cited` is empty: the key is genuinely absent, not merely
    unresolvable.
    """
    problems = mod.compare({}, {"Pug.Base:9": ["x"]}, set())
    assert len(problems) == 1
    assert "no longer cited" in problems[0]


def test_an_unresolvable_citation_is_not_also_reported_as_uncited():
    """The case compare() used to get wrong.

    An assembly that disappears makes its citation unresolvable (so it never
    enters `corpus`), but the citation is still sitting right there in the
    handbook (so it is in `cited`). Reporting it as "no longer cited
    anywhere" would read as "stale snapshot entry, delete it" — which would
    erase the recorded text, the only thing left saying what the line used to
    hold.
    """
    problems = mod.compare({}, {"PugMod.Platform:2": ["old text"]}, {"PugMod.Platform:2"})
    assert problems == []


def test_a_line_that_vanished_is_reported_as_past_the_end():
    """An absolute citation the file no longer reaches names that cause.

    It shares the unresolved outcome with a renamed member, but a bare line
    number names no member, so "was renamed" would send the reader looking for
    something that never existed.
    """
    problems = mod.compare(
        {"Pug.Other:900": None}, {"Pug.Other:900": ["gone()"]}, {"Pug.Other:900"}
    )
    assert problems == ["Pug.Other:900  points past the end of the file  was: gone()"]


def test_an_empty_record_is_rendered_readably():
    """A snapshot from before a line past the end stopped being captured may hold one."""
    problems = mod.compare({"Pug.Other:2": ["b"]}, {"Pug.Other:2": []}, {"Pug.Other:2"})
    assert problems == ["Pug.Other:2  was: (past end of file)  now: b"]


def test_capture_writes_a_snapshot_and_succeeds(tmp_path, capsys):
    """--capture end-to-end.

    It resolves the one citation in the chapter, writes it into the
    snapshot JSON's `citations` key, exits 0, and prints confirmation.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
    write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
    snapshot = tmp_path / "snap.json"

    code = mod.main(
        [
            "x",
            "--capture",
            "--game-version",
            "1.2.1.5-8be0",
            "--decompile",
            str(tree),
            "--snapshot",
            str(snapshot),
            str(tmp_path),
        ]
    )

    assert code == 0
    assert json.loads(snapshot.read_text())["citations"] == {"Pug.Other:2": ["b"]}
    assert "captured" in capsys.readouterr().out


def test_capture_stores_the_game_version(tmp_path, capsys):
    """--capture also records the `--game-version` value into the snapshot JSON.

    It echoes the value on stdout too, so a later compare run can report
    which game version the snapshot reflects.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
    write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
    snapshot = tmp_path / "snap.json"

    code = mod.main(
        [
            "x",
            "--capture",
            "--game-version",
            "1.2.1.5-8be0",
            "--decompile",
            str(tree),
            "--snapshot",
            str(snapshot),
            str(tmp_path),
        ]
    )

    assert code == 0
    assert json.loads(snapshot.read_text())["game_version"] == "1.2.1.5-8be0"
    assert "1.2.1.5-8be0" in capsys.readouterr().out


def test_capture_without_game_version_is_rejected(tmp_path):
    """--game-version is required with --capture, not optional.

    A capture that silently recorded no version would reproduce the exact
    defect the flag exists to close.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a"])
    write_chapter(tmp_path, "one.md", "`Pug.Other:1`\n")
    snapshot = tmp_path / "snap.json"

    with pytest.raises(SystemExit):
        mod.main(
            [
                "x",
                "--capture",
                "--decompile",
                str(tree),
                "--snapshot",
                str(snapshot),
                str(tmp_path),
            ]
        )


def test_compare_prints_the_recorded_game_version(tmp_path, capsys):
    """The default (compare) mode prints the game version recorded in the snapshot.

    That way a drift report says which build it is comparing against.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
    write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
    snapshot = tmp_path / "snap.json"
    snapshot.write_text(
        json.dumps({"citations": {"Pug.Other:2": ["b"]}, "game_version": "1.2.1.5-8be0"})
    )

    code = mod.main(["x", "--decompile", str(tree), "--snapshot", str(snapshot), str(tmp_path)])

    assert code == 0
    assert "1.2.1.5-8be0" in capsys.readouterr().out


def test_a_versionless_snapshot_is_handled_not_crashed(tmp_path, capsys):
    """A snapshot captured before --game-version existed has no `game_version` key.

    It must be usable, not fatal — handled with a message asking for a
    recapture, not a `KeyError`. The fix for a versionless snapshot is a
    recapture, not a traceback.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
    write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
    snapshot = tmp_path / "snap.json"
    snapshot.write_text(json.dumps({"citations": {"Pug.Other:2": ["b"]}}))

    code = mod.main(["x", "--decompile", str(tree), "--snapshot", str(snapshot), str(tmp_path)])

    assert code == 0
    assert "no recorded game version" in capsys.readouterr().out


def test_a_changed_line_makes_the_default_mode_fail(tmp_path, capsys):
    """End-to-end: a drifted line makes a plain (compare) run fail.

    After a capture, changing the decompiled line the snapshot recorded
    makes the run exit 1 and print the new text.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
    write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
    snapshot = tmp_path / "snap.json"
    mod.main(
        [
            "x",
            "--capture",
            "--game-version",
            "1.2.1.5-8be0",
            "--decompile",
            str(tree),
            "--snapshot",
            str(snapshot),
            str(tmp_path),
        ]
    )

    (tree / "Pug.Other.decompiled.cs").write_text("a\nCHANGED\n")
    code = mod.main(["x", "--decompile", str(tree), "--snapshot", str(snapshot), str(tmp_path)])

    assert code == 1
    assert "CHANGED" in capsys.readouterr().out


def test_a_missing_snapshot_says_what_to_run_rather_than_crashing(tmp_path, capsys):
    """A snapshot path that does not exist yet fails informatively, not with a crash.

    Running without --capture against it prints "--capture" as the fix,
    rather than raising on the missing file.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
    write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")

    code = mod.main(
        [
            "x",
            "--decompile",
            str(tree),
            "--snapshot",
            str(tmp_path / "nope.json"),
            str(tmp_path),
        ]
    )

    assert code == 1
    assert "--capture" in capsys.readouterr().out


def test_an_unresolvable_citation_fails_even_when_nothing_drifted(tmp_path, capsys):
    """An unresolvable citation must fail the run even when nothing in the snapshot drifted.

    Otherwise it stays invisible forever, since it can never drift if it
    never resolved in the first place. The bare "DedicatedServer:NNNN" form
    (no assembly named inside it) stands in for "names something resolve()
    does not model"; it is the pre-fix shape, not one the handbook writes
    any more.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a"])
    write_chapter(tmp_path, "m.md", "`DedicatedServer:263259-263262`\n")
    snapshot = tmp_path / "snap.json"
    snapshot.write_text(json.dumps({"citations": {}}))

    code = mod.main(["x", "--decompile", str(tree), "--snapshot", str(snapshot), str(tmp_path)])

    assert code == 1
    assert "no decompiled assembly" in capsys.readouterr().out


def test_an_assembly_that_disappears_is_not_also_reported_as_uncited(tmp_path, capsys):
    """Reproduces what a real game update produced.

    An assembly renamed out from under a citation makes it unresolvable, but
    the citation is still sitting right there in the handbook — it must not
    ALSO be reported as "no longer cited anywhere", which reads as "stale
    snapshot entry, clean it up with --capture" and would delete the only
    remaining record of what the line used to say.
    """
    tree = make_decompile(tmp_path, "Pug.Other", ["a"])
    write_chapter(tmp_path, "one.md", "`PugMod.Platform:2`\n")
    snapshot = tmp_path / "snap.json"
    snapshot.write_text(json.dumps({"citations": {"PugMod.Platform:2": ["old text"]}}))

    code = mod.main(["x", "--decompile", str(tree), "--snapshot", str(snapshot), str(tmp_path)])
    out = capsys.readouterr().out

    assert code == 1
    assert "no decompiled assembly" in out
    assert "no longer cited anywhere" not in out


class TestSourceCloneResolution:
    """A citation can name a file in an open-source dependency's own sources.

    Those sit beside the decompiled assemblies rather than among them, so they
    need their own lookup — and the handbook states a filename, not a path.
    """

    def _clone(self, tmp_path, rel, text):
        p = tmp_path / "CoreLib-source-4.0.5" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def test_a_cs_file_in_a_source_clone_resolves(self, tmp_path):
        """A `.cs` citation resolves by searching the dependency clone's own tree.

        It searches recursively for that filename, the same way an asset
        citation searches `Resources/Assets/`.
        """
        self._clone(tmp_path, "Assets/CoreLib/LocalizationModule.cs", "a\nb\nc\n")
        assert mod.resolve("LocalizationModule.cs", 2, 2, tmp_path) == ["b"]

    def test_an_ambiguous_filename_resolves_to_nothing(self, tmp_path):
        """Two files of the same name cannot be told apart from a citation that gives only the name.

        resolve() reports this as unresolvable rather than guessing between them.
        """
        self._clone(tmp_path, "a/Thing.cs", "x\n")
        self._clone(tmp_path, "b/Thing.cs", "y\n")
        assert mod.resolve("Thing.cs", 1, 1, tmp_path) is None

    def test_an_absent_file_resolves_to_nothing(self, tmp_path):
        """A filename matching no file under any source clone resolves to None.

        The same outcome as an ambiguous match — both are simply
        "unresolvable" to a caller.
        """
        (tmp_path / "CoreLib-source-4.0.5").mkdir(parents=True)
        assert mod.resolve("Missing.cs", 1, 1, tmp_path) is None

    def test_a_decompiled_assembly_still_wins(self, tmp_path):
        """The decompiled-assembly path is tried first, before any source-clone search.

        A `.cs` file that happens to share the assembly's own name must not
        shadow it.
        """
        (tmp_path / "Pug.Other.decompiled.cs").write_text("real\n")
        assert mod.resolve("Pug.Other", 1, 1, tmp_path) == ["real"]


# --- resolving through a symbol ----------------------------------------------

SOURCE = ["class Foo", "{", "  void Bar()", "  {", "    x();", "  }", "}"]


def test_resolves_a_symbol_anchored_citation(tmp_path):
    """The point of the change: the line comes from the member, not from a count."""
    tree = make_decompile(tmp_path, "A", SOURCE)
    assert mod.resolve_citation(parse("A:Foo:Bar:3"), tree) == ["x();"]


def test_an_old_form_citation_still_resolves(tmp_path):
    """Both grammars coexist until the last chapter is migrated."""
    tree = make_decompile(tmp_path, "A", ["one", "two"])
    assert mod.resolve_citation(parse("A:2"), tree) == ["two"]


def test_an_absolute_citation_resolves_without_a_structure(tmp_path):
    """A `.prefab` has no elements, and the escape hatch has to keep working."""
    assets = tmp_path / "decompile" / "Resources" / "Assets" / "GameObject"
    assets.mkdir(parents=True)
    (assets / "Thing.prefab").write_text("a\nb\nc\n")
    assert mod.resolve_citation(parse("Thing.prefab:2"), tmp_path / "decompile") == ["b"]


def test_a_range_resolves_to_every_line_it_spans(tmp_path):
    """127 of the handbook's citations are ranges."""
    tree = make_decompile(tmp_path, "A", SOURCE)
    assert mod.resolve_citation(parse("A:Foo:Bar:1-3"), tree) == ["void Bar()", "{", "x();"]


def test_a_renamed_member_does_not_resolve(tmp_path):
    """The third outcome, and the reason for the whole change.

    Under absolute line numbers the citation would still point somewhere, and
    the checker would report a text change that reads like a code edit -- or
    nothing at all, if the text happened to match.
    """
    tree = make_decompile(tmp_path, "A", ["class Foo", "{", "  void Renamed()", "  {", "    x();"])
    assert mod.resolve_citation(parse("A:Foo:Bar:3"), tree) is None


@pytest.mark.parametrize(
    ("token", "expected"),
    [("A:Foo:Bar", ["void Bar()"]), ("A:Foo", ["class Foo"])],
)
def test_a_citation_naming_an_element_without_a_line_resolves_to_its_first(
    tmp_path, token, expected
):
    """Grammar forms 3 and 4 carry no location, and `locate` supports them.

    These call sites used to assume one and raised `TypeError` on the
    arithmetic -- which in the style checker is the blocking traceback
    `structural_available` exists to prevent, and `Citation`'s own docstring
    says the next plan will build citations by hand.
    """
    tree = make_decompile(tmp_path, "A", SOURCE)
    assert mod.resolve_citation(parse(token), tree) == expected


def test_a_member_anchor_into_a_non_csharp_file_is_reported_as_such(tmp_path):
    """Not as a rename, which is a cause a `.prefab` cannot have.

    Several causes share one `None` from `resolve_citation`, and `compare` turns
    that into a sentence. Saying "the class or member is gone" about a file
    that has no classes at all is a false cause on a gate that blocks, so this
    one is separated before it ever becomes a `None`.
    """
    tree = tmp_path / "decompile"
    assets = tree / "Resources" / "Assets" / "GameObject"
    assets.mkdir(parents=True)
    (assets / "Thing.prefab").write_text("m_Name: Thing\n")
    write_chapter(tmp_path, "a.md", "see `Thing.prefab:Foo:Bar:1` here\n")

    corpus, problems, _ = mod.collect(tmp_path, tree)

    assert corpus == {}
    assert problems == [
        "a.md:1  Thing.prefab:Foo:Bar:1  Thing.prefab is not C#, so it has no elements to name"
    ]


def test_an_unresolvable_assembly_does_not_resolve(tmp_path):
    """Distinct from a renamed member only in the message the caller writes."""
    tree = make_decompile(tmp_path, "A", SOURCE)
    assert mod.resolve_citation(parse("Absent:Foo:Bar:1"), tree) is None


def test_collect_keys_the_corpus_on_the_citation_as_written(tmp_path):
    """One chapter, both grammars, two keys -- the coexistence the migration needs."""
    tree = make_decompile(tmp_path, "A", SOURCE)
    write_chapter(tmp_path, "a.md", "see `A:Foo:Bar:3` and `A:2` here\n")
    corpus, problems, _ = mod.collect(tmp_path, tree)
    assert set(corpus) == {"A:Foo:Bar:3", "A:2"}
    assert problems == []


def test_collect_records_an_unresolved_citation_rather_than_dropping_it(tmp_path):
    """compare() has to tell "stopped resolving" from "never seen"."""
    tree = make_decompile(tmp_path, "A", SOURCE)
    write_chapter(tmp_path, "a.md", "see `A:Foo:Gone:1` here\n")
    corpus, _, seen = mod.collect(tmp_path, tree)
    assert corpus == {"A:Foo:Gone:1": None}
    assert seen == {"A:Foo:Gone:1"}


UNRESOLVED = (
    "no longer resolves — the class or member is gone, shorter than the cited line, "
    "or no longer named unambiguously"
)


def test_a_citation_that_stopped_resolving_is_reported_as_such():
    """The third drift outcome, distinct from "not in the snapshot".

    The two prescribe opposite actions: one says re-anchor the citation, the
    other says capture it. Reporting a rename as the latter would write the
    missing symbol into the snapshot as though it were fine.
    """
    problems = mod.compare({"A:Foo:Bar:3": None}, {"A:Foo:Bar:3": ["x();"]}, {"A:Foo:Bar:3"})
    assert problems == [f"A:Foo:Bar:3  {UNRESOLVED}  was: x();"]


@pytest.mark.parametrize("token", ["A:Foo:Gone:1", "A:Gone:1", "A:Foo:Bar:900", "A:Foo:Twin:1"])
def test_an_unresolved_anchor_names_every_cause_it_can_have(tmp_path, token):
    """Gone, shorter than the offset, or ambiguous: `locate` answers all three alike.

    Naming only the rename was wrong for citations the 1.3.1 update left
    unresolved: in some, the member was still there and had merely got shorter.
    """
    source = ["class Foo", "{", "void Bar()", "{", "}", "void Twin()", "{", "}"]
    tree = make_decompile(tmp_path, "A", [*source, "void Twin()", "{", "}", "}"])
    write_chapter(tmp_path, "a.md", f"`{token}`\n")
    corpus, _, cited = mod.collect(tmp_path, tree)
    assert mod.compare(corpus, {}, cited) == [f"{token}  {UNRESOLVED}"]


def test_an_unresolved_citation_is_not_also_reported_as_stale():
    """The existing rule, extended to the new outcome: never say "delete this"."""
    problems = mod.compare({"A:Foo:Bar:3": None}, {"A:Foo:Bar:3": ["x();"]}, {"A:Foo:Bar:3"})
    assert not any("no longer cited" in p for p in problems)


def test_capture_leaves_out_a_citation_that_does_not_resolve(tmp_path, capsys):
    """The snapshot records what a cited line says, and null is not something a line can say.

    So the entry is omitted and reported, which keeps capture's promise --
    record what resolved -- without writing a vanished symbol in as though it
    were fine.
    """
    tree = make_decompile(tmp_path, "A", SOURCE)
    write_chapter(tmp_path, "a.md", "see `A:Foo:Bar:3` and `A:Foo:Gone:1` here\n")
    snapshot = tmp_path / "snap.json"

    code = mod.main(
        [
            "prog",
            str(tmp_path),
            "--capture",
            "--game-version",
            "1.3.0.6-6e73",
            "--decompile",
            str(tree),
            "--snapshot",
            str(snapshot),
        ]
    )

    assert code == 0
    assert set(json.loads(snapshot.read_text())["citations"]) == {"A:Foo:Bar:3"}
    assert f"A:Foo:Gone:1  {UNRESOLVED}; not captured" in capsys.readouterr().out


def run_drift(root, tree, snapshot, *flags):
    """Run the checker the way the command line does, against a throwaway snapshot."""
    return mod.main(["x", *flags, "--decompile", str(tree), "--snapshot", str(snapshot), str(root)])


CAPTURE = ("--capture", "--game-version", "1.3.1.3-35bc")


class TestCaptureDoesNotLoseRecords:
    """`--capture` rewrites the only record of what each cited line said.

    Most tests here are a way that record was once dropped, overwritten or
    mislabelled while the run reported success. The rest hold what a fix could
    have broken: that capture still cleans up, and still repairs.
    """

    @pytest.mark.parametrize("chapter", [None, "prose without a citation\n"])
    @pytest.mark.parametrize("flags", [CAPTURE, ()])
    def test_an_empty_census_is_refused_and_writes_nothing(self, tmp_path, capsys, flags, chapter):
        """No citation found means "not looked at", never "nothing is cited".

        `root` used to default to the working directory while the snapshot is found
        beside the script, so running this from `utils/` read no chapter at all
        -- and a capture then emptied the snapshot and exited 0. A compare from
        the same directory went on to print "OK — 0 citation(s)".
        """
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        if chapter is not None:
            write_chapter(tmp_path, "one.md", chapter)
        snapshot = tmp_path / "snap.json"
        before = json.dumps({"citations": {"Pug.Other:2": ["b"]}, "game_version": "old"})
        snapshot.write_text(before)

        code = run_drift(tmp_path, tree, snapshot, *flags)

        assert code == 1
        assert snapshot.read_text() == before
        out = capsys.readouterr().out
        assert f"no citation found in {tmp_path.resolve() / 'docs' / 'ck'}" in out

    def test_an_empty_census_is_refused_even_against_an_empty_snapshot(self, tmp_path, capsys):
        """The state a wiped snapshot leaves behind, where nothing differs from nothing."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a"])
        snapshot = tmp_path / "snap.json"
        snapshot.write_text(json.dumps({"citations": {}, "game_version": "old"}))

        assert run_drift(tmp_path, tree, snapshot) == 1
        assert "OK" not in capsys.readouterr().out

    @pytest.mark.parametrize("name", ["Unrelated", "Pug.Other"])
    def test_a_capture_that_resolves_nothing_is_refused(self, tmp_path, capsys, name):
        """A decompile that answers no citation at all is the wrong one.

        Both ways of answering none: no such file, and a file of that name whose
        content is another build's.
        """
        tree = make_decompile(tmp_path, name, ["a"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
        snapshot = tmp_path / "snap.json"
        before = json.dumps({"citations": {"Pug.Other:2": ["b"]}, "game_version": "old"})
        snapshot.write_text(before)

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 1
        assert snapshot.read_text() == before
        assert str(tree) in capsys.readouterr().out

    def test_a_line_past_the_end_is_not_captured(self, tmp_path, capsys):
        """A mistyped line number has to keep failing instead of being recorded as `[]`."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2` and `Pug.Other:900`\n")
        snapshot = tmp_path / "snap.json"

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        assert json.loads(snapshot.read_text())["citations"] == {"Pug.Other:2": ["b"]}
        assert "Pug.Other:900  points past the end of the file; not captured" in (
            capsys.readouterr().out
        )
        assert run_drift(tmp_path, tree, snapshot) == 1

    @pytest.mark.parametrize(
        "token", ["Pug.Other:Foo:Gone:1", "Pug.Other:900", "PugMod.Platform:2"]
    )
    def test_the_record_of_an_unresolved_citation_survives(self, tmp_path, capsys, token):
        """Renamed member, shrunk file, missing assembly: the old text is all that is left.

        The claim in the handbook was weighed against it, so whoever repairs the
        citation needs it. Capture used to rebuild the snapshot from what
        resolved and so deleted it.
        """
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", f"`Pug.Other:2` and `{token}`\n")
        snapshot = tmp_path / "snap.json"
        snapshot.write_text(json.dumps({"citations": {token: ["old text"]}}))

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        assert json.loads(snapshot.read_text())["citations"] == {
            "Pug.Other:2": ["b"],
            token: ["old text"],
        }
        assert "kept the earlier record of 1 citation(s)" in capsys.readouterr().out
        # Kept, not confirmed: the next compare still names it.
        assert run_drift(tmp_path, tree, snapshot) == 1
        assert token in capsys.readouterr().out

    def test_the_record_of_a_citation_nobody_writes_any_more_is_still_dropped(self, tmp_path):
        """Keeping is for citations still in the handbook; cleaning up is what capture is for.

        One citation is unresolved, so keeping and dropping are tested together.
        """
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2` and `Pug.Other:900`\n")
        snapshot = tmp_path / "snap.json"
        records = {"Pug.Other:1": ["a"], "Pug.Other:2": ["b"], "Pug.Other:900": ["old"]}
        snapshot.write_text(json.dumps({"citations": records}))

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        assert set(json.loads(snapshot.read_text())["citations"]) == {
            "Pug.Other:2",
            "Pug.Other:900",
        }

    def test_an_empty_record_is_not_kept(self, tmp_path, capsys):
        """An `[]` says nothing, so it is not evidence to preserve.

        Nor is it "no longer cited": the citation is still in the handbook.
        """
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2` and `Pug.Other:900`\n")
        snapshot = tmp_path / "snap.json"
        snapshot.write_text(json.dumps({"citations": {"Pug.Other:900": []}}))

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        assert set(json.loads(snapshot.read_text())["citations"]) == {"Pug.Other:2"}
        assert "no longer cited" not in capsys.readouterr().out

    def test_a_conflicted_snapshot_is_replaced_when_everything_resolves(self, tmp_path):
        """Re-capturing is how a snapshot left conflicted by a rebase gets repaired."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
        snapshot = tmp_path / "snap.json"
        snapshot.write_text('<<<<<<< HEAD\n{"citations": {}}\n')

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        assert json.loads(snapshot.read_text())["citations"] == {"Pug.Other:2": ["b"]}

    def test_a_conflicted_snapshot_is_refused_when_a_record_may_be_in_it(self, tmp_path, capsys):
        """With a citation unresolved, the unreadable file may hold its only record."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2` and `Pug.Other:900`\n")
        snapshot = tmp_path / "snap.json"
        before = '<<<<<<< HEAD\n{"citations": {"Pug.Other:900": ["old text"]}}\n'
        snapshot.write_text(before)

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 1
        assert snapshot.read_text() == before
        assert "Pug.Other:900" in capsys.readouterr().out

    @pytest.mark.parametrize(
        "content",
        [
            b'{"citations": {"Pug.Other:900": ["\xff"]}}',
            b"[]",
            b'{"game_version": "x"}',
            b'{"citations": {}, "carried_over": []}',
            b'{"citations": {}, "relocated_from": []}',
        ],
    )
    def test_a_snapshot_of_the_wrong_shape_counts_as_unreadable(self, tmp_path, capsys, content):
        """Undecodable, a list, no `citations` key, marks that are not an object.

        None of them says "no earlier record".
        """
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2` and `Pug.Other:900`\n")
        snapshot = tmp_path / "snap.json"
        snapshot.write_bytes(content)

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 1
        assert snapshot.read_bytes() == content
        assert str(snapshot) in capsys.readouterr().out
        # The compare has nothing to hold the handbook against either.
        assert run_drift(tmp_path, tree, snapshot) == 1
        assert str(snapshot) in capsys.readouterr().out

    def test_kept_and_lost_records_are_told_apart(self, tmp_path, capsys):
        """Each unresolved citation says what became of its record, whatever stopped it."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(
            tmp_path, "one.md", "`Pug.Other:2`, `Pug.Other:800`, `Pug.Other:900`, `Gone.Dll:1`\n"
        )
        snapshot = tmp_path / "snap.json"
        snapshot.write_text(json.dumps({"citations": {"Pug.Other:900": ["old"]}}))

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        out = capsys.readouterr().out
        assert "captured 1 citation(s)" in out
        assert "kept the earlier record of 1 citation(s)" in out
        assert "Pug.Other:800  points past the end of the file; not captured" in out
        assert "Pug.Other:900  points past the end of the file; earlier record kept" in out
        assert "Gone.Dll:1  not captured" in out

    def test_a_kept_record_carries_the_build_it_was_read_from(self, tmp_path, capsys):
        """The file's one `game_version` would claim the old text for the new build.

        A decompile holding one assembly would capture that one's records, keep
        all the others, and label them with its own version; a compare against
        the older, complete tree would then certify them under that label.
        """
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2` and `Pug.Other:900`\n")
        snapshot = tmp_path / "snap.json"
        snapshot.write_text(
            json.dumps({"citations": {"Pug.Other:900": ["old"]}, "game_version": "1.2.1.5-8be0"})
        )

        for version in ("1.3.0.6-6e73", "1.3.1.3-35bc"):
            flags = ("--capture", "--game-version", version)
            assert run_drift(tmp_path, tree, snapshot, *flags) == 0
            document = json.loads(snapshot.read_text())
            assert document["game_version"] == version
            assert document["carried_over"] == {"Pug.Other:900": "1.2.1.5-8be0"}

        capsys.readouterr()
        run_drift(tmp_path, tree, snapshot)
        out = capsys.readouterr().out
        assert "1 record(s) in the snapshot were kept unresolved, read from 1.2.1.5-8be0" in out

    def test_a_compare_says_that_relocated_records_await_a_capture(self, tmp_path, capsys):
        """They compare equal under a `game_version` whose line numbers they no longer have."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
        snapshot = tmp_path / "snap.json"
        snapshot.write_text(
            json.dumps(
                {
                    "citations": {"Pug.Other:2": ["b"]},
                    "relocated_from": {"Pug.Other:2": "Pug.Other:1"},
                }
            )
        )

        assert run_drift(tmp_path, tree, snapshot) == 0
        assert "1 record(s) relocated since that capture" in capsys.readouterr().out

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        assert "relocated_from" not in json.loads(snapshot.read_text())
        capsys.readouterr()
        assert run_drift(tmp_path, tree, snapshot) == 0
        assert "relocated" not in capsys.readouterr().out

    def test_a_record_that_resolves_again_is_no_longer_marked(self, tmp_path, capsys):
        """The mark goes with the reason for it, so a clean snapshot has no such key."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
        snapshot = tmp_path / "snap.json"
        snapshot.write_text(
            json.dumps(
                {"citations": {"Pug.Other:2": ["b"]}, "carried_over": {"Pug.Other:2": "old"}}
            )
        )

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        assert set(json.loads(snapshot.read_text())) == {"citations", "game_version"}
        assert "kept the earlier" not in capsys.readouterr().out

    def test_a_capture_names_every_record_it_changes(self, tmp_path, capsys):
        """Overwritten and dropped records are the damage itself, whatever caused it.

        A wrong tree, a stale handbook as root, or drift nobody has read yet:
        each replaced records while the run said how many it had captured and not
        which.
        """
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b", "c"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:1`, `Pug.Other:2`, `Pug.Other:3`\n")
        snapshot = tmp_path / "snap.json"
        records = {"Pug.Other:1": ["a"], "Pug.Other:2": ["was b"], "Pug.Other:9": ["uncited"]}
        snapshot.write_text(json.dumps({"citations": records}))

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        out = capsys.readouterr().out
        assert "1 record(s) overwritten, 1 dropped, 1 new" in out
        assert "Pug.Other:3  new  now: c" in out
        assert "Pug.Other:2  overwritten  was: was b  now: b" in out
        assert "Pug.Other:9  dropped, no longer cited anywhere  was: uncited" in out
        assert "Pug.Other:1  " not in out

    @pytest.mark.parametrize("before", [None, "<<<<<<< HEAD\n"])
    def test_a_capture_says_when_it_had_nothing_to_compare_with(self, tmp_path, capsys, before):
        """No change reported and no comparison made have to read differently."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
        snapshot = tmp_path / "snap.json"
        if before is not None:
            snapshot.write_text(before)

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 0
        out = capsys.readouterr().out
        assert "nothing was compared" in out
        assert " new" not in out
        # The file was just repaired, so the present tense would be false.
        assert "cannot be read" not in out

    def test_a_version_the_decompile_contradicts_is_refused(self, tmp_path, capsys):
        """The checkout names its own build, so the flag need not be taken on trust."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        (tree / "README.md").write_text("# Core Keeper decompile — `1.3.0.6-6e73`\n")
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
        snapshot = tmp_path / "snap.json"

        assert run_drift(tmp_path, tree, snapshot, *CAPTURE) == 1
        assert not snapshot.exists()
        assert "1.3.0.6-6e73" in capsys.readouterr().out

        matching = ("--capture", "--game-version", "1.3.0.6-6e73")
        assert run_drift(tmp_path, tree, snapshot, *matching) == 0
        assert "unchecked" not in capsys.readouterr().out

    def test_a_version_nothing_can_contradict_is_called_unchecked(self, tmp_path, capsys):
        """A checkout without its README, as the oldest one here is, cannot confirm the flag."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")

        assert run_drift(tmp_path, tree, tmp_path / "snap.json", *CAPTURE) == 0
        assert "does not name its build, so that version is unchecked" in capsys.readouterr().out

    def test_a_compare_names_the_build_it_read(self, tmp_path, capsys):
        """Differing builds are normal after an update, and exactly what must not go unsaid."""
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        (tree / "README.md").write_text("# Core Keeper decompile — `1.3.0.6-6e73`\n")
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
        snapshot = tmp_path / "snap.json"
        snapshot.write_text(
            json.dumps({"citations": {"Pug.Other:2": ["b"]}, "game_version": "1.3.1.3-35bc"})
        )

        assert run_drift(tmp_path, tree, snapshot) == 0
        out = capsys.readouterr().out
        assert "1.3.1.3-35bc" in out
        assert "1.3.0.6-6e73" in out

    @pytest.mark.parametrize("flags", [CAPTURE, ()])
    def test_a_run_names_the_handbook_it_read(self, tmp_path, capsys, flags):
        """The root no longer follows the working directory, so the output has to say it.

        Started from inside a worktree, the main checkout's script reads the
        main checkout's handbook. An OK that does not say so reads as one about
        the chapter just edited.
        """
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
        snapshot = tmp_path / "snap.json"
        snapshot.write_text(json.dumps({"citations": {"Pug.Other:2": ["b"]}}))

        assert run_drift(tmp_path, tree, snapshot, *flags) == 0
        assert str(tmp_path.resolve() / "docs" / "ck") in capsys.readouterr().out

    def test_the_default_root_is_the_snapshots_own_repository(self, tmp_path, monkeypatch, capsys):
        """The reported case itself: started in `utils/`, with no root named."""
        assert mod.DEFAULT_SNAPSHOT.is_relative_to(mod.DEFAULT_ROOT)
        tree = make_decompile(tmp_path, "Pug.Other", ["a", "b"])
        write_chapter(tmp_path, "one.md", "`Pug.Other:2`\n")
        snapshot = tmp_path / "snap.json"
        elsewhere = tmp_path / "utils"
        elsewhere.mkdir()
        monkeypatch.setattr(mod, "DEFAULT_ROOT", tmp_path)
        monkeypatch.chdir(elsewhere)

        code = mod.main(["x", *CAPTURE, "--decompile", str(tree), "--snapshot", str(snapshot)])

        assert code == 0
        assert json.loads(snapshot.read_text())["citations"] == {"Pug.Other:2": ["b"]}
