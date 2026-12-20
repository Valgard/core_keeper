#!/usr/bin/env python3
"""Record what every decompile citation in docs/ck/ points at, and notice when it moves.

A citation like `Pug.Other:441234` is a claim in its own right, and it is wrong
unless that exact line carries what the sentence says it shows. Line numbers
move with every Core Keeper update, so after one, every citation in the
handbook is suspect and nothing says which. Answering that by hand cost four
parallel verifiers across 175 references on 2026-08-22, to find six errors.

This script answers it in seconds, by storing the *text* of each cited line
rather than trusting the number. It does not check whether a statement is true
— no script can — it checks whether the ground under it moved. A citation
whose line still reads the same is not thereby correct; it is merely unchanged.

Two modes: --capture writes the snapshot, the default compares against it.
Capture deliberately requires a flag, so a drift run can never silently record
the drift as the new truth, and it lists the records it overwrites, drops or
adds -- or says that it had no readable snapshot to compare with. A citation
that does not resolve at the moment keeps the record it had.

What it resolves a citation against, in order of attempt: a plain assembly
name in the client decompile (`Pug.Other:441234`); the same shape prefixed
`DedicatedServer/` against that tree's own copy of the assembly — a distinct
build kept separately, not a duplicate of the client's
(`DedicatedServer/Pug.Other:430189`); and a name ending in a recognised Unity
asset extension against `Resources/Assets/`, searched recursively
(`ControlMappingMenu.prefab:2459-2460`). A citation naming anything else is
reported rather than guessed at — and so is an asset name that matches more
than one file, rather than picking between them.

Usage:
    uv run utils/check_citation_drift.py --capture --game-version VERSION \
        [--decompile PATH] [repo-root]
    uv run utils/check_citation_drift.py [--decompile PATH] [repo-root]

`repo-root` defaults to the repository this script and its snapshot are in, not
to the working directory.
"""

import argparse
import functools
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from citation_notation import ASSEMBLY
from citation_notation import find
from citation_notation import parse
from citation_notation import tier
from decompile_readme import build_of

# An absolute-tier citation, `Assembly:N` or `Assembly:N-M`, and nothing else:
# an anchored citation has a name field between the assembly and the line, so
# it never matches. The drift check itself finds citations through
# `citation_notation.find`; this pattern is kept for `relocate_citations`,
# which renumbers exactly these after a game update. Backtick-delimited, which
# is what separates `Pug.Other:441234` from prose like "roughly 124940"; what an
# assembly name may look like is `citation_notation.ASSEMBLY`'s comment.
CITATION = re.compile(r"`(" + ASSEMBLY + r"):(\d+)(?:-(\d+))?`")


def extract(text):
    """Return (assembly, first_line, last_line) per citation, in document order."""
    return [
        (m.group(1), int(m.group(2)), int(m.group(3) or m.group(2)))
        for m in CITATION.finditer(text)
    ]


# Unity asset extensions the handbook has actually cited by name-and-line so
# far. `.prefab` is the only one in use today
# (`ControlMappingMenu.prefab:2459-2460` in ui-framework.md) — extend this set
# the day a citation needs a second one, rather than pre-guessing which.
ASSET_EXTENSIONS = {".prefab"}

# A citation can also name a file in an open-source dependency's own sources,
# which are checked out beside the decompile rather than inside it —
# `LocalizationModule.cs:132` is CoreLib's, not a decompiled assembly. Those
# resolve by searching the dependency clones, same as an asset name: the
# handbook states a filename, not a path.
SOURCE_EXTENSIONS = {".cs"}
SOURCE_CLONES = ("CoreLib-source-*",)


@functools.lru_cache(maxsize=8)
def _read_lines(path, size, mtime_ns):
    """Split one file, memoised on its identity. Call through `_lines_of`."""
    return Path(path).read_text(errors="replace").splitlines()


def _lines_of(path):
    """Every line of `path`, split once per file state rather than per citation.

    Measured with `cProfile`, not guessed: without this, resolving the corpus
    read and split a 16 MB file 914 times -- once per citation, at the corpus
    size of that day -- and spent 25 of that run's 29 seconds doing it, 11 s in
    `read_text` and 14 s in `splitlines`. Two guesses at the cause came first
    and were both wrong, which is why the figures are a profile rather than a
    reading of the code. That cost predates symbol anchoring; the old resolver
    read the file per citation too, and nobody had profiled it.

    Keyed on size and mtime so a rewritten file is re-read, which is the same
    key `decompile_structure`'s disk cache uses and for the same reason: a
    stale answer about a file that moved is the one failure a cache here must
    not have.

    Bounded at eight files, measured rather than reasoned about. Holding all 30
    cited sources at once costs 97 MB (peak 131 MB), so an unbounded store is
    not the hazard an earlier version of this comment claimed -- it said
    "hundreds of megabytes", which overstates it threefold, and then justified a
    bound of four on the strength of it. Four also did not do what it was
    claimed to: the corpus reads `Pug.Other` seven separate times at that size,
    because chapters interleave the other assemblies and evict it. Eight keeps
    it resident and costs 0.66 s against 1.11 s; 32 gets to 0.54 s for a bound
    that no longer bounds anything.
    """
    stat = path.stat()
    return _read_lines(str(path), stat.st_size, stat.st_mtime_ns)


def _stripped_lines(path, first, last):
    """Read lines first..last from path, stripped, or None if the file ends before `last`.

    The shared tail of every resolution path below, once each has found which
    file to read.

    None rather than the slice, which is `[]` past the end and a shortened list
    for a range running over it. Either one is a value a capture can record, and
    a recorded value compares equal to itself on every later run -- so a
    mistyped line number would be confirmed forever. Only an absolute citation
    gets here with such a span: `locate` refuses an offset that leaves its
    element.
    """
    lines = _lines_of(path)
    return [line.strip() for line in lines[first - 1 : last]] if last <= len(lines) else None


def source_for(assembly, decompile):
    """The file a citation's first field names, or None if it resolves to no file.

    `assembly` carries the whole name as the citation wrote it, so a
    `DedicatedServer/Pug.Other` citation needs no separate branch here — the
    embedded "/" makes the join below land in that tree's own subdirectory
    without anything having to notice. What does need its own branch is a
    name the decompile has nothing by: a recognised Unity asset extension
    sends the search into `Resources/Assets/` instead, by filename rather
    than by path, because a citation states the file's name, not which of the
    hundred type-named subdirectories under it holds that file. A `.cs` name
    is searched for the same way, one level further out, in the dependency
    clones that sit beside the decompiled assemblies. In both of those cases a
    name matching more than one file resolves to nothing rather than guessing
    which one the sentence means.

    This is the only path resolver. It used to be two: `resolve` below had all
    three branches while `relocate_citations` carried a copy with two, and a
    measurement taken through the short one put `LocalizationModule.cs` in the
    wrong anchor tier. One function, so there is nothing to keep in step.
    """
    source = Path(decompile) / f"{assembly}.decompiled.cs"
    if source.is_file():
        return source

    if Path(assembly).suffix in ASSET_EXTENSIONS:
        matches = sorted(Path(decompile, "Resources", "Assets").rglob(assembly))
        if len(matches) == 1:
            return matches[0]

    if Path(assembly).suffix in SOURCE_EXTENSIONS:
        matches = sorted(
            match
            for pattern in SOURCE_CLONES
            for clone in Path(decompile).glob(pattern)
            for match in clone.rglob(assembly)
        )
        if len(matches) == 1:
            return matches[0]

    return None


def resolve(assembly, first, last, decompile):
    """Return the stripped text of lines first..last, or None if unresolvable.

    Stripped, because leading whitespace is the one part of a decompiled line
    that changes for reasons having nothing to do with the code — a nesting
    level added around it moves every line inside without altering what any of
    them says. Comparing stripped text keeps the report about the statement.

    Which file those lines come from is `source_for`'s question, not this one's.
    """
    source = source_for(assembly, decompile)
    return _stripped_lines(source, first, last) if source is not None else None


def key_of(assembly, first, last):
    """Render a citation the way the prose writes it, so a report is greppable."""
    return f"{assembly}:{first}" if first == last else f"{assembly}:{first}-{last}"


def structure_for(source, structures):
    """The Structure of `source`, through the caller's cache when it gave one.

    Keyed on the **resolved path**, not on the assembly name. The validity of a
    parsed structure depends on which file it came from, and a cache keyed on
    the name alone would hand a caller holding one dict across two decompile
    trees the text of the wrong tree, silently. The name is what the citation
    says; the path is what was read.
    """
    from decompile_structure import structure_of

    if structures is None:
        return structure_of(source)
    key = str(source)
    if key not in structures:
        structures[key] = structure_of(source)
    return structures[key]


def resolve_citation(citation, decompile, structures=None):
    """The stripped text a Citation points at, or None when it no longer resolves.

    `structures` is a caller-owned `{assembly: Structure | None}` cache. Pass
    one when resolving many citations: `structure_of` keeps a cache on disk, but
    it still decodes a 62,000-element entry on every call. Measured against a
    fully anchored corpus -- the state the chapter migration leaves behind, not
    today's mostly-absolute one, which barely touches this layer at all --
    decoding once per citation costs 149 s against 1.3 s with the cache.

    The cache belongs to the caller rather than to `structure_of` on purpose:
    memoising inside it leaves four of that module's cache tests unable to fail,
    because they corrupt the entry on disk and call again to prove it re-parses,
    and a memo answers before the corruption is ever read. Measured by adding
    one: the two tests that assert `_parse` actually ran go red, and the four
    that check only the returned Structure stay green.

    None is the reason for the whole change: a renamed or removed member stops
    resolving and says so, where a line number goes on pointing at whatever
    moved into its place. A bare line number yields it only where there is no
    such line: past the end of the file, or in an assembly that has no file.

    An absolute-tier citation reads its lines directly and needs no structure at
    all, which is what keeps the escape hatch and every unmigrated chapter
    working -- and what makes a `.prefab` citation resolvable, since it has no
    elements to name.

    `decompile_structure` is imported here rather than at module level on
    purpose: `check_citation_style` imports `DEFAULT_DECOMPILE` from this
    module, and its syntactic half has to run in a mod repository where neither
    `tree-sitter` nor a decompile exists. A module-level import would drag the
    parser into every one of those checkouts.
    """
    from decompile_structure import locate

    source = source_for(citation.assembly, decompile)
    if source is None:
        return None
    if citation.first is None:
        # Grammar forms 3 and 4 name an element without a line. `locate`
        # supports them; these call sites used to assume a location and raised
        # TypeError on the arithmetic below -- which in the style checker is
        # the blocking traceback `structural_available` exists to prevent, and
        # `Citation`'s own docstring says the next plan builds citations by
        # hand. The element's first line is what such a citation points at.
        structure = structure_for(source, structures)
        if structure is None:
            return None
        line = locate(structure, citation)
        return None if line is None else _stripped_lines(source, line, line)

    if tier(citation) == "absolute":
        return _stripped_lines(source, citation.first, citation.last)

    structure = structure_for(source, structures)
    if structure is None:
        return None
    line = locate(structure, citation)
    if line is None:
        return None
    return _stripped_lines(source, line, line + citation.last - citation.first)


def collect(root, decompile):
    """Resolve every citation in docs/ck/: the corpus, the failures, and every key seen.

    That third value — seen, resolvable or not — is what lets a caller tell
    "unresolvable right now" apart from "not cited anywhere any more": a
    citation whose assembly disappeared is still sitting in the handbook, so
    it belongs in `seen` even though it never makes it into `corpus`.

    Chapters are read directly from docs/ck rather than from `git ls-files`,
    unlike check_docs_links: the handbook is one directory of tracked files,
    and reaching for git here would buy nothing while making the function need
    a repository to run at all.
    """
    corpus, problems, seen = {}, [], set()
    structures = {}  # one decode per assembly, not one per citation
    for chapter in sorted((Path(root) / "docs" / "ck").glob("*.md")):
        for number, line in enumerate(chapter.read_text().splitlines(), start=1):
            for token, citation in find(line):
                seen.add(token)
                # Two ways a citation can fail to resolve, and they are not the
                # same thing. A name the decompile has no file for is a broken
                # citation and goes in `problems`, as it always has. A file that
                # exists but no longer holds the named symbol, or the cited
                # line, is the third outcome: it belongs in the corpus as None,
                # so that compare() can tell "stopped resolving" from "never
                # recorded".
                source = source_for(citation.assembly, decompile)
                if source is None:
                    problems.append(f"{chapter.name}:{number}  {token}  no decompiled assembly")
                    continue
                if source.suffix != ".cs" and tier(citation) != "absolute":
                    # A member or type anchor into a file that has no elements
                    # to name. Reported here rather than as a `None` in the
                    # corpus, because `compare` would then name a class or
                    # member that is gone, which this file never had.
                    problems.append(
                        f"{chapter.name}:{number}  {token}  "
                        f"{citation.assembly} is not C#, so it has no elements to name"
                    )
                    continue
                corpus[token] = resolve_citation(citation, decompile, structures)
    return corpus, sorted(problems), seen


def why_unresolved(key):
    """What a citation that names a known file but no text in it has run into.

    A bare line number can only have run off the end of the file. A symbol
    anchor has three ways to fail and `locate` answers all of them with the same
    None, so the message lists them rather than picking one: naming the rename
    alone was wrong for the members an update had merely made shorter.
    """
    if tier(parse(key)) == "absolute":
        return "points past the end of the file"
    return (
        "no longer resolves — the class or member is gone, shorter than the cited line, "
        "or no longer named unambiguously"
    )


def read_snapshot(snapshot_file):
    """The snapshot document, or ValueError for anything that is not one.

    Includes valid JSON of another shape. Read leniently, a file without its
    `citations` key says "no earlier record", which is how a capture would lose
    one it could not see.
    """
    document = json.loads(snapshot_file.read_text())
    if not isinstance(document, dict) or not isinstance(document.get("citations"), dict):
        raise ValueError("it holds no `citations` object")
    for optional in ("carried_over", "relocated_from"):
        if not isinstance(document.get(optional, {}), dict):
            raise ValueError(f"its `{optional}` is not an object")
    return document


def carry_over(keys, earlier):
    """The records `earlier` has for `keys`, and the build each was read from.

    `--capture` rebuilds the snapshot from what resolves now, and the record of
    a citation that does not says what its line used to say, which is what the
    sentence in the handbook was weighed against. So it is kept, and the
    comparison goes on reporting the citation regardless.

    The build has to travel with it. The snapshot has one `game_version`, and
    under that alone a kept record would be certified for a build it was never
    read from. A record kept before has its build in `carried_over` already.

    An empty record is not kept: it is evidence of nothing.
    """
    kept = {key: earlier["citations"][key] for key in keys if earlier["citations"].get(key)}
    version = earlier.get("game_version") or "unknown"
    builds = earlier.get("carried_over", {})
    return kept, {key: builds.get(key, version) for key in kept}


def changes(earlier, records, cited):
    """The records that writing `records` overwrites, drops and adds, one line each.

    A wrong decompile, a handbook from another checkout and drift nobody has
    read yet all do their damage here, and none of them looks unusual from
    inside the run. So it is reported at the result rather than guessed at from
    the cause. A new record is the one moment its text can still be read against
    the sentence citing it: from then on the comparison only confirms it.
    """
    overwritten = [
        f"{key}  overwritten  was: {render(lines)}  now: {render(records[key])}"
        for key, lines in sorted(earlier.items())
        if key in records and records[key] != lines
    ]
    dropped = [
        f"{key}  dropped, no longer cited anywhere  was: {render(lines)}"
        for key, lines in sorted(earlier.items())
        if key not in cited
    ]
    added = [
        f"{key}  new  now: {render(lines)}"
        for key, lines in sorted(records.items())
        if key not in earlier
    ]
    return overwritten, dropped, added


def render(lines):
    """One readable form for a record, including an empty one from an old snapshot."""
    return " / ".join(lines) if lines else "(past end of file)"


def compare(corpus, snapshot, cited):
    """Report drift between the corpus and the snapshot, in four distinct shapes.

    A citation that does not resolve, one whose recorded line text no longer
    matches what is there now, one the snapshot has never seen, and a snapshot
    entry for a citation that has genuinely dropped out of the handbook.

    That last shape is judged against `cited` — every citation key collect()
    saw, resolvable or not — rather than against `corpus`. A citation whose
    assembly disappeared is unresolvable, so it is absent from `corpus`, but
    it is still sitting in the handbook and must not also be reported as
    stale: that reads as "delete this snapshot entry", which would erase the
    one thing still recording what the line used to say.
    """
    problems = []
    for key, lines in corpus.items():
        if lines is None:
            # Deliberately not "not in the snapshot": the two prescribe
            # opposite actions, and reporting a rename as a missing capture
            # would invite writing the vanished symbol in as though it were
            # fine. The recorded text goes with it, because it is what whoever
            # repairs the citation has to look for.
            was = f"  was: {render(snapshot[key])}" if snapshot.get(key) else ""
            problems.append(f"{key}  {why_unresolved(key)}{was}")
        elif key not in snapshot:
            problems.append(f"{key}  not in the snapshot — run --capture")
        elif snapshot[key] != lines:
            problems.append(f"{key}  was: {render(snapshot[key])}  now: {render(lines)}")
    problems += [f"{key}  no longer cited anywhere" for key in snapshot if key not in cited]
    return sorted(problems)


DEFAULT_DECOMPILE = Path.home() / "Projects/checkouts/CoreKeeperDecompile"
DEFAULT_SNAPSHOT = Path(__file__).resolve().parent / "ck-citation-snapshot.json"
# From the script, like the snapshot: taken from the working directory instead,
# the two could belong to different checkouts, and a capture then rewrote one
# checkout's records from the other's handbook.
DEFAULT_ROOT = Path(__file__).resolve().parent.parent


def main(argv):
    """Parse args and run the capture or compare mode the module docstring describes.

    Both modes return 1 when they could not look: no decompile tree, no citation
    found, and for a compare no readable snapshot. A compare also returns 1 when
    it turns up problems. A capture that ran returns 0 even when it leaves
    unresolved citations behind: those are a handbook defect to fix, not a
    reason to refuse recording what did resolve. It refuses, writing nothing,
    when the decompile is the wrong one -- it contradicts the game version, or no
    citation resolves in it -- and when the snapshot cannot be read and may hold
    the last record of a citation.
    """
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("root", nargs="?", default=str(DEFAULT_ROOT))
    parser.add_argument("--capture", action="store_true", help="record, do not compare")
    parser.add_argument(
        "--game-version",
        help="game version this capture reflects, e.g. 1.2.1.5-8be0 (required with --capture)",
    )
    parser.add_argument("--decompile", default=str(DEFAULT_DECOMPILE))
    parser.add_argument("--snapshot", default=str(DEFAULT_SNAPSHOT))
    args = parser.parse_args(argv[1:])

    if args.capture and not args.game_version:
        # Required rather than optional: a capture that silently records no
        # version reproduces the exact defect this argument exists to close.
        parser.error("--capture requires --game-version (e.g. 1.2.1.5-8be0)")

    decompile = Path(args.decompile).expanduser()
    if not decompile.is_dir():
        print(f"decompile tree not found: {decompile}")
        return 1
    build = build_of(decompile)
    if args.capture and build and build != args.game_version:
        print(
            f"--game-version {args.game_version}, but {decompile} is of {build} — nothing captured"
        )
        return 1

    # Named in every outcome: the root does not follow the working directory, so
    # the main checkout's script started inside a worktree reads the main
    # checkout's handbook, and an OK has to say which one it is about.
    handbook = Path(args.root).resolve() / "docs" / "ck"
    corpus, problems, cited = collect(Path(args.root), decompile)
    if not cited:
        # Zero here means "not looked at", never "the handbook cites nothing".
        # Let through, a capture empties the snapshot and exits 0, and the
        # compare after it prints "OK — 0 citation(s)". `anchor_citations`
        # refuses an empty census on its own write path for the same reason.
        print(f"no citation found in {handbook} — is this the repository root?")
        return 1

    if args.capture:
        return capture(args, handbook, decompile, build, corpus, problems, cited)

    snapshot_file = Path(args.snapshot)
    if not snapshot_file.is_file():
        print(f"no snapshot at {snapshot_file} — run with --capture first")
        return 1
    try:
        document = read_snapshot(snapshot_file)
    except ValueError as problem:
        print(f"{snapshot_file} cannot be read ({problem}) — restore it, or --capture anew")
        return 1
    snapshot = document["citations"]
    game_version = document.get("game_version")
    if game_version:
        print(f"comparing against snapshot captured at game version {game_version}")
    else:
        # A snapshot captured before this flag existed. Say so rather than
        # crashing on a missing key — the fix is a recapture, not a traceback.
        print(
            "snapshot has no recorded game version "
            "(captured before --game-version was required) — recapture to add one"
        )
    # Said, not refused: the two differ after every update, which is when this
    # gets run. Left unsaid, an OK against the tree of the old build reads as
    # one about the new.
    print(
        f"reading {handbook} against {decompile}, which is of {build or 'a build it does not name'}"
    )
    carried = {k: v for k, v in document.get("carried_over", {}).items() if k in snapshot}
    if carried:
        print(
            f"{len(carried)} record(s) in the snapshot were kept unresolved, "
            f"read from {', '.join(sorted(set(carried.values())))}"
        )
    relocated = document.get("relocated_from", {}).keys() & snapshot.keys()
    if relocated:
        print(
            f"{len(relocated)} record(s) relocated since that capture — "
            "run --capture once nothing is left open"
        )
    problems += compare(corpus, snapshot, cited)

    if problems:
        print(f"{len(problems)} problem(s):")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print(f"OK — {len(corpus)} citation(s), every cited line unchanged")
    return 0


def capture(args, handbook, decompile, build, corpus, problems, cited):
    """Write what resolves now into the snapshot, and say what that does to the old one.

    Only what resolves is recorded anew. A citation that does not keeps the
    record it had (`carry_over`) or gets none: the snapshot records what a line
    says, and null is not something a line can say.
    """
    snapshot_file = Path(args.snapshot)
    resolved = {key: lines for key, lines in corpus.items() if lines is not None}
    unresolved = sorted(cited - resolved.keys())
    if not resolved:
        # The other silent zero: chapters were read and the decompile answered
        # none of them.
        print(f"none of {len(cited)} citation(s) resolves in {decompile} — wrong decompile?")
        return 1

    earlier, fault = {"citations": {}}, None
    if not snapshot_file.is_file():
        fault = f"there was no snapshot at {snapshot_file}"
    else:
        try:
            earlier = read_snapshot(snapshot_file)
        except ValueError as problem:
            fault = f"the snapshot it replaced could not be read ({problem})"
            if unresolved:
                # With everything resolving it may be replaced, which is how a
                # snapshot left conflicted by a rebase is repaired. Here it may
                # hold the last record of a citation.
                print(
                    f"{snapshot_file} cannot be read ({problem}), and it may hold the last "
                    f"record of {len(unresolved)} citation(s) that do not resolve now — "
                    "restore it or fix them first:"
                )
                for key in unresolved:
                    print(f"  {key}")
                return 1

    kept, builds = carry_over(unresolved, earlier)
    records = {**resolved, **kept}
    overwritten, dropped, added = (
        ([], [], []) if fault else changes(earlier["citations"], records, cited)
    )
    document = {"citations": records, "game_version": args.game_version}
    if kept:
        document["carried_over"] = builds
    snapshot_file.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")

    print(
        f"captured {len(resolved)} citation(s) of {handbook} "
        f"at game version {args.game_version} to {snapshot_file}"
    )
    if not build:
        print(f"{decompile} does not name its build, so that version is unchecked")
    if fault:
        print(f"{fault}, so nothing was compared")
    if kept:
        print(f"kept the earlier record of {len(kept)} citation(s) that do not resolve now")
    if overwritten or dropped or added:
        print(
            f"{len(overwritten)} record(s) overwritten, {len(dropped)} dropped, {len(added)} new:"
        )
    for line in overwritten + dropped + added:
        print(f"  {line}")
    for problem in problems:
        print(f"  {problem}")
    for key in unresolved:
        fate = "earlier record kept" if key in kept else "not captured"
        # Without a decompiled file there is no cause to add: `problems` has it.
        why = f"{why_unresolved(key)}; " if key in corpus else ""
        print(f"  {key}  {why}{fate}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
