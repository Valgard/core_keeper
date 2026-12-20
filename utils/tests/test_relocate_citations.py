"""Tests for relocate_citations.

The pieces worth testing are the ones that can be wrong quietly: finding a
recorded line sequence in a changed file, rewriting a citation without
disturbing the span it covers or anything around it, and applying the result
without two citations becoming one.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import relocate_citations as mod
from relocate_citations import find_sequence
from relocate_citations import relocate
from relocate_citations import rewrite_chapter


class TestFindSequence:
    """Coverage for find_sequence() -- locating a recorded run of lines in a file."""

    def test_single_line_found_once(self):
        """A single-line needle present exactly once is found at its correct position."""
        assert find_sequence(["a", "b", "c"], ["b"]) == [2]

    def test_multi_line_sequence_must_be_consecutive(self):
        """A multi-line needle matches only where its lines are consecutive."""
        haystack = ["a", "b", "c", "b", "x", "c"]
        assert find_sequence(haystack, ["b", "c"]) == [2]

    def test_reports_every_occurrence(self):
        """Every occurrence of the needle is reported, not only the first."""
        assert find_sequence(["x", "y", "x", "y"], ["x", "y"]) == [1, 3]

    def test_absent_sequence_is_empty(self):
        """A needle that appears nowhere returns no matches, not a sentinel value."""
        assert find_sequence(["a", "b"], ["c"]) == []

    def test_empty_needle_matches_nothing(self):
        """An empty needle matches nothing, rather than every position.

        An empty record says nothing about where its line went; matching it
        everywhere would place such a citation wherever its neighbours moved
        and call that found.
        """
        assert find_sequence(["a", "b"], []) == []

    def test_sequence_running_past_the_end_does_not_match(self):
        """A needle whose tail runs past the file end is not accepted as a partial match."""
        assert find_sequence(["a", "b"], ["b", "c"]) == []


class TestRelocate:
    """Coverage for relocate() -- placing a citation's text at its current line, or why not."""

    def _source(self, tmp_path, lines):
        p = tmp_path / "X.decompiled.cs"
        p.write_text("\n".join(lines))
        return p

    def test_unchanged_when_text_is_still_at_the_old_line(self, tmp_path):
        """Text still at its recorded line is reported unchanged, not as a move in place."""
        src = self._source(tmp_path, ["a", "b", "c"])
        assert relocate(["b"], 2, src) == (2, "unchanged", "")

    def test_moved_reports_the_new_line(self, tmp_path):
        """Text at a different line than recorded is reported moved, giving the new line."""
        src = self._source(tmp_path, ["new", "a", "b", "c"])
        line, verdict, _ = relocate(["b"], 2, src)
        assert (line, verdict) == (3, "moved")

    def test_gone_when_the_text_is_absent(self, tmp_path):
        """Recorded text no longer present in the file is reported gone, not pinned to a line."""
        src = self._source(tmp_path, ["a", "c"])
        line, verdict, _ = relocate(["b"], 2, src)
        assert line is None and verdict == "gone"

    def test_ambiguous_picks_nearest_and_says_so(self, tmp_path):
        """Several equally plausible matches, with no anchors, resolve to the nearest one.

        The verdict's detail also names how many candidates it was chosen among.
        """
        src = self._source(tmp_path, ["b", "x", "x", "x", "b", "x", "x", "b"])
        line, verdict, detail = relocate(["b"], 7, src)
        assert (line, verdict) == (8, "ambiguous")
        assert "3 matches" in detail

    def test_an_equidistant_tie_resolves_to_the_earlier_line(self, tmp_path):
        """An equidistant tie between two candidates resolves to the earlier line.

        The choice is arbitrary -- a tie has no right answer -- but pinned here
        so it cannot silently drift, since the verdict is "ambiguous" either way
        and only a human ever acts on it.
        """
        src = self._source(tmp_path, ["b", "x", "b"])
        line, verdict, _ = relocate(["b"], 2, src)
        assert (line, verdict) == (1, "ambiguous")

    def test_indentation_is_ignored(self, tmp_path):
        """Indentation differences between the recorded text and the source are ignored.

        A nesting level added around otherwise unchanged code therefore counts
        as a move, not as the text being gone.
        """
        src = self._source(tmp_path, ["if (x) {", "    b", "}"])
        line, verdict, _ = relocate(["b"], 1, src)
        assert (line, verdict) == (2, "moved")


class TestRewriteChapter:
    """Coverage for rewrite_chapter() -- rewriting citations in a chapter per a mapping."""

    def _chapter(self, tmp_path, text):
        p = tmp_path / "c.md"
        p.write_text(text)
        return p

    def test_rewrites_a_single_line_citation(self, tmp_path):
        """A single-line citation in the mapping is rewritten; the count reflects one rewrite."""
        p = self._chapter(tmp_path, "see `Pug.Other:100` for this")
        assert rewrite_chapter(p, {"Pug.Other:100": 250}) == 1
        assert p.read_text() == "see `Pug.Other:250` for this"

    def test_a_range_keeps_its_span(self, tmp_path):
        """A range citation keeps its original span width when relocated.

        Only the start line comes from the mapping; the end line shifts by the
        same offset.
        """
        p = self._chapter(tmp_path, "`Pug.Other:100-104`")
        rewrite_chapter(p, {"Pug.Other:100-104": 200})
        assert p.read_text() == "`Pug.Other:200-204`"

    def test_dedicated_server_prefix_survives(self, tmp_path):
        """A citation's DedicatedServer/ assembly prefix survives the rewrite unchanged."""
        p = self._chapter(tmp_path, "`DedicatedServer/Pug.Other:10`")
        rewrite_chapter(p, {"DedicatedServer/Pug.Other:10": 20})
        assert p.read_text() == "`DedicatedServer/Pug.Other:20`"

    def test_citations_absent_from_the_mapping_are_untouched(self, tmp_path):
        """A citation absent from the mapping is left untouched, beside one that is rewritten."""
        p = self._chapter(tmp_path, "`Pug.Other:100` and `Pug.Base:5`")
        assert rewrite_chapter(p, {"Pug.Other:100": 200}) == 1
        assert p.read_text() == "`Pug.Other:200` and `Pug.Base:5`"

    def test_every_occurrence_of_one_key_is_rewritten(self, tmp_path):
        """Every occurrence of one citation is rewritten, not just the first; each is counted."""
        p = self._chapter(tmp_path, "`Pug.Other:7` … later `Pug.Other:7`")
        assert rewrite_chapter(p, {"Pug.Other:7": 9}) == 2
        assert p.read_text() == "`Pug.Other:9` … later `Pug.Other:9`"

    def test_no_mapping_leaves_the_file_alone(self, tmp_path):
        """An empty mapping leaves the file's content and citation completely untouched."""
        p = self._chapter(tmp_path, "`Pug.Other:100`")
        assert rewrite_chapter(p, {}) == 0
        assert p.read_text() == "`Pug.Other:100`"

    def test_a_relocation_does_not_cascade_into_another_citation(self, tmp_path):
        """Rewriting a citation onto a number that is itself a rewrite target does not cascade.

        A citation moved from 10 to 20 is not then swept up again by the rule
        that moves 20 to 30, in the same pass.
        """
        p = self._chapter(tmp_path, "`Pug.Other:10` and `Pug.Other:20`")
        rewrite_chapter(p, {"Pug.Other:10": 20, "Pug.Other:20": 30})
        assert p.read_text() == "`Pug.Other:20` and `Pug.Other:30`"


class Checkout:
    """A repository with one chapter, its snapshot, and the decompile it is moved to."""

    def __init__(self, path, source, chapter, **snapshot):
        """Write `chapter` and the `snapshot` document, and a decompile reading `source`."""
        self.root = path / "repo"
        (self.root / "docs" / "ck").mkdir(parents=True)
        (self.root / "utils").mkdir()
        self.chapter = self.root / "docs" / "ck" / "one.md"
        self.chapter.write_text(chapter)
        self.snapshot = self.root / "utils" / "ck-citation-snapshot.json"
        self.snapshot.write_text(json.dumps({"game_version": "1.3.0.6-6e73", **snapshot}))
        self.decompile = path / "decompile"
        self.decompile.mkdir()
        (self.decompile / "A.decompiled.cs").write_text("\n".join(source) + "\n")

    def run(self, *flags):
        """Run the tool on this checkout the way the command line does."""
        paths = ["--decompile", str(self.decompile), "--snapshot", str(self.snapshot)]
        return mod.main([str(self.root), *paths, *flags])

    @property
    def recorded(self):
        """The snapshot as it is on disk now."""
        return json.loads(self.snapshot.read_text())


SHIFTED = ["p", "q", "x();", "-", "y();"]  # `x();` was line 1, `y();` line 3


class TestApply:
    """`--apply` must not let two citations become one.

    Once two sentences cite the same line the other line is named nowhere, and
    every later check is satisfied with what is left: after the next capture the
    drift check said OK to each of the merges below.
    """

    def test_a_second_apply_changes_nothing(self, tmp_path, capsys):
        """The records move with the citations, so a second run finds them in place.

        Left under the old numbers, the second run looked `A:3` up, found what
        the *other* citation used to say, and moved it onto `A:5` as well.
        """
        repo = Checkout(
            tmp_path, SHIFTED, "`A:1`, `A:3`\n", citations={"A:1": ["x();"], "A:3": ["y();"]}
        )

        for verdict in ("moved", "unchanged"):
            assert repo.run("--apply") == 0
            assert f"{verdict:<13}    2" in capsys.readouterr().out
            assert repo.chapter.read_text() == "`A:3`, `A:5`\n"
            assert repo.recorded["citations"] == {"A:3": ["x();"], "A:5": ["y();"]}
            assert repo.recorded["relocated_from"] == {"A:3": "A:1", "A:5": "A:3"}

    def test_a_half_applied_state_is_not_completed_wrongly(self, tmp_path, capsys):
        """Chapters rewritten, records not: what an older version of the tool left behind."""
        repo = Checkout(
            tmp_path, SHIFTED, "`A:3`, `A:5`\n", citations={"A:1": ["x();"], "A:3": ["y();"]}
        )

        assert repo.run("--apply") == 0
        assert repo.chapter.read_text() == "`A:3`, `A:5`\n"
        out = capsys.readouterr().out
        assert "collides         1" in out
        assert "A:3 -> 5" in out

    def test_the_snapshot_is_written_last(self, tmp_path, monkeypatch):
        """Written first, it would call a number right that the chapter has for another line."""
        repo = Checkout(tmp_path, SHIFTED, "`A:1`\n", citations={"A:1": ["x();"]})
        before = repo.snapshot.read_bytes()

        def interrupted(*_args):
            raise KeyboardInterrupt

        monkeypatch.setattr(mod, "rewrite_chapter", interrupted)
        with pytest.raises(KeyboardInterrupt):
            repo.run("--apply")
        assert repo.snapshot.read_bytes() == before

    def test_text_that_is_left_once_is_not_given_to_two_citations(self, tmp_path, capsys):
        """Each has exactly one match, so each looks settled on its own."""
        repo = Checkout(
            tmp_path,
            ["p", "x();", "-"],
            "`A:1`, `A:3`\n",
            citations={"A:1": ["x();"], "A:3": ["x();"]},
        )

        assert repo.run("--apply") == 0
        assert repo.chapter.read_text() == "`A:1`, `A:3`\n"
        out = capsys.readouterr().out
        assert "collides         2" in out
        assert "A:1 -> 2" in out
        assert "A:3 -> 2" in out

    @pytest.mark.parametrize(
        ("line", "block", "after"),
        [
            ("A:10", "A:50-52", "`A:10`, `A:50-52`\n"),
            ("A:10", "A:3-5", "`A:10`, `A:3-5`\n"),
            ("A:51", "A:10-12", "`A:51`, `A:10-12`\n"),
        ],
        ids=["both-move", "one-is-in-place", "inside-the-range"],
    )
    def test_a_line_is_not_shared_with_a_range_that_was_elsewhere(
        self, tmp_path, line, block, after
    ):
        """The same merge with two different keys, which no comparison of keys can see."""
        texts = ["x();", "y();", "z();"]
        own = texts[1] if line == "A:51" else texts[0]
        repo = Checkout(
            tmp_path,
            ["p", "q", *texts],
            f"`{line}`, `{block}`\n",
            citations={line: [own], block: texts},
        )

        assert repo.run("--apply") == 0
        assert repo.chapter.read_text() == after

    def test_a_line_inside_its_range_moves_with_it(self, tmp_path):
        """These two always shared a line, at the same distance, so nothing is merged."""
        repo = Checkout(
            tmp_path,
            ["p", "q", "x();", "y();", "z();"],
            "`A:1-3`, `A:2`\n",
            citations={"A:1-3": ["x();", "y();", "z();"], "A:2": ["y();"]},
        )

        assert repo.run("--apply") == 0
        assert repo.chapter.read_text() == "`A:3-5`, `A:4`\n"

    def test_a_stale_range_blocks_nothing(self, tmp_path):
        """The text of `A:1-90` is gone, so its lines are only numbers of an older build."""
        repo = Checkout(
            tmp_path,
            SHIFTED,
            "`A:1-90`, `A:95`\n",
            citations={"A:1-90": ["gone"] * 90, "A:95": ["y();"]},
        )

        assert repo.run("--apply") == 0
        assert repo.chapter.read_text() == "`A:1-90`, `A:5`\n"

    def test_two_claims_on_one_line_do_not_place_a_third(self, tmp_path):
        """At least one of them is wrong, and a wrong neighbour pulls others along.

        Everything moved down by 5 and the `dup();` of line 3000 is gone. Counted
        from there, the `{` of line 3001 looked as if it had moved to 106.
        """
        source = [f"line {n}" for n in range(1, 3101)]
        source[104] = "dup();"
        for n in (106, 3006):
            source[n - 1] = "{"
        repo = Checkout(
            tmp_path,
            source,
            "`A:100`, `A:3000`, `A:3001`, `A:2900`\n",
            citations={
                "A:100": ["dup();"],
                "A:3000": ["dup();"],
                "A:3001": ["{"],
                "A:2900": ["line 2905"],
            },
        )

        assert repo.run("--apply") == 0
        assert repo.chapter.read_text() == "`A:100`, `A:3000`, `A:3006`, `A:2905`\n"

    def test_a_line_a_gone_citation_still_names_is_not_taken(self, tmp_path):
        """Taking it would overwrite the record that says the other one needs a human.

        `A:5` is gone, which holds `A:3` in place, which holds `A:1` in place: a
        refused move puts its own line back in the way of the next one.
        """
        records = {"A:1": ["x();"], "A:3": ["y();"], "A:5": ["z();"]}
        repo = Checkout(tmp_path, SHIFTED, "`A:1`, `A:3`, `A:5`\n", citations=records)

        assert repo.run("--apply") == 0
        assert repo.chapter.read_text() == "`A:1`, `A:3`, `A:5`\n"
        assert repo.recorded["citations"] == records

    def test_a_collision_does_not_hold_back_the_rest(self, tmp_path):
        """Only the moves that would merge are refused."""
        repo = Checkout(
            tmp_path,
            [*SHIFTED, "w();"],
            "`A:3`, `A:4`, `A:5`\n",
            citations={"A:3": ["y();"], "A:4": ["w();"], "A:5": ["z();"]},
        )

        assert repo.run("--apply") == 0
        assert repo.chapter.read_text() == "`A:3`, `A:6`, `A:5`\n"

    def test_a_record_moves_with_its_build_and_leaves_the_others_alone(self, tmp_path):
        """Everything a record carries goes along, and nothing lands on it from a stale one.

        `A:5-6` is a kept record: past the end in some build, found again here.
        `A:3` is cited nowhere, so its record gives way -- and its build with it,
        or the text arriving there would be given a build it was not read from.
        """
        repo = Checkout(
            tmp_path,
            SHIFTED,
            "`A:1`, `A:5-6`, `A:Foo:Bar:1`, `A:9`\n",
            citations={
                "A:1": ["x();"],
                "A:3": ["stale"],
                "A:5-6": ["-", "y();"],
                "A:9": ["gone"],
                "A:Foo:Bar:1": ["anchored"],
            },
            carried_over={"A:3": "1.0.0.0-dead", "A:5-6": "1.2.1.5-8be0"},
        )

        assert repo.run("--apply") == 0
        assert repo.chapter.read_text() == "`A:3`, `A:4-5`, `A:Foo:Bar:1`, `A:9`\n"
        assert repo.recorded == {
            "citations": {
                "A:3": ["x();"],
                "A:4-5": ["-", "y();"],
                "A:9": ["gone"],
                "A:Foo:Bar:1": ["anchored"],
            },
            "carried_over": {"A:4-5": "1.2.1.5-8be0"},
            "game_version": "1.3.0.6-6e73",
            "relocated_from": {"A:3": "A:1", "A:4-5": "A:5-6"},
        }

    def test_a_second_run_places_what_the_first_left_by_the_same_numbering(self, tmp_path, capsys):
        """A citation that moved has a new number, one that was left has an old one.

        `{` was on line 10 and everything moved down by 50, so it is on 58 or on
        62 and the first run cannot say which. Read beside the new numbers, line
        10 looks like one that never moved, and the `{` on line 11 was accepted
        as decisively nearest. Without `relocated_from`, a second run over the
        last handbook of 1.2.1.5 placed eight citations, on 1.3.1.3, that the
        first had rightly left open.
        """
        source = [f"line {n}" for n in range(1, 101)]
        source[60] = "x();"
        for n in (11, 58, 62):
            source[n - 1] = "{"
        repo = Checkout(
            tmp_path, source, "`A:10`, `A:11`\n", citations={"A:10": ["{"], "A:11": ["x();"]}
        )

        for _ in range(2):
            assert repo.run("--apply") == 0
            assert repo.chapter.read_text() == "`A:10`, `A:61`\n"
            assert "ambiguous        1" in capsys.readouterr().out

    def test_the_next_update_still_counts_from_the_first_number(self, tmp_path):
        """Two updates with no capture between them: the origin is the recorded number."""
        repo = Checkout(
            tmp_path,
            SHIFTED,
            "`A:2`\n",
            citations={"A:2": ["x();"]},
            relocated_from={"A:2": "A:1"},
        )

        assert repo.run("--apply") == 0
        assert repo.recorded["relocated_from"] == {"A:3": "A:1"}

    @pytest.mark.parametrize(
        ("recorded", "kept"),
        [({"A:10": ["{"], "A:61": ["x();"]}, "A:10"), ({"A:40": ["{"], "A:90": ["x();"]}, "A:90")],
        ids=["kept-is-not-placed", "kept-places-nothing"],
    )
    def test_a_kept_record_is_not_measured_against_the_others(self, tmp_path, recorded, kept):
        """A record a capture kept is numbered by an older build than the rest.

        It can be found by its text alone, but its distance to the others says
        nothing, in either direction.
        """
        source = [f"line {n}" for n in range(1, 101)]
        source[60] = "x();"
        for n in (11, 99):
            source[n - 1] = "{"
        chapter = ", ".join(f"`{key}`" for key in recorded) + "\n"
        repo = Checkout(
            tmp_path, source, chapter, citations=recorded, carried_over={kept: "1.2.1.5-8be0"}
        )

        assert repo.run("--apply") == 0
        left = next(key for key, lines in recorded.items() if lines == ["{"])
        assert f"`{left}`" in repo.chapter.read_text()

    @pytest.mark.parametrize(
        ("flags", "source"), [((), SHIFTED), (("--apply",), ["x();", "-", "y();"])]
    )
    def test_nothing_is_written_without_apply_or_without_a_move(self, tmp_path, flags, source):
        """A report writes nothing, and neither does an apply with nothing to do."""
        repo = Checkout(
            tmp_path, source, "`A:1`, `A:3`\n", citations={"A:1": ["x();"], "A:3": ["y();"]}
        )
        before = repo.chapter.read_bytes(), repo.snapshot.read_bytes()

        assert repo.run(*flags) == 0
        assert (repo.chapter.read_bytes(), repo.snapshot.read_bytes()) == before


class TestRefusals:
    """Exit 0 is for a run that looked."""

    def test_a_root_without_citations_is_refused(self, tmp_path, capsys):
        """Run from `utils/`, this printed "0 citations examined" and exited 0."""
        repo = Checkout(tmp_path, SHIFTED, "prose\n", citations={"A:1": ["x();"]})

        assert repo.run("--apply") == 1
        assert str(repo.root.resolve() / "docs" / "ck") in capsys.readouterr().out

    @pytest.mark.parametrize("flags", [(), ("--only", "A")])
    def test_a_fully_anchored_handbook_is_not_an_empty_one(self, tmp_path, flags):
        """Nothing to relocate, but looked at."""
        repo = Checkout(tmp_path, SHIFTED, "`A:Foo:Bar:1`\n", citations={"A:Foo:Bar:1": ["x"]})

        assert repo.run(*flags) == 0

    @pytest.mark.parametrize("flags", [("--only", "Typo"), ("--decompile", "/nonexistent")])
    def test_a_name_that_matches_nothing_is_refused(self, tmp_path, capsys, flags):
        """Either one examined nothing, or found nothing, and exited 0."""
        repo = Checkout(tmp_path, SHIFTED, "`A:1`\n", citations={"A:1": ["x();"]})

        assert repo.run("--apply", *flags) == 1
        assert flags[1] in capsys.readouterr().out

    @pytest.mark.parametrize("content", [None, "<<<<<<< HEAD\n", "[]"])
    def test_a_snapshot_it_cannot_read_is_refused(self, tmp_path, capsys, content):
        """Missing, conflicted or of another shape: without records there is nothing to find."""
        repo = Checkout(tmp_path, SHIFTED, "`A:1`\n", citations={"A:1": ["x();"]})
        snapshot = tmp_path / "other.json"
        if content is not None:
            snapshot.write_text(content)

        assert repo.run("--apply", "--snapshot", str(snapshot)) == 1
        assert str(snapshot) in capsys.readouterr().out
        assert repo.chapter.read_text() == "`A:1`\n"

    def test_the_default_root_is_the_scripts_own_repository(self, tmp_path, monkeypatch):
        """Not the working directory, and the snapshot follows the root."""
        repo = Checkout(tmp_path, SHIFTED, "`A:1`\n", citations={"A:1": ["x();"]})
        monkeypatch.setattr(mod, "DEFAULT_ROOT", repo.root, raising=False)
        monkeypatch.chdir(tmp_path)

        assert mod.main(["--apply", "--decompile", str(repo.decompile)]) == 0
        assert repo.chapter.read_text() == "`A:3`\n"
        assert repo.recorded["citations"] == {"A:3": ["x();"]}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
