#!/usr/bin/env python3
"""Check (and optionally fix) line wrapping in this repository's Markdown.

Editing prose by pattern lengthens a line without rewrapping the paragraph it
sits in. The result is invisible to a link checker and to a formatter, but it
accumulates: one substitution left a 142-column line in a file wrapped at 80.

Two things this does NOT do, both learned the hard way:

**It does not impose a width.** Each file is measured against the width it
already uses, taken from its own median line length. Two chapters here are
written at ~88 columns and the rest at 80; forcing one number on all of them
would rewrite hundreds of untouched lines to satisfy a convention nobody
agreed on.

**It does not flag a line for being short.** A break is only a defect if a
better one was available — a long code span or link simply cannot be split, and
a paragraph that ends at column 60 because the next token is 25 characters wide
is correctly wrapped. A first version of this check compared against a flat 80
and reported 763 findings, essentially none of them real.

One known gap, shared with check_docs_links: a fence opened with ``` and closed
with ~~~ toggles the same flag, so the two are interchangeable here though
Markdown requires them to match. No tracked file uses ~~~ at all.

Usage:
    uv run utils/check_docs_wrapping.py [--fix] [path ...]
"""

import os
import re
import subprocess
import sys
import textwrap
from itertools import pairwise
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from citation_notation import ASSEMBLY
from citation_notation import FINDER

FENCE = re.compile(r"^\s*(```|~~~)")
# A link is kept whole on one line for the sake of reading the source. The
# rendered output is fine either way — CommonMark allows a break inside link
# text — but an editor's source view stops highlighting a link it cannot see
# whole, so it reads as loose brackets while writing.
LINK = re.compile(r"\[([^\]]*)\]\([^)\s]+\)", re.S)
# a bullet needs whitespace after the marker; "*emphasis*" starting a line is
# prose, and treating it as a list ends the paragraph where it should continue
BULLET = re.compile(r"^(\s*)([-*+]|\d+\.)(\s+)(.*)$")
GLUE = "\x00"  # stands in for a space inside a link or a citation while wrapping
PAD = "\x01"  # filler that gives a placeholder the link's *visible* length
# a token is "a link" even with trailing punctuation: "[x](y)," is still one
LINK_TOKEN = re.compile(r"\[[^\]]*\]\([^)\s]+\)[.,;:!?)\]]*$", re.S)
# the same shape anchored at the start, for a line that begins with a link
LINK_TOKEN_START = re.compile(r"\[[^\]]*\]\([^)\s]+\)[.,;:!?)\]]*", re.S)
WIDE_WIDTH, NARROW_WIDTH = 88, 80
MIN_SAMPLE = 10  # prose lines needed before a file's own width is believed
OVERSHOOT = 12  # columns past target before a long line counts as a defect
# A file changes its own measured width by being fixed, so one pass can leave
# work behind. Two suffice in practice; the cap is what turns a fixer and a
# checker that genuinely disagree into a reported failure instead of a hang.
FIX_PASSES = 5
SLACK = 18  # how far below target a line may sit before it looks broken


def glue_links(text):
    """Make every link one unbreakable token, without changing its length."""
    return LINK.sub(lambda m: m.group(0).replace(" ", GLUE), text)


def glue_citations(text):
    """Make every citation one unbreakable token, without changing its length.

    The counterpart to `glue_links` for the other reference this handbook
    writes that carries a space: a member specification's parameter list, as
    in `Pug.Other:RuntimeDataBlocks:CreateRuntimeInstance(Type, long, …):16`.
    41 of the handbook's 809 distinct citations carry one, whether already
    anchored or still to be -- a count of the hazard, not of the migration's
    progress, so it does not move as chapters are anchored.

    A split citation is worse than a split link, which is the reason this
    exists rather than a preference. A broken link survives as visible
    markup; a citation with a newline inside it matches no pattern at all, so
    `check_citation_drift`, `check_citation_style` and `verify_status`'s
    normaliser all stop seeing it in the same moment -- quietly, and with the
    snapshot then reporting it as no longer cited anywhere, which reads as an
    invitation to delete the one record of what the line used to say.
    Measured: rewrapping a freshly anchored `platforms.md` broke 2 of its 3.
    """
    return FINDER.sub(lambda m: m.group(0).replace(" ", GLUE), text)


def visible_len(text):
    """Width the reader sees: a link counts as its text, not its markup.

    `[multiplayer and server](multiplayer-and-server.md)` is 51 columns of
    source and 22 of reading. Measuring the source leaves a rendered paragraph
    ragged wherever links cluster — in this handbook, 74 of 127 lines carrying
    a link fell more than 20 columns short.

    Emphasis and code spans are deliberately *not* discounted: bold renders
    wider than plain and code renders in another face, so dropping their
    markers would trade one wrong measure for another.
    """
    return len(LINK.sub(lambda m: m.group(1), text))


def mask_links(text):
    """Replace each link with a placeholder of its visible length.

    This is what lets textwrap do the wrapping: it measures len(), so a link
    has to *be* its visible width while it decides where the breaks fall.
    """
    links = []

    def take(match):
        links.append(match.group(0))
        seen = match.group(1)
        tag = f"{PAD}{len(links) - 1}{PAD}"
        return tag + PAD * max(0, len(seen) - len(tag))

    return LINK.sub(take, text), links


def unmask_links(line, links):
    """Undo mask_links: replace each placeholder tag with the link it stands for."""
    return re.sub(rf"{PAD}(\d+){PAD}{PAD}*", lambda m: links[int(m.group(1))], line)


def unglue(text):
    """Undo glue_links: turn each placeholder space back into a real one."""
    return text.replace(GLUE, " ")


def split_links(lines):
    """Links in these lines that straddle a break — the defect to remove."""
    joined = "\n".join(lines)
    return [m.group(0) for m in LINK.finditer(joined) if "\n" in m.group(0)]


# A citation broken at a space inside its parameter list. `FINDER` cannot be
# reused: it is written for a token on one line, and the two guards that make
# it precise have to be restated here.
#
# Both are borrowed rather than invented. No space after the first colon is
# what keeps `skipSafetyChecks: true` and the handbook's other 190-odd
# colon-carrying code spans out; ending on a real line number is what
# separates a citation from `Mod:WorkbenchChestExtra` and from
# `PugMod.Loader:LoadScripts (...)`, which `citation_notation` records as
# indistinguishable from a citation by any other rule. The location is always
# on the last line of a broken citation, because it is the final field and no
# space follows it -- the break can only fall inside the parameter list.
#
# Any number of breaks, not one. A member specification has as many break
# opportunities as it has parameters, and the handbook's longest citation --
# `StandaloneFilesystem(string, string, …)`, 90 columns in a file measured at
# 80 -- has two. A pattern with a single `\n` detected it broken once and
# missed it broken twice, measured against that exact token.
#
# A citation with no location (`Assembly:Class:member`) is therefore not
# reported, which matches `FINDER` not discovering those in prose either.
SPLIT_CITATION = re.compile(r"`" + ASSEMBLY + r":[^\s`][^`]*\n[^`]*:[1-9]\d*(?:-[1-9]\d*)?`")


def split_citations(lines):
    """`(line number, token)` per citation straddling a break — invisible to every other check.

    1-based, counted in `lines`, so a report can name where to look. The whole
    file at once rather than a paragraph at a time: these are the only defects
    this module reports outside the prose and list passes, because they are
    the only ones that are defects in a blockquote, a table or a heading too.
    """
    joined = "\n".join(lines)
    return [
        (joined.count("\n", 0, m.start()) + 1, m.group(0)) for m in SPLIT_CITATION.finditer(joined)
    ]


def wrap_tokens(text, width, initial_indent="", subsequent_indent=""):
    """Wrap through textwrap, with links whole and never starting a line.

    textwrap does the wrapping; two rules it cannot express are applied on top.
    A link is masked by a placeholder of its *visible* length while the breaks
    are decided, because textwrap measures len() and a link's markup is far
    longer than its text. And a link that still ends up starting a line is
    pulled onto the line before it — that line may overshoot, which is the
    better trade than a short line followed by an over-long one.

    Pulling a link up shortens what remains, so the remainder is wrapped
    again. Without that the line after a pulled-up link keeps whatever length
    was left over, which is the raggedness this all exists to remove.
    """

    def fill(source, indent):
        masked, links = mask_links(glue_citations(source))
        return [
            unglue(unmask_links(line, links))
            for line in textwrap.wrap(
                masked,
                width=width,
                initial_indent=indent,
                subsequent_indent=subsequent_indent,
                break_long_words=False,
                break_on_hyphens=False,
            )
        ]

    lines = fill(text, initial_indent)
    out = []
    while lines:
        line = lines.pop(0)
        stripped = line.lstrip()
        match = LINK_TOKEN_START.match(stripped) if out else None
        if not match:
            out.append(line)
            continue
        link = match.group(0)
        rest = stripped[len(link) :].lstrip()
        out[-1] = f"{out[-1]} {link}"
        tail = " ".join(x.strip() for x in ([rest] if rest else []) + lines)
        lines = fill(tail, subsequent_indent) if tail else []
    return out


def first_token(line):
    """The next unit a wrapper must place, links and citations counted whole.

    Splitting on whitespace measures only a link's first word, so a line
    ending short to make room for one looks like a defect when it is the only
    possible break. The check has to tokenise the way the fixer does.

    A citation's parameter list is the same hazard at a smaller size: for
    `Pug.Other:Foo:Bar(int, longlonglonglong):3`, the fragment up to the
    space is 23 columns against the whole token's 44, which is the difference
    between "would have fit" and "would not" -- and the line before it is
    then reported as broken too early, with nothing the fixer can do about it.
    """
    glued = glue_citations(glue_links(line)).split()
    return unglue(glued[0]) if glued else ""


def is_prose(line):
    """A line of plain flowing text — not a heading, table, list or quote."""
    return (
        bool(line.strip())
        and not line.startswith(("#", "|", ">", " ", "\t"))
        and not BULLET.match(line)
    )


def list_items(lines):
    """Yield (first, end, cont, prefix) per list item plus its continuations.

    Links live in list items too, so leaving lists alone would make the gate
    block on something --fix cannot reach.
    """
    i, fence = 0, False
    while i < len(lines):
        if FENCE.match(lines[i]):
            fence = not fence
            i += 1
            continue
        m = None if fence else BULLET.match(lines[i])
        if not m:
            i += 1
            continue
        lead, mark, gap, _ = m.groups()
        cont = " " * (len(lead) + len(mark) + len(gap))
        j = i + 1
        while (
            j < len(lines)
            and lines[j].startswith(cont)
            and lines[j].strip()
            and not BULLET.match(lines[j])
            and not FENCE.match(lines[j])
        ):
            j += 1
        yield i, j, cont, f"{lead}{mark}{gap}"
        i = j


def width_sample(lines):
    """Every line whose length is evidence of the width this file is written at.

    The sample used to be is_prose alone, and is_prose excludes list items — so
    a file made mostly of bullets was measured by whatever few paragraphs it
    happened to carry. item-checklist's roadmap has six of them and 831 lines
    wrapped at 88: the six decided, the width came out eight columns short, and
    240 correctly wrapped bullets were reported as too long. A bullet's first
    line is wrapped text like any other and belongs in the sample.

    Its continuations are too, in principle, and are left out because measuring
    across every repository here they changed no file's answer — so they are
    sample size without information, at the cost of admitting indented code.

    Fences are skipped, which the prose-only sample never bothered with: a code
    line rarely looks like a heading or a table, so it counted as prose all
    along. Admitting list items would newly admit every "- id: foo" in a YAML
    example, which is the point at which ignoring fences stops being harmless.
    """
    fence = False
    for line in lines[body_start(lines) :]:
        if FENCE.match(line):
            fence = not fence
            continue
        if not fence and (is_prose(line) or BULLET.match(line)):
            yield visible_len(line)


def target_width(lines):
    """The width this file already uses, so a fix does not restyle it.

    Measured by the median, not a high percentile: the defects being looked for
    are over-long lines, and a percentile lets them raise the very width they
    are measured against. In a short file that is circular — one 200-column
    line would declare the file "wide" and be left alone.
    """
    lengths = sorted(width_sample(lines))
    # too few lines to infer anything: keep the default rather than let two
    # lines vote on a house style
    if len(lengths) < MIN_SAMPLE:
        return NARROW_WIDTH
    median = lengths[len(lengths) // 2]
    return WIDE_WIDTH if median > 81 else NARROW_WIDTH


def body_start(lines):
    """Skip YAML front matter — it is data, and its lines are not prose."""
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return i + 1
    return 0


def paragraphs(lines):
    """Yield (start, end) for each run of prose outside code fences."""
    i, fence = body_start(lines), False
    while i < len(lines):
        if FENCE.match(lines[i]):
            fence = not fence
            i += 1
            continue
        if fence or not is_prose(lines[i]):
            i += 1
            continue
        start = i
        # FENCE must be checked here too: a fence line starts with a backtick,
        # which is not a special leading character, so a paragraph running into
        # one would swallow it — and a rewrap would then destroy the code block.
        while i < len(lines) and is_prose(lines[i]) and not FENCE.match(lines[i]):
            i += 1
        yield start, i


def defects(para, width):
    """Reasons this paragraph is mis-wrapped; empty means it is fine."""
    found = []
    for link in split_links(para):
        found.append((0, f"link split across lines: {' '.join(link.split())[:60]}"))
    # A split citation is deliberately *not* reported here. `process` scans the
    # whole file for those, once, because they are defects in a blockquote and
    # a table too — regions this function is never called on. Reporting them
    # in both places would print one defect twice.
    for offset, line in enumerate(para):
        # long only counts when a break was actually available before the target
        # a line that overshoots because it ends on a link is correct by
        # construction — wrap_tokens put it there on purpose
        if visible_len(line) > width + OVERSHOOT and not LINK_TOKEN.search(line):
            # Glued first, so a space inside a citation is not mistaken for a
            # break opportunity. Gluing does not change the length, so the
            # slices still name the same columns. Without it, the anchored
            # `platforms.md` reports a 103-column line nothing can shorten --
            # it is `(`, a 99-column citation and `;` -- and the fixer and the
            # checker then disagree until FIX_PASSES runs out.
            #
            # Looked for past the window as well, because a citation can fill
            # the window on its own and hide every break behind it. That cost
            # seven lines on the branch that introduced the glue, the longest
            # 142 columns in a file wrapped at 80 -- a line of one citation
            # plus a trailing clause, where moving the clause down shortens it
            # to 103. What stays exempt is a line with no space at all outside
            # its citations: there, nothing can move anywhere.
            glued = glue_citations(line)
            if " " in glued[: width + 1].rstrip()[20:] or " " in glued[width + 1 :]:
                found.append((offset, f"{visible_len(line)} visible columns, target {width}"))
    for offset, (line, nxt) in enumerate(pairwise(para)):
        # a link belongs on the line it started on, however long that makes
        # it — so a line ending just before one is a break in the wrong place
        if LINK_TOKEN.match(first_token(nxt)):
            found.append((offset, "line ends where a link should have stayed"))
            continue
        # a line introducing a block ("as follows:") or closing a thought ends
        # short on purpose
        if line.rstrip().endswith((":", ".", "—")):
            continue
        # short only counts when the next word would have fit comfortably
        if (
            visible_len(line) < width - SLACK
            and visible_len(line) + 1 + visible_len(first_token(nxt)) <= width - 2
        ):
            found.append((offset, f"breaks at {visible_len(line)} visible, target {width}"))
    return found


def process(path, fix):
    """Check (or, with fix, rewrite) one file's wrapping; return (problems, count fixed).

    Prose paragraphs and list items are walked in two separate passes rather
    than a shared one, because a list item's wrap has to preserve its bullet
    and hanging indent while defects() applies the identical checks to both —
    there is nothing left for a merged path to buy. The second pass reads
    `lines` only after the first has rebuilt it, so a --fix run that rewraps a
    paragraph and then a list sees the paragraph's own rewritten text.
    """
    lines = path.read_text().splitlines()
    width = target_width(lines)
    problems, rewrapped, out, last = [], 0, [], 0

    # Over the whole file, before either pass and independently of both: a
    # citation no checker can read is a defect wherever it sits, and the two
    # passes below deliberately do not enter a blockquote, a table or a
    # heading. `docs/ck/` carries 56 blockquote lines across five chapters,
    # three of them with citations, and anchoring lengthens every citation by
    # some 40 characters -- which moves them into the class that wraps, in the
    # one region nothing was looking at. Reported without a line number and
    # without `--fix` claiming it can reach them, which is the honest split.
    for number, citation in split_citations(lines):
        problems.append(
            f"{display(path)}:{number}  citation split across lines: {' '.join(citation.split())}"
        )

    for start, end in paragraphs(lines):
        para = lines[start:end]
        # A one-line paragraph was skipped here, reasoning that a single line
        # has no break to get wrong. It has a length, though, and a substitution
        # that joins two lines produces exactly that shape — so the skip hid the
        # longest line in the file, which is the defect this check exists for.
        found = defects(para, width)
        if not found:
            continue
        for offset, why in found:
            problems.append(f"{display(path)}:{start + offset + 1}  {why}")
        if fix:
            new = wrap_tokens(" ".join(x.strip() for x in para), width)
            if new != para:
                out.extend(lines[last:start])
                out.extend(new)
                last = end
                rewrapped += 1

    if fix and rewrapped:
        out.extend(lines[last:])
        lines = out

    # list items wrap separately: bullet and hanging indent must survive
    out, last, listed = [], 0, 0
    for first, end, cont, prefix in list_items(lines):
        item = lines[first:end]
        # The same rules as prose, deliberately. This path used to carry its own
        # pair of checks — too long, and a split link — and so never asked the
        # question prose has been asked all along: whether the next word would
        # have fit on the line before. A substitution that shortens a line leaves
        # exactly that defect, and a bullet reading 26 columns wide beside
        # 78-column neighbours passed as correctly wrapped.
        found = defects(item, width)
        if not found:
            continue
        for offset, why in found:
            problems.append(f"{display(path)}:{first + offset + 1}  list item: {why}")
        if not fix:
            continue
        # the bullet comes back via initial_indent; leaving it in the body
        # produced "- - text"
        body = " ".join([item[0][len(prefix) :].strip()] + [x.strip() for x in item[1:]])
        new = wrap_tokens(body, width, initial_indent=prefix, subsequent_indent=cont)
        if new != item:
            out.extend(lines[last:first])
            out.extend(new)
            last = end
            listed += 1

    if fix and listed:
        out.extend(lines[last:])
        lines = out

    if fix and (rewrapped or listed):
        path.write_text("\n".join(lines) + "\n")
    return problems, rewrapped + listed


# Frozen by intent: a design spec records what was decided at a point in time.
# Reformatting one rewrites history for no reader's benefit. The review
# fixtures are frozen for a stronger reason — they are verbatim diffs with
# planted errors, calibration material whose line breaks are part of what is
# being tested. Rewrapping one silently invalidates the calibration the lanes
# were measured against, which is the opposite of a formatting improvement.
# The scoring keys are the other half of that same instrument — they say which
# errors were planted in those fixtures and are what a run is graded against —
# so freezing the fixtures while reformatting their answer key would leave the
# calibration half-preserved, which is worse than not freezing either.
FROZEN = (
    "docs/specs/",
    ".claude/skills/ck-docs-review/fixtures/",
    ".claude/skills/ck-docs-review/scoring/",
)


def display(path):
    """Render `path` relative to the repo root, for messages a reader can act on.

    Falls back to the raw path when it is not underneath the repo at all —
    which happens in tests, and must not raise instead of merely being less
    tidy.
    """
    try:
        return str(path.resolve().relative_to(Path(__file__).resolve().parent.parent))
    except ValueError:
        return str(path)


def markdown_files(root):
    """Tracked and untracked-but-not-ignored *.md under root, minus the FROZEN paths.

    Mirrors check_docs_links' function of the same name, without its
    existing/missing split: every path returned here has already passed
    `is_file()`, so there is no "tracked but gone from disk" case left to
    report.
    """
    # GIT_DIR and GIT_INDEX_FILE outrank -C, and a hook runs with both set:
    # inherited, this would list the hook's repository no matter which root
    # was asked for. Strip them so -C means what it says.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    result = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "*.md",
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    seen = dict.fromkeys(result.stdout.splitlines())
    return [
        root / line
        for line in seen
        if line and (root / line).is_file() and not line.startswith(FROZEN)
    ]


def expand(args):
    """Files as given; a directory as the root of a repository to scan.

    check_docs_links has taken a root all along, which is how a mod repo runs
    the parent's copy over its own tree. This one took files only and died on
    the "." such a hook passes, so it could not be wired there at all — and the
    mod repos, where the documentation actually is, went unchecked.
    """
    out = []
    for arg in args:
        path = Path(arg)
        out += markdown_files(path) if path.is_dir() else [path]
    return out


def main(argv):
    """Check or (with --fix) rewrite the wrapping of every requested file.

    With no path argument, scans the whole repository via markdown_files();
    given paths, expand() resolves each one — a file as itself, a directory as
    the root of a nested repository to scan on its own terms, which is how a
    mod repo's pre-commit hook reaches this script's checks over its own tree
    rather than the parent's.
    """
    fix = "--fix" in argv
    args = [a for a in argv[1:] if not a.startswith("--")]
    root = Path(__file__).resolve().parent.parent
    files = expand(args) if args else markdown_files(root)

    # Fixing is a loop, because a file's width is measured once per pass — from
    # the lines that pass finds on entry — and the pass then changes those
    # lines. Rewrapping long paragraphs adds a short tail to each, the median
    # falls, and a file measured at 88 becomes one measured at 80, with lines
    # the first pass was right to leave alone. One repository committed clean
    # and was rejected by the gate it had just installed.
    problems, rewrapped, checked = [], 0, 0
    for _ in range(FIX_PASSES if fix else 1):
        problems, moved, checked = [], 0, 0
        for f in sorted(files):
            p, r = process(f, fix)
            problems += p
            moved += r
            checked += 1
        rewrapped += moved
        if not fix or not moved:
            break

    if fix:
        print(f"rewrapped {rewrapped} paragraph(s) across {checked} file(s)")
        # Only reachable if the passes ran out while still finding defects,
        # which means the fixer and the checker disagree about something rather
        # than that the file needs one more turn. Silence there would be the
        # original defect again, one layer up.
        if problems:
            print(f"{len(problems)} line(s) still mis-wrapped after {FIX_PASSES} passes:")
            for p in problems:
                print(f"  {p}")
            return 1
        return 0
    if problems:
        print(f"{len(problems)} mis-wrapped line(s):")
        for p in problems:
            print(f"  {p}")
        print("\nfix with: uv run utils/check_docs_wrapping.py --fix")
        return 1
    print(f"OK — {checked} Markdown files, wrapping consistent")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
