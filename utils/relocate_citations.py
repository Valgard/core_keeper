#!/usr/bin/env python3
"""Find where a drifted decompile citation's line moved to, after a game update.

`check_citation_drift.py` answers "which citations no longer point at what they
used to". After a major update that is most of them -- 160 of 173 for
1.2.1.5 -> 1.3.0.2 -- and re-reading all of them by hand is the cost that makes
line citations look like a bad idea in the first place.

Most of that work is mechanical, because the snapshot recorded the *text* of
every cited line. If that exact text still exists somewhere in the same
assembly, the statement is undisturbed and only the number moved: a search
finds it. What is left over is the interesting part -- citations whose text is
genuinely gone, meaning the code changed and the sentence built on it needs a
human.

So this splits the 160 into "renumber these" and "read these", and only the
second is real work.

**A relocated citation is not thereby correct.** It points at the same text it
pointed at before, which restores the ground under the sentence; it does not
establish that the sentence was right. That is what the chapter verification
programme is for. What this rules out is the other failure: a citation that
silently points at unrelated code because everything below an edit shifted.

**Two absolute citations are not merged.** The line one of them used to name
would then be cited nowhere, and no later check misses it. So `--apply` moves
each record to its new number along with the citation, which is what lets it be
run again, and leaves a move that would merge two of them to a human. Anchored
citations are not looked at, here or anywhere else in this tool.

Usage:
    uv run utils/relocate_citations.py                  # report only
    uv run utils/relocate_citations.py --apply          # rewrite docs/ck/ and the snapshot
    uv run utils/relocate_citations.py --only Pug.Base  # one assembly at a time

The repository is the one this script is in unless another is named, and the
snapshot is that repository's.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_citation_drift import CITATION
from check_citation_drift import DEFAULT_DECOMPILE
from check_citation_drift import DEFAULT_ROOT
from check_citation_drift import DEFAULT_SNAPSHOT
from check_citation_drift import key_of
from check_citation_drift import read_snapshot
from check_citation_drift import source_for
from citation_notation import find
from citation_notation import tier


def find_sequence(haystack, needle):
    """Every 1-based start line where `needle` appears as consecutive lines.

    Both sides are already stripped, for the same reason resolve() strips:
    indentation moves when a nesting level is added around code that did not
    otherwise change, and that is not the kind of drift worth reporting.
    """
    if not needle:
        return []
    first = needle[0]
    n = len(needle)
    return [
        i + 1 for i, line in enumerate(haystack) if line == first and haystack[i : i + n] == needle
    ]


def relocate(old_lines, old_first, source, anchors=None):
    """Where the recorded text now lives: (new_first, verdict, detail).

    `anchors` is a sorted list of (old_line, new_line) pairs from citations in
    the same assembly that relocated unambiguously. They turn the weakest case
    into the strongest one: text like `{` or `return true;` occurs thousands of
    times, so matching on it alone settles nothing, but insertions and deletions
    are local, and between two neighbouring anchors the offset barely moves.
    A candidate sitting where the surrounding code went is the right one; the
    rest are elsewhere in the file entirely.
    """
    lines = [line.strip() for line in source.read_text(errors="replace").splitlines()]
    hits = find_sequence(lines, old_lines)

    if not hits:
        return None, "gone", "recorded text no longer present"
    if len(hits) == 1:
        return hits[0], "moved" if hits[0] != old_first else "unchanged", ""

    if anchors:
        expected = expected_position(old_first, anchors)
        if expected is not None:
            near = sorted(hits, key=lambda h: abs(h - expected))
            # Accept only when the best candidate is unambiguously nearer than
            # the next one AND lands where the anchors say -- otherwise the
            # anchors did not actually decide it, and a guess wearing a
            # confident verdict is worse than an honest "ambiguous".
            decisive = len(near) == 1 or abs(near[0] - expected) * 4 <= abs(near[1] - expected)
            if decisive and abs(near[0] - expected) <= ANCHOR_TOLERANCE:
                verdict = "moved" if near[0] != old_first else "unchanged"
                return (
                    near[0],
                    verdict,
                    f"{len(hits)} matches, placed by neighbouring anchors",
                )

    # Several matches: prefer the one nearest where the citation used to sit.
    # A file grows and shrinks around a statement, so the old line number is a
    # weak signal -- good enough to pick between candidates, never good enough
    # to accept one on its own, which is why the count travels with it.
    best = min(hits, key=lambda h: abs(h - old_first))
    return best, "ambiguous", f"{len(hits)} matches, nearest to the old position"


# How far a candidate may sit from where the anchors say the code went. Wide
# enough to absorb a few lines added inside the enclosing method, narrow enough
# that a match elsewhere in a 460,000-line file never qualifies.
ANCHOR_TOLERANCE = 400


def expected_position(old_line, anchors):
    """Interpolate where `old_line` should have landed, from surrounding anchors."""
    below = [a for a in anchors if a[0] <= old_line]
    above = [a for a in anchors if a[0] > old_line]
    if below and above:
        lo, hi = below[-1], above[0]
        span = hi[0] - lo[0]
        if span == 0:
            return lo[1]
        frac = (old_line - lo[0]) / span
        return round(lo[1] + frac * (hi[1] - lo[1]))
    if below:
        lo = below[-1]
        return lo[1] + (old_line - lo[0])
    if above:
        hi = above[0]
        return hi[1] - (hi[0] - old_line)
    return None


def span_of(key):
    """The absolute citation `key` as (assembly, first line, last line)."""
    assembly, _, span = key.partition(":")
    first, _, last = span.partition("-")
    return assembly, int(first), int(last or first)


def shifted(key, new_first):
    """The citation `key` with its first line at `new_first` and its span kept."""
    assembly, first, last = span_of(key)
    return key_of(assembly, new_first, new_first + last - first)


def collisions(moves, cited, captured_on):
    """The keys in `moves` (old key to new key) whose move would merge two citations.

    Each move looks settled by itself, so this only shows in all of them
    together. One way is to take the very key another citation still has,
    whatever keeps that one in place. The other is that two whose text was found
    share a line now and were not that far apart before: a text that stood twice
    is left once, and at most one of them is about the one that is left.

    `captured_on` has the line each citation with found text was recorded on, all
    in one build's numbering. Two that always shared a line, like `A:10-12` and
    `A:11`, are still as far apart and pass. A citation whose text was not found
    is compared by its key alone, since its lines are only stale numbers and
    whatever moved there did so by accident.

    A refused move leaves its citation where it was, which can block the next one
    in turn, so this repeats until a pass refuses nothing. Of two moves onto one
    line both are refused, although either would fit alone: nothing here says
    which of them is right.
    """
    refused = set()
    while True:
        now = {key: span_of(key if key in refused else moves.get(key, key)) for key in cited}
        placed = {key: line for key, line in captured_on.items() if key not in refused}
        found = {
            key
            for key in moves.keys() - refused
            if any(_merge(key, other, now, placed) for other in cited if other != key)
        }
        if not found:
            return refused
        refused |= found


def _merge(key, other, now, placed):
    """Whether two citations would be one line's, for `collisions`."""
    assembly, first, last = now[key]
    other_assembly, other_first, other_last = now[other]
    if assembly != other_assembly or first > other_last or other_first > last:
        return False
    if now[key] == now[other]:
        return True
    if key not in placed or other not in placed:
        return False
    return first - other_first != placed[key] - placed[other]


def rekey(document, moves):
    """The snapshot with each moved citation's record, and its marks, under the new key.

    `relocated_from` is the key each was captured under. Positions are compared
    by that number: a citation left for a human still has it, and beside numbers
    that have moved on it would look like one that never moved. A capture drops
    the mark: it records what resolves anew, and keeps what does not under
    `carried_over`.

    All at once rather than one after the other: after an insertion the new key
    of one citation is routinely the old key of the next. What already sits under
    a new key is the record of a citation nobody writes any more, or `collisions`
    would have refused the move, so it gives way entirely.
    """

    def moved(table):
        stay = {k: v for k, v in table.items() if k not in moves and k not in moves.values()}
        return stay | {new: table[old] for old, new in moves.items() if old in table}

    rekeyed = {**document, "citations": moved(document["citations"])}
    rekeyed["relocated_from"] = {new: old for old, new in moves.items()} | moved(
        document.get("relocated_from", {})
    )
    builds = moved(rekeyed.pop("carried_over", {}))
    return {**rekeyed, "carried_over": builds} if builds else rekeyed


def rewrite_chapter(path, mapping):
    """Replace every citation in one chapter per `mapping`; return the count."""
    text = path.read_text()
    changed = 0

    def repl(m):
        nonlocal changed
        assembly, first = m.group(1), int(m.group(2))
        last = int(m.group(3) or m.group(2))
        new_first = mapping.get(key_of(assembly, first, last))
        if new_first is None:
            return m.group(0)
        changed += 1
        span = last - first
        new_last = new_first + span
        body = f"{assembly}:{new_first}" if span == 0 else f"{assembly}:{new_first}-{new_last}"
        return f"`{body}`"

    new_text = CITATION.sub(repl, text)
    if changed:
        path.write_text(new_text)
    return changed


def main(argv=None):
    """Classify every citation, and with `--apply` renumber those that moved.

    The verdicts are unchanged, moved, collides, ambiguous, gone, unresolvable
    and unrecorded.

    Two passes over the citations, matching the comment above `first_pass`
    below: the first settles every citation whose recorded text occurs
    exactly once in its assembly, then the second reuses those as anchors to
    place a citation whose text recurs (a bare `{`, say) by nearest distance.
    Exits 0 whatever it finds — this is a report; --apply is what turns "moved"
    findings into a rewrite, and even then it touches nothing else: "unchanged"
    needs nothing and the rest stays for a human. It exits 1 when there was
    nothing to look at: no citation, none of the assembly named by --only, no
    readable snapshot, or no decompile.
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default=str(DEFAULT_ROOT))
    ap.add_argument("--decompile", default=str(DEFAULT_DECOMPILE))
    ap.add_argument("--snapshot", help="default: the one in the repository's utils/")
    ap.add_argument("--only", help="restrict to citations of this assembly")
    ap.add_argument("--apply", action="store_true", help="rewrite the chapters and the snapshot")
    args = ap.parse_args(argv)

    # The snapshot follows the root, unlike in `check_citation_drift`: this tool
    # writes both, and they have to be one checkout's.
    root = Path(args.root).resolve()
    handbook = root / "docs" / "ck"
    snapshot_file = Path(args.snapshot or root / "utils" / DEFAULT_SNAPSHOT.name)
    try:
        document = read_snapshot(snapshot_file)
    except (OSError, ValueError) as problem:
        print(f"{snapshot_file} cannot be read ({problem}) — nothing to search for")
        return 1
    decompile = Path(args.decompile).expanduser()
    if not decompile.is_dir():
        print(f"decompile tree not found: {decompile}")
        return 1
    recorded = document["citations"]
    origins = document.get("relocated_from", {})
    # Numbered by an older build than the rest, so neither placed by the others
    # nor a help in placing them: found by their text alone, or not at all.
    kept = document.get("carried_over", {})

    # Which citations are actually in the handbook, and where.
    cited = {}
    anchored = set()
    for chapter in sorted(handbook.glob("*.md")):
        text = chapter.read_text()
        for m in CITATION.finditer(text):
            assembly, first = m.group(1), int(m.group(2))
            last = int(m.group(3) or m.group(2))
            cited.setdefault(key_of(assembly, first, last), []).append(chapter.name)
        # Counted so the report can say what it did not look at. `CITATION`
        # matches an absolute line and nothing else, so an anchored citation is
        # invisible here -- which is correct, nothing stored carries its line
        # any more -- but a bare "N citations examined" would then read as the
        # handbook, and the spec warns that this tool's workload must not be
        # mistaken for a migration-progress counter.
        #
        # Distinct tokens, the same basis `cited` uses, so the two halves of
        # that sentence add up to the handbook. Counting occurrences here
        # instead gave 566 + 263 against a corpus of 809 -- the unique/
        # occurrence conflation the spec names in its own voice.
        anchored |= {token for token, citation in find(text) if tier(citation) != "absolute"}
    if not cited and not anchored:
        print(f"no citation found in {handbook} — is this the repository root?")
        return 1
    if args.only and all(key.partition(":")[0] != args.only for key in [*cited, *anchored]):
        print(f"nothing in {handbook} cites {args.only}")
        return 1

    # Two passes. The first settles every citation whose recorded text occurs
    # exactly once; the second reuses those as anchors, which is what makes a
    # citation on `{` placeable at all. Two that claim one line are no anchors:
    # at least one of them is wrong, and it would pull others along.
    sources = {}
    work = []
    for key, chapters in sorted(cited.items()):
        assembly = key.partition(":")[0]
        old_first = span_of(origins.get(key, key))[1]
        if args.only and assembly != args.only:
            continue
        if key not in recorded:
            work.append((key, chapters, assembly, old_first, "unrecorded"))
            continue
        if assembly not in sources:
            sources[assembly] = source_for(assembly, decompile)
        if sources[assembly] is None:
            work.append((key, chapters, assembly, old_first, "unresolvable"))
            continue
        work.append((key, chapters, assembly, old_first, None))

    unique = {}
    for key, _chapters, assembly, old_first, problem in work:
        if problem or key in kept:
            continue
        new_first, verdict, _d = relocate(recorded[key], old_first, sources[assembly])
        if verdict in ("moved", "unchanged"):
            unique[key] = (old_first, new_first)
    claims = {key: shifted(key, new) for key, (_old, new) in unique.items()}
    doubtful = collisions(claims, claims, {key: old for key, (old, _new) in unique.items()})
    first_pass = {}
    for key, pair in unique.items():
        if key not in doubtful:
            first_pass.setdefault(span_of(key)[0], []).append(pair)
    for pairs in first_pass.values():
        pairs.sort()

    results = []
    captured_on = {}
    for key, chapters, assembly, old_first, problem in work:
        if problem == "unrecorded":
            results.append((key, chapters, None, "unrecorded", "not in the snapshot"))
            continue
        if problem == "unresolvable":
            results.append((key, chapters, None, "unresolvable", "no such assembly"))
            continue
        new_first, verdict, detail = relocate(
            recorded[key],
            old_first,
            sources[assembly],
            None if key in kept else first_pass.get(assembly),
        )
        if verdict in ("moved", "unchanged"):
            # Against the number written now, which is not `old_first` any more
            # for one that an earlier run moved.
            verdict = "unchanged" if new_first == span_of(key)[1] else "moved"
            if key not in kept:
                captured_on[key] = old_first
        results.append((key, chapters, new_first, verdict, detail))

    moves = {key: shifted(key, new) for key, _c, new, verdict, _d in results if verdict == "moved"}
    refused = collisions(moves, cited, captured_on)
    results = [
        (key, chapters, new, "collides", "would share a line with another citation")
        if key in refused
        else (key, chapters, new, verdict, detail)
        for key, chapters, new, verdict, detail in results
    ]

    by_verdict = {}
    for r in results:
        by_verdict.setdefault(r[3], []).append(r)

    needs_a_human = ["collides", "gone", "ambiguous", "unresolvable", "unrecorded"]
    order = ["unchanged", "moved", *needs_a_human]
    print(f"reading {handbook} against {decompile}")
    print(f"{len(results)} citations examined, {len(anchored)} anchored on a symbol and skipped\n")
    for verdict in order:
        rows = by_verdict.get(verdict, [])
        if rows:
            print(f"  {verdict:<13} {len(rows):>4}")
    print()

    for verdict in needs_a_human:
        rows = by_verdict.get(verdict, [])
        if not rows:
            continue
        print(f"=== {verdict} — needs a human ===")
        for key, chapters, new_first, _v, detail in rows:
            where = ", ".join(sorted(set(chapters)))
            moved = f" -> {new_first}" if new_first else ""
            print(f"  {key}{moved}  [{where}]  {detail}")
        print()

    moved = by_verdict.get("moved", [])
    if args.apply and moved:
        mapping = {key: new for key, _c, new, _v, _d in moved}
        total = 0
        for chapter in sorted(handbook.glob("*.md")):
            total += rewrite_chapter(chapter, mapping)
        # After the chapters, not before. Cut off in between, a chapter can have
        # a number that the snapshot records for another citation. This way round
        # that text is found elsewhere, and the move is normally refused; the
        # other way round it reads as unchanged. Normally, not always: cut off
        # between two chapters, or with two lines that swapped places, the next
        # run can renumber wrongly. Restore both from git rather than run again.
        rekeyed = rekey(document, {key: moves[key] for key in mapping})
        snapshot_file.write_text(json.dumps(rekeyed, indent=2, sort_keys=True) + "\n")
        print(f"rewrote {total} citation(s) across docs/ck/, {len(mapping)} record(s) with them")
        print(
            "Re-run check_citation_drift.py --capture --game-version <build> "
            "once the rest is settled."
        )
    elif moved:
        print(f"{len(moved)} citation(s) can be renumbered mechanically — pass --apply.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
