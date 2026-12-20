---
name: ck-verify-chapter
description: Use when verifying one chapter of the docs/ck/ handbook against the decompile, the mod corpus and the running game — the chapter-by-chapter programme, not a review of a pull request.
---

# ck-verify-chapter

Verify one chapter of `docs/ck/`, statement by statement, and leave every
statement on the scope its evidence carries.

The goal is not to find wrong sentences. A sentence needs reworking when it
claims more than its evidence supports, which is why a true sentence gets
touched too: one that happens to be right without saying how far it reaches
will be overturned by the next finding rather than extended by it.

## A chapter that already carries a verification commit

`git log --grep='^docs(ck): verify <chapter>'` may well find one. A
verification commit vouches for two things together, and expires when either
one moves: **the text as it stood in that commit**, weighed against **the build
named in its subject line**. Check both before calling a chapter verified —
`uv run utils/verify_status.py` applies the rule below to every chapter at once,
uncommitted edits included, and is the quickest way to pick the next one.

**The text: verified up to that commit, and not one line further.** Every line
changed since was written after the pass and seen by nobody in it — that holds
for ten changed lines as much as for three hundred, so the size of the diff
decides how much work is left, never whether the chapter still counts as
verified. List exactly what is unverified:

    git diff <that commit> HEAD -- docs/ck/<chapter>.md

A chapter can move on the very day it was verified: `multiplayer-and-server.md`
changed by 25 lines within hours of its 1.3.0.5 pass, through the cross-chapter
sweep of another chapter's pass. When the diff is small, verify those hunks —
each with the context its statements depend on, not the changed lines alone. When
most of the chapter has changed, run the full procedure: calling that a re-check
invites sampling where a pass is needed.

**The build: a major or minor update voids the verdict, a hotfix voids what it
touched.** The version string is read as `major.minor.patch.hotfix`:

- **The first three parts differ** from the build the current game ships (e.g.
  `1.2.1.5` against `1.3.0.5`): the chapter is unverified, even with not one
  line changed. Run the full procedure against the current build.
- **Only the fourth part differs:** the verdict stands, except for the claims
  whose cited code the hotfix changed. For an anchored chapter
  `utils/check_citation_drift.py` names them on its own — a citation that no
  longer resolves has a member that is gone, shorter or ambiguous now, and one
  that resolves to different text sits on code that changed. For a chapter still
  carrying absolute lines, `utils/relocate_citations.py` names them: every
  citation whose recorded line text it cannot place in the new decompile.
  Re-verify those claims, and say plainly in the commit body what was not
  re-checked: a claim with no citation, and one whose cited line survived while
  the code around it changed, are both invisible to either report.

The reason for this boundary, and against treating an update as a mere prompt to
re-read: two chapters were verified against 1.3.0.5 on 2026-10-08, after the 1.3
update had moved roughly 127,000 lines of decompile, and they came out opposite
ways. `multiplayer-and-server.md` yielded exactly one finding the update had
caused, out of many, and it sat in a *different* chapter that nobody had
verified. `harmony-and-ecs.md` yielded the reverse: 1.3 had removed the
dedicated-server Burst trap, that chapter's most central claim, corrected once
already for scope and carrying a `CLAUDE.md` bullet built on top of it — while
its text, and therefore any diff of it, stood unchanged. So an update's findings
do not collect where nobody has looked; they land on whatever the update happened
to touch, and no measure taken on the chapter's own text can see them.

Say in the commit body which case it was — full pass, changed hunks since
`<commit>`, or hotfix claims — so the next session can read the chapter's state
off the log instead of reconstructing it.

## Dispatch

Read the chapter yourself before dispatching. The three lanes verify
assertions; whatever is wrong with a chapter that is *not* an assertion has no
other reader — a stray leading space mid-sentence, the shape a deletion
leaves behind, passes both documentation gates and every lane's contract
alike, and only a reading catches it.

Run the gates once before dispatching too, not only at commit time:

    uv run utils/check_docs_links.py .
    uv run utils/check_docs_wrapping.py .
    uv run utils/check_citation_drift.py
    uv run utils/check_citation_style.py .

The last one is a commit gate like the first two, and it has two halves that
fail differently. The **syntactic** half rejects a citation form rather than a
wrong target: an assembly inherited from an earlier sentence (`` `:419767` ``)
and a number outside the backticks (`` `Pug.Other` ~355773 ``) are both refused,
and that one blocks. It matters more than it looks — the short forms are
invisible to `check_citation_drift.py` too, so a chapter full of them passes a
drift check that never examined them.

The **structural** half asks whether a well-formed citation is the best form
available: a bare number where an element could be named, an ambiguous member
spelling, a form longer than it needs to be. It **reports and does not block**,
and the count it prints is large while the migration runs — it names every
citation in every chapter that is still absolute. So a number there is not a
finding against this pass; what is, is a line naming the chapter being worked.
It needs the decompile and `tree-sitter`, and says so when it skips instead of
passing quietly.

Thirty seconds, and what it buys is the chapter's starting state — a gate
failure found later is either something this pass introduced or something
that was already there, and without a baseline there is no way to tell
which.

Work happens in a scratch directory outside any tracked path, made once per
chapter and reused for the rest of this run:

    WORK=$(mktemp -d "${TMPDIR:-/tmp}/ck-verify-chapter.XXXXXX")

Spell the template out like this rather than with `-t`: BSD `mktemp -t` takes a
bare prefix, GNU `mktemp` — which Homebrew puts first in `PATH` — refuses one
without `XXX`, leaves `WORK` empty, and every later `"$WORK/…"` then points at
the filesystem root.

Render the chapter as a diff — a whole chapter *is* the diff against the empty
file, which is the shape the lanes' contracts already accept — and write both
it and a copy of the full file into `$WORK` rather than into a message:

    git diff --no-index /dev/null docs/ck/<chapter>.md > "$WORK/diff.txt"
    cp docs/ck/<chapter>.md "$WORK/full.md"

Everything pasted into a dispatch prompt stays in the orchestrator's own
context for the rest of the session, and pasting the same content into three
separate prompts triples that cost regardless of chapter length. A path costs
one line either way, so it is the default here rather than something reached
for only past some length.

Fill this template and send it unchanged to all three lanes:

    THIS IS NOT A PULL REQUEST: two of the three lanes are defined for a pull
      request into Pugstorm's CoreKeeperModDocs — that is their trigger, in
      their own frontmatter. This is a chapter of this handbook, verified
      statement by statement; treat every sentence as newly asserted.
    DIFF (REQUIRED): $WORK/diff.txt
    FULL FILE (REQUIRED): $WORK/full.md
    DECOMPILE — client: ~/Projects/checkouts/CoreKeeperDecompile/
    DECOMPILE — dedicated server: ~/Projects/checkouts/CoreKeeperDecompile/DedicatedServer/
    CORPUS — mod repositories: enumerate under the core_keeper root with
      cd /Users/valgard/Projects/private/core_keeper && find . -maxdepth 2 -name .git -not -path "./.git*" | sed 's|^\./||; s|/\.git$||' | grep -v "^CoreKeeperModSDK$" | sort
      The `cd` is required, not a convenience: without it, a lane starting
      from a worktree or a mod repository gets nothing back, silently.
    CORPUS — installed third-party mods: …/CrossOver/Bottles/Core Keeper/drive_c/users/Public/mod.io/5289/mods/<id>/Scripts/
    CORPUS — a named foreign mod: resolve the path yourself with
      `uv run utils/mod_source.py <name>` and put the result in the dispatch.
      Never leave a lane to find a mod by name: without a path it searches the
      filesystem, which on this machine reaches the SMB shares and the Time
      Machine volume under /Volumes, and it does not stop early even when the
      mod is sitting in the local cache.
    SEARCH CAVEAT: this directory's .gitignore is /*, and the in-session grep
      honours it — a root-relative search across the mod repositories returns
      nothing at all, silently. Use `command grep`. The handbook is also
      hard-wrapped, so a multi-word phrase is routinely split across two
      lines and a phrase grep misses text that is present even where the
      search reaches the file — search for a fragment, not the whole phrase.
      Either way, an empty result is inconclusive, not evidence of absence.
    OUT OF BOUNDS: do not read any path ending in skills/ck-docs-review/ or
      skills/ck-verify-chapter/. Their fixtures and scoring notes carry worked
      examples with their verdicts — reading them swaps your own source reading
      for a memorised answer.
    REPORT: write your full report to $WORK/<lane-name>.md and return only a
      compact index — one line per assertion, its label and verdict. The
      orchestrator reads the file for everything else.

The lanes are `ckdocs-source-verifier`, `ckdocs-wording-attacker` and
`ckdocs-corpus-checker`. `ckdocs-repo-fit` is not dispatched here: it checks a
foreign repository's house style, which a chapter of this handbook does not
have.

The REPORT line closes the same gap from the other side. A lane's report can
run long enough that the channel carrying it back truncates it before the
orchestrator sees the rest — a function of how much the chapter raises and how
much a lane's own contract requires per assertion, not of which lane produced
it, so there is no telling in advance which report will land on the wrong side
of the limit. Writing to a file and returning only the index is the default
for exactly that reason: a run only discovers it needed the file after a
message has already lost part of a lane, silently.

## Aggregation

Every lane's findings enter the fix list; the orchestrator verifies each
against the source. None is discarded for lack of corroboration — the lanes
are deliberately non-overlapping, and each of two error classes is closed by
a single lane. A negative or exclusivity claim is closed by
`ckdocs-source-verifier` alone — a matching NO OBJECTION from
`ckdocs-wording-attacker` on the same claim is expected there, not a weak
result. A chapter's counter-case — a claim that something cannot be done,
refuted by a mod in this workspace that does it — is closed by
`ckdocs-corpus-checker` alone; the other two lanes' silence about it is
structural, not corroboration, since neither reads the corpus.

`ckdocs-corpus-checker` names its verdicts `CONFIRMED-BY-CORPUS` /
`REFUTED-BY-CORPUS` / `CORPUS-SILENT`, deliberately distinct from
`ckdocs-source-verifier`'s `CONFIRMED` / `REFUTED` / `UNSUPPORTED-BY-SOURCE`,
so an aggregated report can never blur which lane said what.

An UNSUPPORTED-BY-SOURCE verdict is reworded as an honest observation, never
dropped for lack of confirmation. Corroboration is not the filter.
Verification is.

**The fix list is a checklist, and the pass is not done while any entry on it
has no decision.** "Every lane's findings enter the fix list" says what goes
in; it does not say when the list is exhausted. A pass that fixes every
sourced error and every refutation can still read as complete while most of
a lane's wording objections sit untouched — those are a separate category
with a separate closure condition, and finishing one looks, from the outside,
like finishing the pass. Number every finding across all three lanes and
close the pass only once each number carries one of three outcomes: changed,
augmented, or dismissed with a stated reason.

Checking that off by diffing sentence text against the objection list
undercounts on purpose. For an understatement the correct fix is to leave the
true sentence standing and add beside it, not to rewrite it — so a
closed objection can leave its original wording completely unchanged next to
the addition that closed it, and a text diff reports it as still open. The
list of decisions is what a completion check compares against, not the
sentences themselves.

## Orchestrator discipline

A lane's verdict informs your check; it never substitutes for it.

## Put the scope in the sentence

Every statement says what it covers. Not in a marker beside it — in the
wording, the way a dictionary writes "the earliest **known** attestation"
rather than "the earliest".

> A DOTS system whose `OnUpdate` is Burst-compiled cannot be intercepted by
> Harmony.

Unbounded. Any case showing an exception makes this false.

> Every system this repo's mods disable Burst for is an `ISystem` struct.

Carries its scope. A mod that un-Bursts a `SystemBase` tomorrow *extends* this
statement rather than overturning it — it was never more than it says.

Three patterns already in the handbook, worth using deliberately: scope by
provenance ("every mod in this family points it at a child GameObject named
`root`", [`ui-framework.md`, Route A](../../../docs/ck/ui-framework.md#route-a--corelibs-userinterfacemodule)), by extent of measurement ("measured across
four built bundles", [`steam-workshop.md`, the SDK tab](../../../docs/ck/steam-workshop.md#what-the-sdk-tab-does)), by extent of
verification ("this is verified for the equipment/durability case", [`database-and-baking.md`, the `amount` trap](../../../docs/ck/database-and-baking.md#trap-objectdatacdamount-is-not-a-stack-size-everywhere)).

## Mark the evidence class only where its absence misleads

Being grounded in the decompile is this handbook's normal case, and the
preamble says so. A marker on most sentences carries no information. Two
classes are marked:

- **measured** — evidence gathered outside the source, not forced by the code;
  the wording names the setup that produced it (the running game, or an
  external endpoint such as the Steam store API or `steamcmd`, with the date
  and what was queried).
- **unverified** — examined, and neither the decompile, the corpus, nor a
  measurement settled it.

`unverified` is not a hedge and not a soft refutation. It is the correct answer
whenever the investigation finds nothing either way, and rounding it up to a
flat statement is the failure this whole programme exists to prevent.

**The marker is the bold form.** "This remains **unverified**: …" reads as
prose and is found by a search for that form; "nothing settles this either
way" reads better and is invisible to one, and so is a bare `unverified` used
as ordinary sandbox vocabulary rather than as the marker. There is no pool
file — `grep -rin '\*\*unverified\*\*' docs/ck/` *is* the list of open
questions, and wording that hides from that search, or a stray unmarked use
of the word, silently loses or pollutes it. Case-insensitive on purpose: a
marker written `**Unverified: whether …**`, capitalised inside a longer bold
block, is real and open, and a case-sensitive search does not find it either.

A third state never appears in the text: **unassessed**, meaning nobody has
examined it. That is the absence of a verification commit, not a mark on a
sentence — writing it into the chapters would paint the whole handbook with
markers that say nothing about their subject.

**A pass ends with a completion check against that search, not against how
confident the writing feels.** Run the case-insensitive `grep` above for the
markers that exist, then a second, wider pass for prose that could be an open
question without ever spelling the word: "is not established", "was not
established", "has not been established", "cannot be attributed", "has never
been mapped", "is an open question", "nobody has", "untested". Every hit from
either search is a decision, not a result — turn it into a proper marker, or
record why it is deliberately not one. The check exists because the prose
form is always the more elegant sentence to write, which is exactly why an
open question drifts out of the register at the moment the writing is going
well.

The same register fails in the other direction when a hit sits inside a
correction. Fixing a refuted sentence by quoting its old wording verbatim
carries the old `**unverified**` along with it, and the search then finds a
question that was *just answered*, indistinguishable from one still open.
Reword the quoted claim into plain prose instead — "left open whether …",
unmarked — rather than repeating its marker. A hit that turns up inside a
correction paragraph is a candidate for the same completion check above, not
an automatic count either way.

## Keep a correction visible

Overwriting a wrong sentence with the right one erases the one thing a reader
who remembers the old claim is looking for: whether it changed. A correction
needs to read as a correction, not merely land as one.

Two shapes for that exist in this project already — neither is a settled
convention yet, so treat either as available and neither as mandatory:

> ### Correction: thinTiny does not render damage numbers

A heading ([`prefabs-and-rendering.md`](../../../docs/ck/prefabs-and-rendering.md#correction-thintiny-does-not-render-damage-numbers)) standing where the wrong
statement stood, with the true fact spelled out immediately below it.

> ("Not in multiplayer" is the wrong scope and stood here until 2026-08-24, and
> "on a dedicated server" without a build until 2026-10-08, …)

A dated aside ([`CLAUDE.md`, the Burst section](../../../CLAUDE.md#burst-compiled-systems-are-not-harmony-patchable)) folded into the paragraph it corrects, naming
the wrong wording and the date it stopped holding. No instance of this shape
exists inside `docs/ck/` itself.

**There is no `> **Correction (…):**` blockquote form.** That has been claimed
as this project's convention before, and it was wrong — the same `grep` that
finds `unverified` finds this claim has no instances to stand on either.

**Make one of these shapes visible only when a reader could still expect the
old claim** — because it stood for a while, was published, or is quoted
somewhere else — and never in addition to a same-pass repair already made in
the running text. A `### Correction:` heading built for a sentence this same
pass had already rewritten in place corrects a version that no longer
exists; the section reads as asserting something and immediately retracting
it, and the only honest reader response is to ask why it is there. Match the
scale to the defect too: the heading is for a paragraph that was wrong as a
whole, the dated aside for a precision inside one that mostly held — a
heading over a footnote-sized fix manufactures structure the chapter does
not otherwise have.

## Questions nothing static can settle

**Establish that first, rather than reading it off the heading.** A question
that carries a marker is one an earlier pass could not settle *then*, which is
not the same as one the decompile and the corpus cannot settle now — the tree
has been read further since, and the answer may sit in a chapter the marker's
author never opened. Before designing any probe, put the question to the
decompile, to the other chapters, and to the installed mods' own sources. On
2026-09-03 that check answered two of six markers with no launch at all, and
one of the two had its answer in a sibling chapter the whole time.

The check is cheap and its failure mode is expensive in one direction only: a
question wrongly sent to a probe costs a measurement round, while one wrongly
declared answerable statically is caught the moment the search comes up empty.

Group what survives by **the game state a measurement needs**, never by chapter:
two questions needing the same state cost almost nothing together, two needing
different states are two rounds whether or not they share a chapter.

**Blocking** — other statements in this chapter depend on it. Answer it
immediately with its own small probe; assessing the dependents on a guess
propagates the guess. Rare.

**This session's batch** — every other question the chapter raises, one build,
grouped by state. One round per state, not one per chapter.

**Left standing** — a question whose state does not arise here, one belonging
to another chapter, one needing a world state too expensive to arrange for a
single answer. It is marked `unverified` and stays in the chapter, which is
both the honest answer to the reader and the record that it is open. A later
round in a matching state takes it along.

### Probe rules

- **Bundling is allowed; mixing is not.** The one-variable rule constrains a
  single *test*, not a build. Twenty independent probe points in one mod are
  fine; one probe point changing two things is not.
- **Measurement hygiene is the real cost.** A measurement counts only with the
  probe and its dependencies loaded. `DisableBurstForSystem*` registers a
  *type* ([`CLAUDE.md`, the Burst section](../../../CLAUDE.md#burst-compiled-systems-are-not-harmony-patchable)), so any other mod un-Bursting the same system
  carries the probe silently and the result is worthless — and that
  registration check is only half of it. Check separately who else **patches
  the exact method** the probe measures: the registration is a type-level
  fact, a patch on the method is a method-level one, and neither check finds
  what the other would.
- **The rule loosens for a binary question.** "Does the path fire at all" is
  insensitive to a foreign mod that only shifts a number, unlike "by how
  much" — a round built to answer the first can run with a full mod set and
  say so; the same round would be invalid for the second.
- **The rule does not apply to a probe that reads a world property.** A check
  like `world.GetExistingSystem(...) != SystemHandle.Null` counts worlds the
  engine creates, not an effect a mod's patch could have produced, so there
  is nothing for a foreign mod to colour and nothing for the hygiene check to
  rule out.
- **Smoke-check before the measurement round.** Start the game once and read
  the log for whether the probe loaded and registered its points. A probe that
  fails to compile takes all its measurements with it, and without this that is
  discovered only after the round has been played.
- **The probe is throwaway.** It lives in a mod repository, is never published,
  and is removed afterwards.
- **A dedicated server needs a connected player.** An idle one sits at
  `timescale = 0` and never simulates ([`harmony-and-ecs.md`](../../../docs/ck/harmony-and-ecs.md#proving-a-patch-is-live-on-the-server); the mechanism —
  `ECSManager` pausing on no connection rather than a heuristic — is [`multiplayer-and-server.md`](../../../docs/ck/multiplayer-and-server.md#why-an-idle-server-stops-simulating--the-actual-condition)),
  so a probe there logs nothing. To prove a patch is live server-side, log from
  the `[HarmonyPatch]` class's static constructor ([`harmony-and-ecs.md`](../../../docs/ck/harmony-and-ecs.md#proving-a-patch-is-live-on-the-server), [`multiplayer-and-server.md`](../../../docs/ck/multiplayer-and-server.md#an-idle-server-never-simulates))
  and read the log after a session with a player connected.

### Requesting the round

The measurement round is the only step in this procedure that puts the session
on hold for a person — dispatch, aggregation and rewriting all run without one.
Ask for it as a single block at the end of a message, naming: which mods to
disable (the hygiene rule above is exactly why this has to be spelled out
rather than assumed), what to start — the client, or the dedicated server plus
a player who connects — what to do in game to trigger each probe point, and
roughly how long the round takes. Then stop: don't continue into other work
while it is pending. It is a handover, not a note in passing — there is
nothing left in this chapter to verify until the result comes back, and
drifting into other work is how a returned result meets a session that has
moved on.

## Sweep outward before committing

The handbook is deliberately redundant: `harmony-and-ecs.md` and
`multiplayer-and-server.md` both speak about the dedicated server — one pair
among several that do, `persistence.md` and `platforms.md` no less than these
two — and `mod-anatomy.md` and `publishing.md` both about `requiredOn`, itself
asserted well beyond that pair, in `index.md` and `troubleshooting.md` among
others. Correcting one chapter and leaving its siblings standing is **worse
than the original** — chapters that contradict each other, with nothing
saying which one is right.

This is documented experience, not a hypothetical. Both known errors were
corrected in two documents each. `harmony-and-ecs.md` said `BurstDisabler`
"does nothing in multiplayer" until 2026-08-24
([`harmony-and-ecs.md`, the dedicated-server trap](../../../docs/ck/harmony-and-ecs.md#the-dedicated-server-trap)), and the same wrong scope sat in
`CLAUDE.md`'s own bullet until the same day ([`CLAUDE.md`, the Burst section](../../../CLAUDE.md#burst-compiled-systems-are-not-harmony-patchable)); a
`SystemBase` precedent that never existed ran the other way, originating in
`CLAUDE.md` and propagating into the chapter before both were corrected
together (same section, "There is no `SystemBase` precedent here"). Neither
correction reached a third instance of the multiplayer claim:
`docs/ck/index.md`'s own symptom table used the same wrong scope as its routing
key, and kept it until a pass on 2026-09-01 went looking for it
([`index.md`, start from the symptom](../../../docs/ck/index.md#start-from-the-symptom)).

For every statement changed, find where the same thing is asserted:

1. the other chapters of `docs/ck/`
2. the parent `CLAUDE.md` — the `SystemBase` precedent that never existed lived
   there, not in a chapter
3. each mod's own `CLAUDE.md` and `docs/`
4. this repository's `docs/` outside the handbook

Searching 3 and 4 needs `command grep`: the mod repositories are invisible to a
root-relative search here.

A mod repository is a separate repository, so a correction there is its own
commit. The sweep names both rather than assuming one commit closes it.

**A citation you insert needs to say which tree it is from.** The client and
dedicated-server decompiles the dispatch template names separately can offset
the same method by a different line count, so an unmarked citation is only
safe once the chapter has committed to one meaning for "unmarked" — state
which tree a new citation is from, or confirm the chapter's own convention
before relying on it silently. A verification pass found exactly this mixed
within one paragraph: client offsets cited between server ones, in a chapter
that had used "unmarked = client" throughout without ever saying so.

**A line-number citation is a state reference, not a fact reference, and
sweeping for it is a different search than sweeping for the same claim.** An
insertion anywhere above a cited line shifts it silently — including from a
file the citing document never mentions and asserts nothing about. That is
not the same failure as citing the wrong line to begin with: the citation was
correct when written, and it is the file around it that moved.
`utils/check_citation_drift.py` does not catch it either — it resolves
`docs/ck/` citations against the decompile, so a `.claude/skills/` file citing
`CLAUDE.md` sits outside its scope on both axes. So after changing a file,
also find what cites *into* it by line — open every one and confirm the line
still says what the citing sentence claims, the same way a citation is
checked on first use.

**Rewrap each touched file by name, or with `.`, never with a directory in
between.** `check_docs_wrapping.py --fix` treats whatever directory it is
handed as its own root, so `--fix docs/` silently rewrites the frozen
`docs/specs/` records this sweep has no business touching — nothing in the
tool's own output says so, only `git status` does. A sweep across several
chapters is exactly the situation that invites running the fixer once "to
catch everything" instead of once per file.

## Commit

    docs(ck): verify <chapter> against <game version>

The version is not decoration. There is no register file: whether a chapter
was examined is its commit history, and against which build is this line. A
commit without it makes the chapter's state unreadable a year later.

Write it in the exact-version-string shape the handbook itself already asks for,
and for the same reason — not the bare four-part game version
([`reverse-engineering.md`](../../../docs/ck/reverse-engineering.md#record-the-build-the-checkout-came-from), "record the build the checkout came from"). The shape
is a four-part build plus a short hash, as in `1.2.1.5-8be0` — deliberately an
old one here, so it cannot be mistaken for the value to use. Read the live value
from the heading of the decompile checkout's `README.md`; `game_version` in
`utils/ck-citation-snapshot.json` names the build of the last capture, which
after an update is still the old one.

**Any citation inserted into `docs/ck/` needs that same snapshot updated, in
the same commit** — a verification pass is not the only thing that adds one,
and a plain `docs(ck):` commit owes the capture just as much:

    uv run utils/check_citation_drift.py --capture --game-version <version>

Skip it and the next chapter's drift check reports those citations as "not in
the snapshot" — false positives with no relation to that later pass, which is
how one content commit left fifteen of them for the pass after it (2026-10-08).
Use the same version string as the commit line above, so the snapshot and the
commit history agree on what was checked against what.

**Resolve each new citation against the decompile before capturing it.** The
snapshot records the cited line's *text*, not its number, so capturing a
citation sitting two lines off its claim writes the wrong line in as the truth,
and the drift check then confirms it on every later run.

**Write a new citation in the anchored form** — `Assembly:Class:member:7`, the
line counted from the element's first line. The grammar and the three tiers are [reverse-engineering](../../../docs/ck/reverse-engineering.md#line-citations-carry-their-assembly).
Reading the element out of the decompile by hand is not necessary: `uv run
utils/anchor_citations.py docs/ck/<chapter>.md` reports the anchored form of
every absolute citation in the file, so writing the absolute number and
converting it is the shorter path.

**Anchoring the chapter is part of its pass, and it is one step for the whole
file.** Add `--apply` to that same command: it rewrites every citation, moves
each snapshot record to its new key, and leaves the recorded text alone, which
is what proves the new form points at the line the claim was weighed against.
Then rewrap the file by name. Two things to know about it:

- **It refuses the whole file rather than part of it**, and a refusal is a
  finding about the chapter rather than about the tool: a recorded text that no
  longer matches its line, a citation missing from the snapshot, an assembly the
  decompile has no file for. Each names the command that resolves it. Resolve
  those first — a chapter written half in each notation is worse than one
  written wholly in the old one.
- **A citation into a `.prefab` keeps its absolute line permanently**, because
  that is not C# and has no elements, so "every citation changed" is the wrong
  success test. The report names each such citation and says why. Where it says
  that no type encloses a C# line, look at the source before believing it: a
  gap in the parser reads exactly the same.

**A game update is the other case, and `--capture` is the wrong tool for it.**
When the decompile has been regenerated, the recorded text has not changed but
its line has moved, often by thousands — `utils/relocate_citations.py` finds
each recorded snippet again in the new tree and, with `--apply`, rewrites the
number in the chapter and in the snapshot. A move that would merge two citations
it leaves to you, as `collides`. It does nothing to an anchored citation and does
not need to: nothing stored carries the line any more, so the symbol stays valid
and the line is recomputed on every run. What the tool still has to do is the
citations that keep an absolute line. **Capture only once nothing
is left open:** a `--capture` run while cases are undecided writes their wrong
state in as the new truth, and the drift check then agrees with itself about
something nobody checked. The run lists the records it overwrites, drops or
adds. A line there that this pass did not cause is such a case: restore the
snapshot from git, settle it, capture again.

That also bounds what a verification commit's version string promises. It says
which build the chapter's *claims* were weighed against — relocating its
citations to a later build moves the numbers, not the verdict, so a chapter
whose citations are current can still rest on behaviour measured two updates
ago. The same sentence is what lets anchoring keep a tick: the claim was weighed
against a line, the anchored citation provably resolves to that same line, so
the verdict stands. It is the round trip that establishes that, not trust in the
tool — and `verify_status.py` counts words, so neither the re-spelling nor the
rewrap it forces reads as prose written after the pass.

## Red flags

Thoughts that mean stop, in the shape `ck-docs-review` uses:

| Thought | Reality |
|---|---|
| "The citation checks out, so the sentence is right" | Citation accuracy is not sentence accuracy; a correctly-cited line can support the wrong scope |
| "Two lanes agree" | The lanes are non-overlapping by design; agreement is not verification |
| "This sentence is true, so leave it" | A true sentence with no scope is what the next finding overturns |
| "`unverified` feels like giving up" | It is the correct answer when nothing settles the question; rounding it up is the failure being prevented |
| "I'll phrase the open question more elegantly" | If a search cannot find it, it is lost — there is no pool file |
| "Fixed the chapter, done" | The claim may live in `CLAUDE.md` or a mod repo too |
| "It already has a verify commit and barely changed since" | Every changed line is unverified, and a minor update voids the rest without touching the text |
