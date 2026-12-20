# Core Keeper Modding — Build & Publish

Shared build/publish tooling for every Core Keeper mod under this directory.
Project-wide conventions live in `CLAUDE.md`.

**Start with [`docs/ck/toolchain.md`](docs/ck/toolchain.md)** if nothing builds yet. It carries what the
SDK requires of any setup — the exact Unity patch version, the build modules,
the one-time wizard steps, the Editor's project lock, and the meta-file change
without which a fresh clone does not compile on macOS — followed by the
reasoning behind the arrangement described here. This file is the concrete form:
script names, variables, commands.

**Looking for how the game works rather than how to build for it?** [`docs/ck/index.md`](docs/ck/index.md)
opens a reference handbook on Core Keeper modding itself — the load-time
sandbox, Harmony and ECS patching, the object database, UI and prefabs, world
mechanics, multiplayer, localisation, save formats, troubleshooting and reverse
engineering. It routes by symptom and by task, so you rarely need to know which
chapter you want beforehand.

## Build & install

All mods build through one shared copy of the build scripts in
`core_keeper/utils/` — `build.sh`, `link.sh`, `install-macos.sh`, `upload.sh`,
`uninstall-macos.sh`. The scripts are mod-agnostic: each mod supplies its
identity through `export`s in its own `.envrc` (`MOD_NAME`, `MOD_NAME_ID`,
`MOD_SUMMARY`, `FAKE_MOD_ID`, `MOD_INSTALL_PATH`, `CK_MODIO_TYPE`). The scripts
read everything from the environment and never `source` anything themselves;
they guard with `set -euo pipefail` + `: "${VAR:?…}"`, so a missing variable
aborts with a clear message.

### `.envrc` inheritance chain (parent → mod)

The machine-level shared values — `UNITY_BIN`, `SDK_PATH`, the
`CK_GAME_VERSION` default, `MODIO_DEPS_MAP`, `LOC_TABLE`, and the `ilspycmd`
PATH entry — live **once** in a gitignored `core_keeper/.envrc` (template:
the tracked `core_keeper/.envrc.example`, allowlisted via `!/.envrc.example`).
Each mod's `.envrc` inherits them and adds only its identity:

```bash
# top of every mod's .envrc
if command -v source_up_if_exists >/dev/null 2>&1; then
    source_up_if_exists          # direnv: walk up to core_keeper/.envrc
elif [ -f ../.envrc ]; then
    source ../.envrc             # manual `source .envrc` fallback
fi
```

Both load paths work: under **direnv** (hooked in the shell) `cd <mod>` loads
the mod `.envrc`, whose `source_up_if_exists` pulls in `core_keeper/.envrc` —
no manual `source` needed (`cd <mod> && ../utils/build.sh`). Without direnv,
the documented `source .envrc && ../utils/build.sh` still works via the
`source ../.envrc` fallback. Paths in `core_keeper/.envrc` must be **absolute**
— `source_up` sources it without changing `$PWD` (which stays the mod dir).
`CK_GAME_VERSION` is kept as one canonical list in `core_keeper/.envrc`, and
mods inherit it. The exception is a mod that cannot run on every build listed
there — a release that dropped support for an older game version: its own
`.envrc` exports a shorter list after the inherit block, which wins, and its
`.envrc.example` says why. Keep the parent list itself in sync as new builds
ship. Each new/edited `.envrc` needs one `direnv allow`.

To build a mod, run `../utils/build.sh` from the mod repo root (with direnv
the env is already loaded; otherwise `source .envrc` first):

```bash
cd <mod-name>
source .envrc        # only needed without direnv; direnv auto-loads on cd
../utils/build.sh
```

When building from a **git worktree** (`REPO_ROOT/.worktrees/<branch>`, two
levels below the mod root), the shared scripts are reached via
`../../../utils/build.sh` (three levels up: `<branch>` → `.worktrees` →
`<mod>` → `core_keeper/utils`), not the normal mod-root `../utils/build.sh`.
The environment needs the same three-level correction and gives no warning
when it's missing: the mod `.envrc`'s manual-source fallback only tries
`../.envrc`, which from a worktree resolves to `<mod>/.worktrees/.envrc` and
doesn't exist, so every machine-level variable (`LOC_TABLE`,
`CK_GAME_VERSION`, `MODIO_DEPS_MAP`, …) stays unset while the mod's own
identity variables still load fine. Source the parent directly first, then
the mod's own `.envrc`: `source ../../../.envrc && source .envrc`. A missing
`LOC_TABLE` has already shipped a build whose localisation table came out
empty.

`build.sh` refreshes the SDK symlinks (`link.sh`), runs a Unity batchmode build
via `-executeMethod` (`<MOD_NAME>.Editor.CLIBuildHelper.Build`), asks the
installed game's own verifier whether it would load the result ([details](docs/build-environment.md#a-build-is-checked-against-the-games-sandbox); needs a
.NET SDK), then on macOS auto-runs `install-macos.sh` to place the fresh build
into the fake-ID locations so the loader picks it up on next launch. Each script
resolves the mod repo from its first argument, defaulting to `$PWD`.

Relative paths are fine — as that argument and as `.envrc` values alike.
`build.sh` and `upload.sh` export `MOD_CALLER_CWD="$PWD"`, and the Editor
helpers resolve every path-valued variable (`MOD_REPO_ROOT`,
`MOD_INSTALL_PATH`, `MODIO_DEPS_MAP`, `LOC_YAML`/`LOC_OUT`/`LOC_TABLE`)
against it — `EnvPaths`, at the bottom of `utils/CLIBuildHelper.cs`. That
anchor is needed because a variable survives the jump into Unity while the
working directory does not, and Unity's own is the SDK project rather than
the directory you called from: `upload.sh .` used to fail two minutes in
with `No CHANGELOG.md at ./CHANGELOG.md`, naming a file that is plainly
there. `link.sh` resolves its argument itself instead, because a symlink's
target is read relative to the link and must therefore be absolute.

To publish a mod to mod.io, `source` its `.envrc` and run `../utils/upload.sh`
from the mod repo root. The script refreshes the SDK symlinks and runs a Unity
batchmode build via `<MOD_NAME>.Editor.CLIPublishHelper.PublishVerified`, which builds
the mod and drives the mod.io plugin to create/update the mod profile and upload
a new modfile. `upload.sh --dry-run` builds and validates without any writing
mod.io call.

Two narrower modes avoid cutting a release for something that is not one —
each scoped to what its target belongs to. `--profile-only` updates the mod
*profile* (description, name, summary, logo, tags, dependencies): no build, no
modfile, no version change. `--changelog-only` corrects the *published
release's* changelog text in place, because mod.io stores a changelog on the
modfile rather than the profile, so the other mode cannot reach it; it refuses
unless the live modfile's version matches `CHANGELOG.md`'s topmost entry.
Details and the reason `--changelog-only` is the one path that calls mod.io's
REST API directly: `docs/publishing.md`.

The same `upload.sh` run also publishes to the **Steam Workshop**, against
that same build output — skippable with `--no-steam`, or run alone with
`--steam-only`, which then builds the checkout itself and checks the result
against mod.io before sending it. A Steam failure never undoes a mod.io
release that has already gone out, and `--changelog-only`/`--profile-only`
skip Steam entirely, since neither has a Steam-side equivalent yet. It needs a
one-time per-SDK-clone setup step, below; everything else — the two flags,
where the description and preview come from, dependency resolution — is
`docs/publishing.md`.

A mod that has been on mod.io for a while arrives on the Workshop with a change
history one entry long. `utils/steam_backfill.py` mirrors the rest of it —
one entry per published version, oldest first, each with that version's own
build downloaded from mod.io and its own notes from `CHANGELOG.md`. It sends
nothing without `--execute`, keeps its progress on the Workshop item itself
rather than in a local file, and is written up in `docs/publishing.md`.

A new mod.io profile is created **hidden**; review it on the website and
switch it to visible manually. The real mod ID is stored in the SDK-native
`<mod-name>/unity/<MOD_NAME>/Editor/<MOD_NAME>_modio.asset` — versioned in
git, so re-runs reuse the profile instead of creating a second one.

`utils/uninstall-macos.sh` is the counterpart to `install-macos.sh`: it
removes a fake-ID local dev install from the CrossOver bottle.

### Steam Workshop setup

A fresh SDK clone has no native Steam library: the SDK ships the managed
Facepunch assemblies and a Windows `steam_api64.dll`, but no macOS
`libsteam_api.dylib`, so Steam publishing fails until one is supplied. Run
this **once per SDK clone**, from any mod directory (its `.envrc` already
exports `SDK_PATH`):

```bash
../utils/fetch_steam_lib.sh
```

It downloads Valve's redistributable at the one version this SDK's bundled
Steamworks interfaces actually match, verifies its checksum and exported
symbol, and installs it with import settings enabled for the macOS Editor
and macOS Standalone builds only (see the comment in the script for why the
latter is not a full guarantee against shipping inside a mod).
**Restart the Unity Editor afterward** — native plugins load at startup, so
dropping the file in while Unity is running changes nothing. The platform-level
reasoning (why a newer redistributable does not work, how the matching version
was identified) is [`docs/ck/steam-workshop.md`](docs/ck/steam-workshop.md).

### The Discord forum post

A mod with a forum thread carries a `discord-post.md` beside its
`modio-description.md` — the text for that thread in the Core Keeper Discord's
`#available-mods` channel. The two are written separately on purpose: mod.io is
a store page, the forum post is a message in a conversation, and only one of
them has a 2000-character ceiling.

`utils/discord_post.py` renders it. The post's text on stdout, the title, tags
and length on stderr, so `python3 ../utils/discord_post.py | pbcopy` copies
exactly what gets pasted:

```
python3 ../utils/discord_post.py            # from the mod repo root
python3 ../utils/discord_post.py --check    # validate only, no post on stdout
```

`utils/discord_post.py --json` emits the same thing as data — title, body,
tags, absolute attachment paths, clip URLs and the thread URL — which is what
the `ck-discord-post` skill consumes to fill the form in the browser. The
skill never submits: it fills the form and hands back.

`--update` renders a version comment from the topmost `CHANGELOG.md` entry
instead of the post, for a mod whose thread already exists.

The opening post ends in its platform lines — mod.io, Steam Workshop, and the
source repository. The Steam line is there when the mod has a Workshop item and
absent when it has not, read from the same
`unity/<MOD_NAME>/<MOD_NAME>_Steam.asset` a publish writes its id into, so
there is nothing to configure and nothing to remember after a first Steam
publish. Each link is wrapped in `<…>`: Discord builds a preview card for a
bare one, and neither platform's card is worth the space it takes after the
images.

A version comment carries none of them. Not one of those three links ever
changes, so the thread's opening post is where they belong; repeating them
under every release is noise in a channel people read.

Two more variables live beside `CK_DISCORD_TAGS`, both in `.envrc` and
`.envrc.example`:

* **`CK_DISCORD_THREAD`** — the mod's thread URL. Empty means no thread yet,
  so a new post is created; set means a release is announced as a comment.
* **`CK_DISCORD_MEDIA`** — the images and clips beyond the logo, pipe-
  separated and in order. A relative path becomes an attachment, an `http(s)`
  URL becomes its own follow-up message — the only route for a clip past
  Discord's upload ceiling. **The logo is always attached first**, so empty
  here simply means "logo only", which is the honest answer for a mod whose
  function has nothing to show. That is the opposite of `CK_DISCORD_TAGS`,
  where empty is an omission the renderer refuses.

The forum's own tag vocabulary lives in `utils/ck-discord-tags.json` rather
than in the code, because it belongs to a channel somebody else administers.
Its `verified` field is the day the list was last confirmed against the live
channel, whether or not it changed; the skill skips its reconciliation step
when that day is today, so announcing several mods in one sitting checks once
instead of once per mod. A test asserts the date parses and is not in the
future — a malformed value would only waste the check, but a future one would
skip it forever and let the list go stale unnoticed.

`upload.sh` prints the right text for the mod's situation after a release: the
full announcement while `CK_DISCORD_THREAD` is empty, the version comment once
it is set. Before that distinction existed it always printed the announcement,
which invited pasting a mod's whole introduction into its own thread a second
time.

Three things are generated rather than written by hand:

* **The compatibility line**, from `CK_GAME_VERSION`. The channel asks for it
  in one of the first lines, and a new game build invalidates it in every mod
  at once. It collapses to `1.2.x` only when that claim checks out against
  `utils/ck-game-versions.json`, the list of builds that shipped; otherwise it
  prints the exact span, or for a single build its update and the tested build.
* **The download and source links**, from `MOD_NAME_ID`. Both are bracketed so
  neither adds an embed. The mod.io link used to be left bare on purpose, to
  buy the post one preview card — but mod.io serves its own corporate card
  there ("Cross Platform Mod Support for Games"), which says nothing about the
  mod, so both links are bracketed now.
* **The paragraph flow**. Discord does not rewrap, so the source file's hard
  line breaks are joined back into paragraphs. A heading keeps its own line and
  a wrapped list item stays one item; `##` passes through, because Discord
  renders it as a heading and that reads differently from the bold runs the
  prose itself uses.

The forum tags live in `CK_DISCORD_TAGS` (pipe-separated, because
`Misc / Other` contains spaces), in `.envrc.example` as well as `.envrc` so
they survive a clone. `new_mod.py` scaffolds the variable empty: a new mod has
no thread yet, and the renderer refuses to run until it is filled in.

Over-long posts abort rather than being trimmed. `upload.sh` runs `--check`
before Unity starts, where a problem is visible instead of buried in the
batchmode log, and prints the rendered post after a successful publish — the
release is the moment the thread goes stale. Neither blocks the release.

`utils/refresh_game_versions.py` compares `ck-game-versions.json` against
Steam's update feed and mod.io's version tags and reports; it never writes.
Both feeds miss builds the other has, and both are built from hand-typed
titles that contain errors, so the file stays curated by hand.

### Shared editor helpers and localisation tooling

The CLI editor helpers (`CLIBuildHelper`, `CLIPublishHelper`) and the
`LocalizationGenerator` live in `core_keeper/utils/` (namespace
`CoreKeeperModUtils`) and are symlinked into a mod's `unity/<Mod>/Editor/` by
`link.sh`. They are the **unconditional** build/publish path for every mod:
`build.sh` / `upload.sh` always invoke `-executeMethod
CoreKeeperModUtils.CLIBuildHelper.Build` / `...CLIPublishHelper.PublishVerified`.

**Every mod uses the shared helpers.** ItemChecklist was the pilot;
`faster-talents` and `disable-durability` were migrated; `caveling-divining-rod`
(added later) was set up on the pattern from the start. No mod keeps per-mod
`<Mod>.Editor.CLI*Helper` sources. Once the last opt-in mod had migrated the
former flag `USE_SHARED_EDITOR_HELPERS` was removed entirely (its per-mod
fallback path pointed at sources that no longer exist) — the helpers are now
unconditional. Each mod's `.envrc` sets `MOD_REPO_ROOT="$PWD"` (the shared
`CLIPublishHelper` reads it for the CHANGELOG lookup). Every mod except
`simple-crafting-pool-extender` is localised and also sets `LOC_YAML` /
`LOC_OUT` / `LOC_TABLE`; that one ships no `localization.yaml`, so the loc
generator is a no-op for it.

Also in `utils/`:
- **`ck-language-addresses.json`** — the CK language address→ISO table (13
  runtime languages), captured once via a runtime dump because
  `LanguageDataBlock`s are runtime-only and are not enumerable through the SDK
  editor API at build time. Required by `LocalizationGenerator`.
- **`LocalizationGenerator.cs`** — reads a mod's
  `localization/localization.yaml` and templates raw `.asset` YAML for each
  language (Option II: raw asset templating). Used by every localised mod (all
  but `simple-crafting-pool-extender`); ItemChecklist was the pilot.
- **`video_frames.py`** — `probe`, `sheet` and `frame` over a screen recording
  (`uv run utils/video_frames.py sheet "<recording>.mov" --fps 2`): a contact
  sheet of tiles, or one frame, each labelled with its time into the video and,
  when the file name carries the start time (the macOS `Bildschirmaufnahme …` /
  `Screen Recording …` form), a wall-clock time good to about a second, for
  matching against screenshot names or another recording. A tile shows what
  was on screen at its label's time even across the long gaps of these
  variable-frame-rate files. Needs `ffmpeg`; labels are drawn with Pillow
  because the Homebrew build has no `drawtext`. Output goes to
  `$TMPDIR/video-frames/<name>/` — `--out` is the one way it lands elsewhere —
  and sheets are named by window, rate and crop, so an overview and a zoom
  coexist.
- **`world_file.py`** — reads the objects that stand in a world, with their
  positions, out of a `worlds/<n>.world.gzip`; read-only, and without what lies in
  chests and inventories. `uv run utils/world_file.py <file>` counts them per
  object; object names or ids after the file narrow that down, and `--positions`
  prints one line each with amount, variation, x, z and the label a player gave.
  Exact, unlike a byte scan, because it computes the layout of every chunk the way
  the game does on load, and it checks that layout against the file. After a game
  update it may therefore stop: at a type hash missing from its table, or at a
  type whose size changed. How to add one is written above `SAVED_TYPES`. A
  flipped bit in a value goes unnoticed, since the format has no checksum. Object
  names come from the decompile; without one only ids are printed. The format is [`docs/ck/savegame-formats.md`](docs/ck/savegame-formats.md).

`core_keeper/` is itself a git repo, but its `.gitignore` is an allowlist: it
tracks only the shared, machine-agnostic files — `utils/`, the docs
(`CLAUDE.md`, `README.md`, the notes under `docs/`), the tooling config
(`.tool-versions`, `.envrc.example`, `.csharpierrc`, `.csharpierignore`,
`.pre-commit-config.yaml`, `.config/dotnet-tools.json`) and `.claude/skills`.
The mod repos and the SDK clone are independent repos and are deliberately
ignored so they are not embedded. The real `core_keeper/.envrc` (machine
paths) is gitignored; only its `.envrc.example` template is tracked.

## Formatting gate

Every repo here — each mod repo and `core_keeper` itself — runs a
formatting gate as a `pre-commit` **and** `pre-push` hook. It **checks and
blocks**; it never rewrites files behind your back. C# goes through
**CSharpier**, pinned per repo in `.config/dotnet-tools.json` with
`printWidth: 160` in `.csharpierrc`; in `core_keeper` the Python in `utils/`
additionally goes through **`ruff format`**.

`utils/new_mod.py` emits the gate files as part of its scaffold
(`.csharpierrc`, `.csharpierignore`, `.pre-commit-config.yaml`,
`.config/dotnet-tools.json`), so a freshly created mod repo already carries a
working gate — only the one-time tool setup below is still needed.

**`.csharpierignore` is required in every mod repo, not decoration.** CSharpier
searches upward for an ignore file and does not stop at a git boundary, so a mod
without its own inherits `core_keeper`'s allowlist — under which every source in
the mod falls outside `!/utils/` and is skipped. Measured in a git repo holding
one misformatted file: `Checked 0 files` without a local ignore file, `Checked 1
files` with one. The hook passes either way, so a missing file leaves a gate that
looks healthy and checks nothing. It happened once already, to the mod that was
scaffolded before the generator emitted it.

A fresh clone needs two one-time commands:

```bash
dotnet tool restore                                          # pinned CSharpier
pre-commit install --hook-type pre-commit --hook-type pre-push
```

When a commit is rejected, format and retry — the hook tells you which files
it rejected:

```bash
dotnet csharpier format .        # C#
uvx ruff format .                # Python (core_keeper only)
git add -u && git commit …
```

Both formatters are scoped to the repo they run in. In `core_keeper` that
needs care, because the SDK clone and every mod repo sit inside it as
separate repos: `.csharpierignore` mirrors the `.gitignore` allowlist shape
(`/*` plus `!/utils/`) so a full-tree run cannot reach foreign sources. `ruff`
needs no equivalent, as it honours `.gitignore` itself.

## Documentation link gate

`utils/check_docs_links.py` runs at `pre-commit` and `pre-push` whenever a
`.md` file is staged, and blocks on a relative link that does not resolve, an
`#anchor` with no matching heading, two headings in one file that produce the
same anchor, an unbalanced code fence, or a `docs/ck/` chapter that
`index.md` does not link — the index carries the chapter list, so a new
chapter cannot be added and left unreachable.

A broken anchor is the quietest defect documentation has: the file still
renders and the link is still blue, it just lands nowhere. It happens whenever
a heading is reworded — which is why `docs/ck/` carries the rule that headings
are never renamed, and why that rule is now enforced rather than merely
written down.

One rule steps aside for `CHANGELOG.md`: the duplicate-anchor check. Keep a
Changelog repeats `### Added` / `### Fixed` once per release, so the
repetition there is the format rather than a defect, and nothing links into a
changelog by anchor. Every other check still applies to it.

Scope comes from `git ls-files`, not from a directory walk, for the same
reason `.csharpierignore` is an allowlist: the SDK clone and every mod repo sit
inside this one as separate repositories.

```bash
uv run utils/check_docs_links.py     # prints the file and link count when clean
uv run utils/check_docs_links.py <mod>   # or any repo: it takes a root
```

**Every mod repo runs it too**, on the same two stages. They carry no copy of
the checker — their hook invokes this repo's over their own root
(`uv run --frozen --project .. ../utils/check_docs_links.py .`), the way their
builds already reach for `../utils/build.sh`. `utils/new_mod.py` scaffolds
that hook, so a new mod repo has the gate from its first commit.

## Documentation wrapping gate

`utils/check_docs_wrapping.py` runs beside the link gate and blocks on a
paragraph whose line breaks no longer fit it — the residue of editing prose by
pattern, which lengthens a line without rewrapping what it sits in. One
substitution left a 142-column line in a file wrapped at 80.

```bash
uv run utils/check_docs_wrapping.py           # report
uv run utils/check_docs_wrapping.py --fix     # rewrap what it reported
```

Two decisions are worth knowing before trusting it. **It measures each file
against the width that file already uses**, taken from its own median rather
than a fixed number — two handbook chapters are written at ~88 columns and the
rest at 80, and imposing one width would rewrite hundreds of untouched lines.
**And a short line is only a defect when a better break was available**: a long
code span or link cannot be split. A first version compared everything against
a flat 80 and reported 763 findings, essentially none of them real.

`docs/specs/` is excluded: a design spec records what was decided at a point in
time, and reformatting one rewrites history for no reader's benefit.

## Citation drift check

`utils/check_citation_drift.py` records what every `` `Assembly:NNNN` ``
citation in `docs/ck/` cites — the *text* of that source line, not just its
number — into a tracked snapshot, `utils/ck-citation-snapshot.json`. After a
Core Keeper update, re-running it reports every citation whose line now reads
differently, so a drift check is a comparison instead of a re-read of the
whole handbook. It does not judge whether a statement is true, only whether
the ground under it moved.

```bash
uv run utils/check_citation_drift.py                                  # compare against it
uv run utils/check_citation_drift.py --capture --game-version <build> # record a new one
```

`<build>` is the one the decompile checkout names in its `README.md`. A capture
that says otherwise is refused; where the checkout names none, the capture says
that the version is unchecked. A run that finds no citation at all is refused
too. Both modes read the handbook of the checkout the script is in, whatever the
working directory, and name it.

A capture lists the records it overwrites, drops or adds. A citation that does
not resolve at the moment keeps the record it had, with the build that text was
read from under `carried_over`, and the next comparison still reports the
citation.

After a game update, `utils/relocate_citations.py --apply` renumbers the
citations written as a bare line, in the handbook and in the snapshot. Until the
next capture the snapshot has the numbers they were captured under in
`relocated_from`.

For a snapshot a rebase left conflicted, take either side from git and capture
again, so that the run can list what changes. Capturing straight over the
conflict compares nothing, and is refused while a citation does not resolve.

Neither mode is wired into `pre-commit`: capturing is a deliberate act after
verifying a citation, not something a routine commit should trigger. Run the
comparison after a game update and before trusting `docs/ck/` again.

## Chapter verification status

`uv run utils/verify_status.py` lists every `docs/ck/` chapter as verified,
partial, hotfix-pending or unverified. It reads each chapter's newest
`docs(ck): verify <chapter> against <build>` commit, counts the words changed
since (uncommitted ones too), and compares that build with the decompile
checkout's. It reports on the checkout the script is in, whatever the working
directory, and names it. The rule it applies, and why a minor update voids a verdict while a
hotfix does not, is the `ck-verify-chapter` skill's.

## Mod source lookup

`uv run utils/mod_source.py <name>` resolves a mod's internal name, mod.io
title, or slug to where its source lives — this workspace's own repos, the
mod.io cache, or a mirrored mod.io catalogue for a mod that isn't installed
locally; see [Reverse engineering](docs/ck/reverse-engineering.md#every-installed-mod-is-readable-source).

## Python tooling and its tests

The shared scripts in `utils/` are a **uv project**: `pyproject.toml` plus
`uv.lock` pin what they import, so run them through `uv`:

```bash
uv run utils/pixaki_to_glyphs.py --pixaki … --sheet … --kerning …
uv run pytest utils/tests -q
```

Pillow is pinned to an exact version on purpose. Some of these scripts write
binary assets that ship inside a mod, and those are checked by regenerating
them and comparing bytes — PNG output is encoder-dependent, so an unpinned
Pillow would make "the source changed" indistinguishable from "my encoder
differs". `utils/tests/test_shipped_artifacts.py` fails if the running Pillow
is not the pinned one, which also catches the likelier accident: running the
suite outside the project environment.

`pre-commit` runs the suite for you on any change under `utils/` (or to the
manifest), at both the commit and the push stage. One repo reaches back the
other way: `complete-tiny-font` owns the three generated font artifacts whose
consistency that suite checks, and the parent's hook cannot see a commit made
in a mod repo, so that mod carries a hook running this suite when those files
change — and printing why it did nothing when the parent isn't beside it.
