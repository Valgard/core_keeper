# mod.io Publishing — this repository's pipeline

How every Core Keeper mod here is published, and what the tooling does on top
of the platform.

**How mod.io itself behaves** — profile versus modfile, which manifest field
becomes which tag, why unknown tag values vanish, why a changelog cannot be
edited — is in [`docs/ck/publishing.md`](ck/publishing.md). This file assumes that and describes
only what is specific to this repository.

Publishing runs through the SDK's own mod.io plugin (`ModIOUnity`), not a
REST client — `utils/upload.sh` invokes a per-mod Editor class
`CLIPublishHelper` (sibling of `CLIBuildHelper`) via `-executeMethod`. One
narrow exception calls the REST API directly, because the plugin has no
equivalent: `--changelog-only`, below.

### Three modes

A full run builds the mod, uploads a modfile and syncs everything. Two narrower
modes exist because not every correction deserves a release, and each is scoped
to what its target actually is:

| Mode | Touches | Leaves alone |
|---|---|---|
| *(default)* | build + new modfile + profile + tags + dependencies | — |
| `--profile-only` | description, name, summary, logo, tags, dependencies | the build and the modfile — no version change |
| `--changelog-only` | the published modfile's changelog text | everything else — same modfile id, same version |

`--dry-run` combines with all three: it does everything except the writing calls
and logs what it would have sent. `--profile-only` and `--changelog-only` are
mutually exclusive and refuse to run together.

The split follows the platform's own layers: description and tags sit on the
profile, a changelog sits on the modfile. That is why `--profile-only` cannot
reach a release note, and why a wrong one used to stay wrong until the next
version.

`--changelog-only` therefore does what the plugin cannot — the plugin can only
create modfiles, never edit one. This mode reads the active modfile with the
public game key, then `PUT`s the new text with the plugin's own OAuth token,
pulled out of the internal `ModIO.Implementation.UserData` by reflection (editor
code, outside the Roslyn sandbox that forbids reflection in a mod's runtime
sources; the token is never logged or written to disk).

**It refuses unless the live modfile's version equals `CHANGELOG.md`'s topmost
entry.** Without that guard, a repo already sitting on an unreleased entry would
paste those notes onto the previous release. It also exits early when the text
already matches, so re-running costs nothing. Use it to correct a shipped
changelog; use a real release for anything that changes what the mod does.

- **One-time login:** open the Pugstorm Mod SDK window, use the "Log in" tab
  (email + security code). Batchmode publishes authenticate from the persisted
  session.
- **Version + changelog:** taken from the mod's `CHANGELOG.md` — the topmost
  `## [x.y.z]` entry is the published version, its body the modfile changelog.
  That is this repository's convention for a value the mod itself does not
  carry.
- **Async batchmode:** because the plugin's calls are asynchronous, `upload.sh`
  invokes Unity **without `-quit`** and `CLIPublishHelper` calls
  `EditorApplication.Exit` itself; a `timeout` guards a hung run.
- **The SDK window must not open during a publish, so the helper unhooks it.**
  The SDK queues its window for the first editor tick of every session
  (`[InitializeOnLoadMethod]` → `EditorApplication.delayCall += OpenWindow`). In
  batchmode that tick first comes while the helper waits on mod.io after the
  build. The window then initialises mod.io (and Steam, when `AutoInitialize` is
  set), cannot be shown, and its `OnDestroy` calls `ModIOUnity.Shutdown`. On
  2026-09-27 that cost three publishes with `[mod.io] HTTP ERROR [0 0]` on
  `EditModProfile` (a request with no response), and with the native Steam
  client running a fourth that crashed Unity (`pipes.cpp … Fatal assert`).
  `--profile-only` escaped it because it does not build, so its calls finished
  before the tick. `CLIPublishHelper` now removes the queued call first thing,
  in `Run`, which both entry points (`PublishVerified` and `PublishSteamOnlyVerified`) go
  through; the same run then went through.
- **A build without its DOTS codegen is refused before the upload.** A publish
  builds in its own Unity session, so `upload.sh` touches the mod's sources
  first and `CLIPublishHelper` checks the build for its `*.g.cs` before the
  first mod.io call — see [the build environment](build-environment.md#a-mod-with-dots-systems-must-recompile-on-every-build).
- **A build the game would refuse is not uploaded.** `CLIPublishHelper` has the
  installed game judge it before the first mod.io call, and stops as well when that
  cannot be done — see [the build environment](build-environment.md#a-build-is-checked-against-the-games-sandbox).
  Both entry points carry the check in their names (`PublishVerified`), because of
  the stale editor assembly in the gotcha below: an old compiled copy of the helper
  would publish without the check and say nothing, and has no method of that name.
- **An identical build uploads without creating a modfile.** Publishing a build
  byte-identical to the live modfile reports `Uploaded` and leaves the file list
  unchanged. So a repeat publish of an unchanged version does not duplicate the
  release, and "Uploaded" alone does not prove a new modfile exists. Check the
  files endpoint.

### Publishing to the Steam Workshop

`utils/upload.sh` publishes to two destinations from one command. mod.io runs as
described above; Steam publishing — `utils/steam_bundle.py` assembling a publish
bundle, handed as JSON to the `utils/ck-workshop` .NET tool, which makes the
Steamworks calls — runs afterward, against that same build output
(`--steam-only` makes a build of its own, below). How the Workshop itself
behaves as a platform (one item rather than a profile/modfile split, its tag
groups, the preview size limit, the macOS native-library gap) is [`docs/ck/steam-workshop.md`](ck/steam-workshop.md);
this section covers only what this repository's pipeline does with it.

**The Workshop item's id lives in `unity/<MOD_NAME>/<MOD_NAME>_Steam.asset`,
and that asset must be in the repository.** `utils/steam_identity.py` reads and
writes it by path, the same way `CLIPublishHelper` reads the mod.io id from
`<MOD_NAME>_modio.asset`. Losing it is the expensive failure: a `git clean` or a
fresh checkout drops the id silently, the next publish sees none, treats the mod
as never published, and creates a **second** Workshop item with no way to tell
it apart from the first.

`utils/new_mod.py` therefore scaffolds it, carrying `fileId: 0` exactly as the
mod.io asset carries `modId: 0` — so a new mod repo has the file from its first
commit and a publish only fills a field in. It was not always so, and the
difference is worth keeping in mind when reading an older repo's history: for
the mods published to Steam before that, the publish created the file, which
made it easy to leave untracked afterwards. What a publish still creates is the
`.meta` beside it, and only when absent — an existing GUID is Unity's, and
something may already reference it.

**Committing the id assumes a real publish, and a rehearsal is the exception.**
An item created to try something out — a throwaway the author intends to
delete — writes its id into the same asset, and committing that would aim every
later publish at an item about to stop existing. Which is the hazard above
approached from the other side: the asset is the authority on which item this
mod *is*, so it must not name one that is not meant to survive. Restore the
`fileId: 0` the scaffold put there, rather than deleting the file. So an id
appearing in `git diff` on this asset is not by itself something to commit — the
question is which kind of item produced it.

**The publish fills that asset in, not just its id — and clears one field.**
`modOwner` and `tags` are read by the SDK window alone, and a publish is the
moment their current values are known — so the window finds a usable asset
instead of a half-filled one. `modOwner` comes back from `ck-workshop`, since it
needs a live Steam session; the tags are already in the publish bundle. Each is
written only when its value is known, so a run that cannot determine one leaves
what is there rather than blanking it.

`selectedPath` is written empty, on every publish. The window uploads from that
folder with its own Steam button, and this pipeline has no folder that outlives
a run: what a publish used to record there was the folder it had just uploaded
— a temporary cache directory macOS clears at reboot, or, from the old
`--steam-only`, the shared `MOD_INSTALL_PATH` folder (below). Either one only
committed a throwaway machine path into a tracked file, and the second aimed the
window at the folder of an incident. The accepted cost: the window's Steam
upload button stays disabled for these mods.

Two consequences worth knowing. `modOwner` is the author's SteamID64, and the
asset sits in the folder ModBuilder collects the mod from — but its *contents*
do not reach a player build, because the type is declared in an Editor-only
assembly. Measured across four built bundles; what does ship is the asset's
path, through the plaintext `.assetbundle.manifest`. The mechanism is [`docs/ck/steam-workshop.md`](ck/steam-workshop.md),
and it is reported upstream as [#14](https://github.com/Pugstorm/CoreKeeperModSDK/issues/14). And `modName` is *not* written on later
publishes: it is the window's lookup key, it goes stale by design ([#11](https://github.com/Pugstorm/CoreKeeperModSDK/issues/11)), and
overwriting it every time would fight the window over a value this pipeline has
no better answer for.

**A run killed by a signal leaves that id in a file rather than losing it.**
The step that writes a newly created id into the asset runs after
`ck-workshop` returns, so a signal aimed at `upload.sh` itself — `kill`, a
closed terminal, an outer `timeout` wrapper — can end the run in the window
between Steam creating the item and its id reaching disk, which is the same
duplicate-item hazard as above with no untracked file to blame. The tool's
output therefore goes to its own `mktemp` file *outside* the scratch
directory the EXIT trap removes: a killed run leaves a
`ck-workshop-<MOD_NAME>-result.*` behind in `$TMPDIR`, holding the id if the
kill came after the tool had reported one. A run that gets far enough to
persist removes its own file, and no run can overwrite another's.

**A terminal Ctrl-C is not one of those kills.** It signals the whole
foreground process group, but `timeout` has put itself and the tool into a
group of their own (`setpgid`), so neither receives it — only the `tee` in the
pipeline dies, and the script keeps waiting and reaches the persist step. The
same holds when `timeout` fires. What ends a run early is a signal aimed at
`upload.sh` itself, which is the case the result file above exists for.

The surprising part of a Ctrl-C is therefore not that it loses anything: it is
that **the upload keeps going**. The terminal falls silent because `tee` died,
while the tool runs on for up to its full ten minutes. The output is streamed
through `tee` for an unrelated reason — so the line naming a newly created item
appears the moment `CreateItem` succeeds, rather than whenever the tool
eventually returns.

**Copy such an id into `<Mod>_Steam.asset` only while that asset still has
none.** The asset is the authority; the file is one run's notes. Publish the
mod again before recovering the id and that run creates a *second* item and
writes its id into the asset — after which the leftover file names the orphan
while looking exactly like a recovery file, and copying it in would aim every
later publish at the orphan instead of the live item. Two harmless variants
exist and are safe to delete: an empty file, from a kill that landed before
the tool wrote anything, and several files for one mod, from being killed
twice with nothing to order them by.

**Two flags select which destinations run, and they contradict each other.**
`--no-steam` publishes to mod.io only; `--steam-only` skips mod.io and
publishes to Steam alone. `upload.sh` refuses to run with both set.

**`--steam-only` builds what it publishes.** It runs the publish build of the
checkout named on the command line (default: the current directory) —
`CLIPublishHelper.PublishSteamOnlyVerified`: the same build step, then a read of what
mod.io holds, and no mod.io write of any kind — and uploads exactly that folder.
That is an entry point of its own rather than a mode of the other one, because of
the stale editor assembly in the gotcha below: a copy compiled before it existed
lacks the method, so the run fails closed with nothing sent instead of falling
through to a mod.io release. It never publishes from `MOD_INSTALL_PATH`, and
reads the variable only to refuse an override inside it. That folder holds
whatever `build.sh` made last, from any checkout or worktree, and it used to be
what this mode shipped: on 2026-10-11 it put an unreleased build of Mod Settings
Menu on the Workshop labelled 1.2.2, and Steam players got `CompileFailed` for
eleven days. The version label and the content came from two unrelated places,
and nothing tied them together.

Three kinds of refusal now do, all with exit 1 and all before anything is sent:

- **The checkout**, before Unity starts: uncommitted changes under `unity/` or
  `localization/` or to `CHANGELOG.md` — untracked files included, because
  ModBuilder collects a mod's files by folder — or notes under
  `## [Unreleased]`. Either way the build would not be the release its version
  names. A passing checkout prints the commit it builds from.
- **The version against mod.io**, for a mod that has a mod.io id: the topmost
  `CHANGELOG.md` version must be the one mod.io serves now. Absent from mod.io,
  the mod would run ahead of it on Steam; present but not served, the checkout
  is behind — or an older modfile was made live again. A mod.io that cannot be
  read is a refusal as well, never "not on mod.io" — that is decided from the
  repository alone, by a missing or zero `modId` in `<Mod>_modio.asset`. So the
  id the Unity run read is held against that asset on disk, and any difference
  is refused: Unity reports `modId` 0 for an asset it did not load as readily as
  for one that does not exist, and a link left pointing at another worktree
  reports that checkout's id.
- **The content against mod.io**: the folder's byte total must equal the
  `filesize_uncompressed` of the modfile mod.io serves for this version. That is
  only sound because [a mod build reproduces byte for byte](build-environment.md#a-mod-build-reproduces-byte-for-byte); the refusal names the
  two possible causes — a checkout that is not the released state, or a
  toolchain that changed since the release — and the override below as the
  repair. A Finder `.DS_Store` in the folder is refused by name before that, for
  every mod: it would be uploaded with the content and changes its size.

A mod with no mod.io id is published uncompared, and the run says so. For such
a mod a clean checkout at the wrong commit still goes through; the printed
commit is the only trace of what was built.

**`CK_STEAM_CONTENT` is the override, and it is held to the same comparison.**
Set from outside under `--steam-only`, it replaces the build with the folder it
names — the repair route for a release the current toolchain no longer rebuilds,
typically mod.io's own modfile for that version, downloaded and unpacked by
hand. The run announces it, still starts Unity (to read mod.io with the owner's
login, not to build), and accepts the folder only when the comparison above can
run and holds: the mod is on mod.io, this version is live there, the folder has
its size and no `.DS_Store` — opening the unpacked folder in Finder adds one —
and it does not lie inside `MOD_INSTALL_PATH`, which is never a source, whatever
its size. A mod not on mod.io has no override. The DOTS codegen
check is skipped on this path, and the run says why: it reads the assembly
compiled from the checkout, which says nothing about a downloaded folder. Whether
the game would load it is checked here too, by `upload.sh` itself. Any
other run ignores an inherited `CK_STEAM_CONTENT`, and says so; its Steam stage
uses only the folder the run built.

**A Steam preflight runs before mod.io, and a failure there skips Steam instead
of aborting the run.** `steam_bundle.check_prerequisites` validates the
repository-side inputs a Steam publish needs: `MOD_NAME`, a `CK_MODIO_TYPE` that
names at least one category, a `CK_GAME_VERSION` whose every value has three
numeric parts, the ModBuilderSettings `.asset`, `steam-description.txt`, a
`CHANGELOG.md` whose topmost `## [x.y.z]` entry parses, `Editor/logo.png`, a
recognizable `<Mod>_Steam.asset`, no id that the mod repo's `main` records and
this checkout lacks or records otherwise (below), and a Workshop id for every
dependency the `.asset` marks `required` — an unresolvable *optional* one only
warns.

It is not a check of everything the stage needs, and reading it as one is how a
gap goes unnoticed: `libsteam_api.dylib`, a working `dotnet` toolchain and a
signed-in Steam client are equally independent of the build and none of them is
checked here — they surface from `ck-workshop` or its MSBuild step instead. What
*is* left out on purpose is the built content folder: this run's own build
creates it, later, so at preflight time it genuinely cannot exist yet. It runs
first, not merely early, for the same reason the modfile upload
itself cannot: once that release goes out it cannot be undone, so a missing file
or an unresolved dependency has to surface while skipping still costs nothing.
On failure it prints why and continues into the mod.io release with the Steam
stage turned off — then ends the run with **exit 8**, so a caller reading only
the status still learns that Steam did not go out. That release is published and
is not retracted by the non-zero code; a code of its own rather than 1 is what
says so. `--steam-only` is the one case with no mod.io release for that skip to
protect, so there a failed preflight aborts the run instead — publishing nothing
while reporting success would be worse than the previous behaviour.

**Both identity assets are checked against the mod repo's `main`, and the two
gaps are refused at different depths.** Release tags commonly predate the commit
that records an id — the Workshop id is written by the first Steam publish,
after the release commit — so a checkout of a release can lack an id that `main`
already has, and a publish from it would not know. A checkout whose id differs
from `main`'s, both non-zero, is refused the same way: the publish would go to
that other item or profile — a rehearsal item a release tag still names, say.
Where the move to a new item is deliberate, record it on `main` first. Only a
definite id on `main` makes a gap; a checkout that has an id `main` lacks is a
first release not merged yet, and fine. A `main` that simply has no such file is
a definite "no id there": silent. Where `main` cannot be asked at all — no such
branch, git failing or timing out — nothing is refused, but the run prints a
warning per asset that the comparison was not made, and a `--steam-only` run
that then publishes "not on mod.io" repeats it as the last line of its output,
below Unity's log. Each refusal names the file and the `git checkout main -- …`
that brings it over; commit it before a `--steam-only` run, whose checkout
refusal counts the uncommitted asset.

- **A missing Workshop id** would make the publish create a second Workshop item
  beside the live one. It is part of the preflight above, so on the normal path
  it skips Steam with exit 8 and leaves the mod.io release alone, and under
  `--steam-only` it aborts.
- **A missing mod.io id** costs more, and on mod.io: on `modId` 0
  `CLIPublishHelper` takes the mod for a new one, calls `CreateModProfile`, and
  uploads the release to a second, hidden mod.io profile. Skipping Steam would
  not prevent that, so this gap — and a differing mod.io id, which would upload
  the release to another profile — stops the whole run with exit 1 before
  anything reaches mod.io, in every mode, `--dry-run` included, so that a dry run
  predicts the real one. Under `--steam-only` a missing id would merely make the
  mod look as if it were not on mod.io and skip every comparison with it, and it
  is refused there too.

**Steam runs second and can never fail the mod.io publish.** By the time it
starts, the mod.io release has already happened and cannot be undone, so a Steam
failure is reported — and reflected in the exit code — rather than treated as
fatal: aborting at that point would reverse nothing and only hide what had
already succeeded. The preflight above upholds that same invariant at its own,
earlier point in the run, exit code included; it uses a distinct one because
"Steam never started" and "Steam started and failed" are worth telling apart.

**After every upload, the Workshop item is compared with mod.io.** The item's
size is read before the submit and again after it — from the public Web API's
`file_size`, not through the Steam session, whose UGC query reported 0 for the
one folder-content item it was [measured](ck/steam-workshop.md#an-items-size-the-ugc-query-says-0-the-web-api-says-the-content-total) on. It is re-read for a bounded time,
because Steam is expected to report a new size only a while after the submit
(not measured for the size; the Web API's tag reads can lag), and held against
mod.io's `filesize_uncompressed` for the version just published. Which modfile
that is depends on the run: under `--steam-only` the one the check before the
upload used — the live one when it carries that version, else the newest upload
of it — and on the normal path the newest upload of the version, which is this
run's own, since mod.io's live pointer may still name an older upload of the
same version for a while (not measured). `upload.sh` tells the guard which run
it is with `CK_STEAM_ONLY=1`, and drops the variable when it comes in from
outside. A read of 0 is never taken as a size: no uploaded build is 0 bytes, so
it can only be a size Steam is not reporting yet. Every failed read prints its
cause — a network or certificate error, the `result` the Web API answered — so a
broken read does not pass for a slow Steam.

What is known of the item before the upload is one of three states: its size, a
new item (no Workshop id recorded yet), or unknown — the read failed, answered
0, or crashed, or its answer could not be parsed. A new item has no size from
before to recognise a lagging read by, so for it a wrong size is judged only
from the last read. For an unknown old size a wrong-looking size is never
concluded as 11, only as 12; an answer the run does not recognise counts as
unknown, never as a new item, which is the one state allowed to conclude 11
blind. The Web API is expected not to see an item that is still hidden
(**unverified**: no hidden item has been read), and a first publish creates its
item hidden — as is an existing item set to hidden by hand — so there every read
would fail and the run end in 12, which is an honest answer and no fault of the
release. The message says so for a new item and names the command that finishes
the check once the item is visible: `steam_guard.py steam-size <mod repo>`, with
`MOD_NAME` set, prints the size Steam reports. A different size ends the run in
**exit 11**; a comparison that could not be made — Steam unreadable, the item
still at its old size or at 0, mod.io's side of it unknown, or the mod.io id
Unity read not the one the checkout records — in **exit 12**. A mod not on
mod.io is not compared, and the run says so; a dry run sent nothing and compares
nothing.

What it shows is narrower than it looks. Equal size is the measure both
platforms already agree on — when the incident was found, Steam's `file_size`
equalled mod.io's `filesize_uncompressed` for every other mod here, while that
one's two sizes differed sixfold — so it is strong evidence of the same build,
not proof: two different builds can share a size. On the normal path both
destinations receive one folder, so a match shows delivery, that Steam holds
what mod.io holds, and nothing about whether that build was right; a wrong but
consistent build, one carrying a dev flag say, passes. Under `--steam-only` the
check against the incident's kind of error is the one before the upload; this
one confirms the delivery.

**The exit codes exist to keep outcomes apart that all leave the item live.**
Nothing can be undone at that point, so saying precisely what happened is the
only thing left:

| Code | Meaning |
|---|---|
| 7 | published, but an **optional** dependency did not attach |
| 8 | the mod.io release is done; Steam never started, its preflight failed |
| 9 | published, but a **required** dependency may be missing from the item |
| 11 | published, but the item's size differs from mod.io's modfile of this version |
| 12 | published, but the comparison with mod.io could not be made |

7 and 9 are the same API failure with different consequences: an optional
dependency that did not attach costs a subscriber a convenience, a required one
costs them a mod that does not run. 11 and 12 come from the comparison above,
and its precedence is `steam_guard.combine_exit`: a mismatch outranks 0, 7, 9
and 130 (a Ctrl-C that killed the `tee`, after which the upload ran on to its
end, so the comparison still runs), 12 outranks only 0, and every other Steam
code — a failure, or one not assigned yet — passes through untouched. Should
that merge itself fail, 12 still replaces only a 0. Codes 2–6 come straight
through from `utils/ck-workshop` — its own header says what each means — and 124
is a `timeout` firing, on either destination. The refusals before anything is
sent, `upload.sh`'s own, are all exit 1.

`--changelog-only` and `--profile-only` skip Steam outright rather than
attempting an equivalent: the former edits a mod.io modfile's changelog text,
which the Workshop's single-item model has no counterpart for, and the latter
has no metadata-only publish path on the Steam side yet — running it there would
ship a full Workshop update for what was asked to be a text-only mod.io edit.
So `--profile-only` leaves the Workshop's tags alone too, even when it changes
the mod.io ones; tags are the one field with a Steam path of their own (below).

**Every Steam publish carries game-version tags, derived from
`CK_GAME_VERSION`.** The game refuses a Workshop item whose tags name no build
matching its own first three version components ([the mechanism](ck/steam-workshop.md#a-version-tag-decides-whether-the-game-loads-the-item)),
so `steam_bundle.version_tags` cuts each configured build to that form and
de-duplicates — `1.3.0.2 1.3.0.1 1.2.1.5` becomes `1.3.0 1.2.1`. Unlike mod.io,
nothing is subtracted: `CK_MODIO_VERSION_UNLISTED` exists because mod.io's
vocabulary lacks some builds, and a three-part tag covers every build it
shortens. The preflight refuses a value without three numeric parts rather than
dropping it. The items published before this existed went out with no version
tag at all, and every build refused them unless force-loaded, until they were
retagged.

**`utils/steam_retag.py` corrects an item's tags without a release.** It derives
the same set a publish would send, compares it with the live item through the
public Web API, and with `--execute` sends only `SetItemTags` through
`ck-workshop --tags-only` — no build, and on the item where it was counted no
change-history entry — then reads the item back to confirm Steam kept every
value. Run it whenever an input of the tag set changes without a release:
`CK_GAME_VERSION` after a game update above all, which is when the tags go
stale, but also `CK_MODIO_TYPE`, `requiredOn` or `skipSafetyChecks`:

~~~bash
utils/steam_retag.py                           # every mod: live tags vs derived
utils/steam_retag.py --execute <mod-dir> ...   # send, then verify
~~~

**The description comes from `steam-description.txt`, and it is BBCode.**
The Workshop renders `[b]`, `[h2]`, `[list][*]…[/list]` — a literal `##` or
`**` from `modio-description.md` would show up unrendered on the item page —
so the two descriptions are separate files in separate dialects rather than
one derived from the other. `new_mod.py` scaffolds a BBCode template for the
same reason.

**The change note is BBCode too, and it is converted rather than authored.**
`CHANGELOG.md` is the source for both platforms, so it stays Markdown and
`utils/steam_changenote.py` translates one entry on the way out — headings to
`[h3]`, `**bold**` to `[b]`, bullets to `[list][*]…[/list]`, a Markdown link to
`[url=…]`. It runs inside `steam_bundle.build_bundle`, which is the one point
both publishing paths pass through, so an ordinary release and a backfilled
history entry read alike. Three of its decisions look like omissions and are
not: inline `` `code` `` keeps its backticks, because `[code]` on Steam is
block-level and would split the sentence around every identifier; a `[` that
is not a link is left exactly as written, because Steam's BBCode has no
documented escape and a guessed one turns text that renders correctly into
visible mangle; and `_underscores_` are never emphasis, because that dialect
collides with the identifiers these changelogs are full of.

Hard-wrapped lines are joined into one, which is also how mod.io renders the
same source — a note that kept its eighty-column breaks would ragged-edge in a
browser column several times that wide, and the two platforms would show the
same release differently.

**The version is the note's first line, `[h2]<version>[/h2]`, because there is
nowhere else it can go.** Steam has no version field: `SubmitItemUpdate` takes
the change note and nothing else, and `SetItemTitle` would rename the item, so
a published entry otherwise shows `Update: <date>` and its body ([`docs/ck/steam-workshop.md`](ck/steam-workshop.md)).
Without that heading, the dozens of entries a backfill submits in one session
are indistinguishable by their headers.

**The preview image is derived from the mod's logo, not authored by hand.**
`utils/steam_preview.py` downsizes `Editor/logo.png` down a fixed resolution
ladder — and, failing that, quantises it — until it clears the Workshop's
1 MB preview limit, which the golden-glow gradient in every existing logo
routinely exceeds at its native 1024² resolution.

**`utils/steam-dependencies.json` has no automated search step and is filled
by hand on a miss.** `modio-dependencies.json` self-populates: a cache miss
there triggers a `GetMods` name search and accepts the result only on a
single unambiguous match. Steam has nothing equivalent to search on — a
Workshop item's Title is a display name, not an identity, and more than one
item can carry the same one, so a name match could silently resolve to the
wrong item and ship a dependency that installs something else. A miss is
therefore never guessed at: resolving it means finding the item on the
Workshop and adding its numeric file id to the JSON by hand, once — after
that, every later publish reuses it. Severity still follows the `.asset`'s
`required` flag, exactly as it does for mod.io: a required dependency with no
cached id aborts the publish, an optional one is skipped with a warning.

**That makes the family's first Steam publishes an ordered sequence.** Several
mods here depend on other mods here, and a Workshop id cannot exist before the
mod that owns it has been published. So a mod is publishable to Steam only once
every mod it declares is already on the Workshop and its id is in that JSON —
which is why the first round has to run in dependency order rather than
mod by mod as the mood takes you. `CoreLib` is the only foreign dependency and
is already cached, so it never gates anything.

The sequence is not written down here, because it changes with every publish
and a stale list would be worse than none. Ask the repository instead:

~~~bash
python3 - <<'PY'
import glob, json, re
from pathlib import Path
cache = json.loads(Path("utils/steam-dependencies.json").read_text())
DEP = re.compile(r"^\s*-\s*modName:\s*(\S+)\s*\n\s*required:\s*(\d+)", re.MULTILINE)
for asset in sorted(glob.glob("*/unity/*.asset")):
    missing = [n for n, req in DEP.findall(Path(asset).read_text())
               if req != "0" and n not in cache]
    print(f"{asset.split('/')[0]:<32} {', '.join(missing) or 'ready'}")
PY
~~~

Everything printed as `ready` can go now; everything else names what it is
waiting for. Publish a ready one, put its Workshop id into
`utils/steam-dependencies.json`, and re-run — the list gets shorter each round.
Two rounds are enough as things stand.

Getting this wrong is loud rather than dangerous: the preflight refuses before
Unity starts, so the run publishes to mod.io and skips Steam with exit 8. It
costs a mod.io release that gains nothing, which is reason enough to check
first.

### Backfilling the Workshop change history

A mod that has been published to mod.io for a year arrives on the Workshop with
a change history one entry long. `utils/steam_backfill.py` puts the rest of them
in: one entry per published version, oldest first, each carrying that version's
own build — fetched from mod.io, since [every modfile a mod ever published stays downloadable with the read-only game key](ck/publishing.md#profile-and-modfile-are-different-things)
— and that version's own notes from `CHANGELOG.md`.

**It is a tool of its own rather than a flag on `upload.sh`, because it runs
once per mod and then never again.** A permanent second mode in the publish path
is permanent surface; the shapes are opposite anyway, since a publish ships the
build it was just handed and this ships one it downloads.

**Order is the whole problem.** The Workshop's change history is [append-only to every API](ck/steam-workshop.md#the-change-history-is-append-only-to-every-api-and-editable-in-the-browser),
so the sequence of submits *is* the history, and a wrong or duplicated entry is
corrected by hand in the web UI, one form at a time. Three properties follow:
versions go out oldest first and a failure stops that mod instead of skipping
ahead; every pending submit is built and validated through `ck-workshop
--dry-run` **before the first one is sent**; and nothing is guessed.

**The progress record lives on the Workshop item, not in a local file.** An item
carries [a publisher-only Metadata string](ck/steam-workshop.md#an-item-can-carry-publisher-side-state-and-it-is-the-right-place-for-it), and the record travels in the same
`SubmitItemUpdate` as the content it describes — so it cannot say "done" for a
submit that failed, or stay silent about one that succeeded, which is exactly
how a local file would duplicate an append-only entry. `ck-workshop` gained two
things for it: a `metadata` bundle field, written only when the bundle carries
one (Facepunch calls `SetItemMetadata` only when `WithMetaData` was used, so an
ordinary publish leaves the record standing), and a `--read-item <fileId>` mode
that queries with `WithMetadata(true)` and reports `title` and `owner` beside the
field, so a placeholder response is recognisable as one.

The record is keyed on mod.io's **modfile id**, not on the version string: one
version can have been uploaded twice, and a version-keyed record would skip the
second as already submitted.

**An item that exists but carries no record stops the run.** Something submitted
to it — the SDK window, an ordinary publish, a first backfill submit that failed
after creating the item — and those leave histories of different lengths that
nothing readable tells apart. Reading the absence as "nothing yet" would
duplicate every entry already there, so the operator states it instead:
`--assume-submitted 1.0.0,1.1.0`, or `--assume-submitted ''` for a history that
is genuinely empty.

**The change note comes from `CHANGELOG.md`, not from mod.io's copy of it**, and
the two do differ — measured across all 49 modfiles, nine of them. Two reasons,
and the tool names which applies per version: mod.io returns the stored
changelog **HTML-escaped** (`->` comes back as `-&gt;`), which would ship escaped
markup into a note no API can edit; and some entries have been **edited in the
repository since**, so the Workshop gets the current wording rather than the
shipped one. Using the same source `upload.sh` publishes from is also what keeps
a backfilled entry and the next ordinary release reading alike.

Usage — nothing is sent without `--execute`, and `--execute` refuses to run
without the mods named, so a run that appends dozens of permanent entries cannot
be started by pressing up-arrow:

~~~bash
utils/steam_backfill.py                     # every mod: what is ready, what is pending
utils/steam_backfill.py --brief <mod>       # the plan without the change notes
utils/steam_backfill.py --execute <mod>     # rehearse, then submit
~~~

`--max-versions N` caps how many pending versions each mod submits, which is how
the handbook's advice to rehearse against a live item is followed without
committing to a whole history in one go. The downloaded builds land in a scratch
directory outside the repository and are removed on the way out — a zip from
mod.io is not a build artefact of this repository.

### Mod dependencies → mod.io platform dependencies

On publish, `CLIPublishHelper` syncs the `.asset`'s `metadata.dependencies`
list (e.g. `CoreLib`) to the mod's **mod.io platform** dependency list
(`AddDependenciesToMod` / `RemoveDependenciesFromMod`), which is a different
list from the loader-side one. The step runs between the profile create/edit and the
modfile upload, so an unresolvable required dependency aborts before anything
is uploaded.

- **modName → ModId resolution.** The `.asset` references a dependency by its
  loader **name** (`CoreLib`); the mod.io API needs a numeric **ModId**. A
  self-populating cache `utils/modio-dependencies.json` (`{modName → modId}`,
  versioned) bridges this; its path is passed via the `.envrc` var
  `MODIO_DEPS_MAP` (set only by mods that declare dependencies). On a cache
  miss the helper runs a `GetMods` search, accepts the ID only on a single
  normalised-name match (case/space-insensitive), and writes it back to the
  cache (allowed even in `--dry-run`).
- **Failure severity follows the `.asset` `required` flag**, which the platform
  does not store: an unresolvable **required** dependency aborts the publish;
  an unresolvable **optional** one logs a warning and is skipped.
- **Full sync, not additive:** the helper diffs the resolved target set against
  `GetModDependencies` and both adds missing and removes extra, so the mod.io
  list mirrors the `.asset` exactly. `--dry-run` logs the plan and skips the
  add/remove calls.

### mod.io tags — four synchronised groups

On publish, `CLIPublishHelper` **synchronises** (not merely adds) the mod's tags
in four of Core Keeper's mod.io tag groups. The desired set per group is diffed
against what `GetMod` reports the mod currently carries, and the surplus is
deleted. Tags outside these four groups are never touched.

| Group | Desired set from |
|---|---|
| `Game Version` | `CK_GAME_VERSION` minus `CK_MODIO_VERSION_UNLISTED` — both **space**-separated, one canonical list each in the parent `.envrc` — each build mapped to its tag or a stand-in (below) |
| `Type` | `CK_MODIO_TYPE` — **pipe**-separated, because the values contain spaces (`Visual\|Quality of Life`) |
| `Application Type` | derived from the `.asset`'s `metadata.requiredOn` (`Client`=1, `Server`=2, both=3; **0 is valid** and publishes with no tag in this group, for a mod that must never gate a connection — it logs a warning, because 0 is also what an unset field reads as) |
| `Access Type` | derived from `metadata.skipSafetyChecks` (`false` → `Script`, `true` → `Script (Elevated Access)`) |

- **Every version is checked against the shipped builds first.**
  `utils/upload.sh` exports `CK_KNOWN_GAME_VERSIONS` from
  `utils/ck-game-versions.json`, and both `CK_GAME_VERSION` and
  `CK_MODIO_VERSION_UNLISTED` are validated against it before any mod.io call.
  This is repo data, so it works where the live-taxonomy check below cannot:
  when `GetTagCategories` fails, tagging degrades to additive and mod.io drops
  an unknown value without a word. A typo caught here is caught on both paths.

- **`CK_MODIO_VERSION_UNLISTED` is subtracted before anything is sent.**
  mod.io's `Game Version` vocabulary is a *subset* of the builds that shipped —
  `1.2.1.2`, `1.0.0.7` and `1.0.0.12` have Steam patch notes and no tag — so
  `CK_GAME_VERSION` could not name them without tripping the validation below.
  Naming them here drops them from the desired set, which keeps the list
  truthful for everything else that reads it (`utils/discord_post.py` renders
  the Discord post from it) without weakening a guard that exists to catch
  typos. The subtraction has one failure mode of its own, so it is checked
  against the live taxonomy too: **once mod.io offers a tag for a build listed
  here** — its own, or a stand-in as below — **the publish aborts** until the
  entry is deleted, and the message names the tag it found. Otherwise the
  listing would quietly advertise one version fewer than the mod supports.

- **A build without a tag of its own can be published under a stand-in.** Since
  1.3 an update gets a single tag, `1.3.0` and `1.3.1` so far, while the builds
  that ship are four-part ones. A shorter tag stands in for a build when it is a
  whole-segment prefix of it and mod.io tags no build of that update by itself:
  there is no `1.3.1.x` tag, so `1.3.1` means the update, and every 1.3.1.x
  build is published under it. `1.1.2` is the opposite case — it sits beside
  `1.1.2.1` … `1.1.2.10` and names build `1.1.2.0`, so a later untagged 1.1.2
  hotfix fails validation rather than being listed under a build it was never
  tested on. Until 1.3.1 the rule asked instead whether the `.0` build had
  shipped; 1.3.1.0 did, which would have left its hotfixes without a tag. Only
  builds in `ck-game-versions.json` get a stand-in, which keeps a typo such as
  `1.3.0.20` a failure; without `CK_KNOWN_GAME_VERSIONS` no build gets one. An
  exact tag always wins, and it ends the stand-in: once mod.io adds `1.3.1.2`,
  the other 1.3.1.x builds fail validation. Then add the tagged build to
  `CK_GAME_VERSION` as well, after checking the mods on it. Naming the others in
  `CK_MODIO_VERSION_UNLISTED` alone would remove the mod's only 1.3.1 tag, and
  the game refuses a mod that has none. `utils/refresh_game_versions.py` reports
  a short tag whose `.0` build is in neither the file nor Steam's feed as a
  stand-in, not as a missing build `1.3.0.0`. The rule is `GameVersionTags` at
  the end of `CLIPublishHelper.cs`, tested by `utils/publish-helper-tests`. It
  needs the live taxonomy, so when `GetTagCategories` fails the builds go out as
  they are, mod.io drops those it has no tag for, and the warning names them.

- **Group membership comes from the live API** (`GetTagCategories`), never a
  hardcoded value list.
- **Configured values are validated before anything is changed**, so a typo
  (`Quality of live`) aborts the publish with a message naming the bad value
  and the group's valid values, instead of being dropped in silence.
- **A read failure degrades to additive, never to "remove everything".** If
  `GetTagCategories` or `GetMod` fails (or a group is missing from the live
  taxonomy), the helper logs a warning, adds the desired tags and removes
  nothing.
- The plan is logged per group before acting (`Tag sync plan [Type]: +[…]
  -[…]`); `--dry-run` logs it and stops there.
- A hand-set `Asset` tag is treated as surplus and removed.

> ⚠️ Known build gotcha: the shared `CLIPublishHelper`/`CLIBuildHelper` compile
> into **every** linked mod's `<Mod>.Editor` assembly, so the class exists in
> several assemblies and `-executeMethod` runs whichever assembly name sorts
> first — do not rely on a particular one; adding a mod can change it, and this
> note used to name a mod that no longer sorts first. Because Unity's
> AssetDatabase does **not** detect edits to a symlink *target*, only the
> currently-built mod's symlinks are refreshed per build — the other mods'
> editor assemblies keep a **stale** compiled copy of the shared helper, and
> `-executeMethod` may run that stale copy. After editing a shared helper,
> re-link **all** mods (run `link.sh` for each) so every editor assembly
> recompiles from the current source before relying on a publish/build run.
>
> How to recognise it, because the symptom is misleading: the stack traces name
> a *foreign* mod's path, which looks like the wrong file was used. Check a line
> number instead — a method's position in the trace versus in `utils/`'s current
> source. The symlink content can be perfectly current while the compiled
> assembly is not, and that is the actual failure. Cost when missed: one full
> Unity run that silently does the old thing.

### The three mod IDs

Three distinct uses of a "mod.io ID", deliberately kept separate:

- **Publishing** uses the **real** mod ID, stored in
  `unity/<MOD_NAME>/Editor/<MOD_NAME>_modio.asset`.
- **Playing** the published mod uses the **real** ID — written by the game
  client when you subscribe normally through the Mod.io button of the in-game
  Mods screen.
- **Local dev builds** use the **fake** `FAKE_MOD_ID` via `install-macos.sh`,
  which is the mechanism by which a not-yet-published mod can be loaded at
  all through the mod.io path; the loader also has a `StreamingAssets/Mods`
  side-loader and a Steam Workshop loader, so this is one route of three. The
  fake ID also keeps the dev build out of the real mod.io catalog sync.

**Dev/Prod coexistence:** never have both the fake-ID dev install and a real
subscription of the same mod active. The loader deduplicates by name — only one
copy ever runs ([`docs/ck/publishing.md`](ck/publishing.md#never-run-a-dev-build-and-a-subscription-of-the-same-mod)) — so the hazard is not double-patching but
silently testing the wrong copy: fix something, relaunch, and the surviving copy
may still be the other one. The log does say which one won, in the
`Loading mod with ID <modId>` line rather than the `registered mod <name>` line
that lists both; a fake id (`9999xxx`) is recognisable there at a glance. The mod
author runs only the fake-ID dev install and does not subscribe to their own
mod. To test the published build as an end user, run `utils/uninstall-macos.sh`
first.
