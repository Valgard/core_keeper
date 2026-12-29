# The build environment — what runs the build, and what hangs it

How a mod is built here is in `README.md` (§ Build & install): `utils/build.sh`
drives the Unity Editor in batch mode over the shared `CoreKeeperModSDK`
project. **What the SDK demands of any setup** — the exact Unity version, the
modules, the wizard steps, the project lock — is [`docs/ck/toolchain.md`](ck/toolchain.md).

This file is the third thing: what goes wrong with that arrangement on this
machine, how to tell the failures apart, and which tools exist for it.

## A build that hangs is almost always the ILPP runner

A batch-mode build normally finishes in **one to three minutes**. One that has
been running for twenty is not slow, it is stuck, and the cause has been the
same both times it happened: Unity waits forever for its IL Post Processor
subprocess, which never starts.

**Diagnose it in three numbers, not by guessing.** All three have to line up:

```bash
ps -o pid,etime,%cpu,state -p <unity-pid>   # ~0 % CPU, state S -> waiting, not working
ls -la /tmp/ilpp.sock-*                     # the socket exists
pgrep -fl "dotnet.*Unity"                   # ...but NO runner process is alive
```

That combination — a socket with nobody behind it — is the signature. A build
that is merely slow shows real CPU (100 %+, state `R`), and there is nothing to
fix.

**Recovery, and the part that actually matters.** Clearing the artifacts alone
does **not** fix it; that was verified the first time this was hit. The
decisive step is restarting Unity Hub, because the wedged Hub/licensing IPC is
what stops the ILPP runner from launching:

```bash
kill -9 <unity-pid>                      # safe: a batch build has no unsaved state
rmtrash -rf CoreKeeperModSDK/Temp \
           CoreKeeperModSDK/Library/Bee  # lockfile + ILPP/build cache, both regenerate
rm -f /tmp/ilpp.sock-*
```

…then **quit and restart Unity Hub**, then build again. Measured on
2026-08-23: the same build went from a 24-minute hang to **75 seconds** after
the Hub restart, with nothing else changed. The first build afterwards is
slower than usual because `Library/Bee` has to be rebuilt.

Two cautions on the cleanup:

- **`Library/Bee` is shared.** Every mod builds against the one SDK clone, so
  deleting it while another session is building costs that session a full cache
  rebuild. Check for a foreign Unity process first — and if one is running,
  its build is not yours to kill (see the concurrency note in `CLAUDE.md`).
- **Use `rmtrash`, not `rm`.** A local hook enforces this, and it is right to:
  both directories are recoverable from the Trash if something turns out to
  have been needed.

## Importing the game assets on macOS

*Update Game Assets* in the SDK window answers on a macOS Editor with "Automatic
asset extraction supports Windows and Linux editors" unless the local patch is in
place. Since its 1.3.1.0 update the SDK runs a bundled AssetRipper for that step
and ships it for those two hosts only; before, it asked for a folder holding a
finished export. The import behind the button still takes such a folder, so
`utils/patch_sdk.py` brings the folder panel back on macOS:

    uv run utils/patch_sdk.py apply
    uv run utils/export_game_assets.py <target-dir>

Then press *Update Game Assets* and choose `<target-dir>`. The import removes
the asset package in the project first and then builds a new one, so do not
interrupt it, and keep the Unity window in front until the success dialog: in
the first run on macOS (2026-12-17, export of 1.3.1.3) the last step started
only after almost three idle minutes, probably because Unity was in the
background. Assets the game's catalog names get their original GUIDs; sprites,
textures and fonts keep AssetRipper's, which differ from export to export. An
SDK update overwrites the patch, so apply it again afterwards.

The catalog is `StreamingAssets/aa/catalog.bin` from the game, which AssetRipper
leaves out and the script adds. The SDK's own check refuses a folder without it.

**`DllNotFoundException: shlwapi.dll` in a build log is harmless since the same
update.** The SDK sorts data blocks through a Windows system DLL, and through
1.3.0.5 one call in the build path was not caught, so every macOS and Linux build
with imported game assets failed. Upstream rewrote that step; the exceptions still
logged come from calls that are caught. With an older SDK the build needs a catch
in `ModBuilderCustomScenesProcessor`, which the history of `utils/patch_sdk.py`
has.

## A mod with DOTS systems must recompile on every build

A build with unchanged sources ships a mod's DOTS systems without their
generated bodies — the build succeeds, and the game throws `This method should
have been replaced by codegen` at the first system update. The mechanism is in [the handbook](ck/harmony-and-ecs.md#instrumenting-generated-dots-code).
The dangerous case is a publish: a second attempt after a failed one, or a
release after a documentation-only commit, would upload exactly such a build.

Both build paths therefore do the same two things, and `upload.sh --steam-only`
does both too, because it builds through the publish path:

- **Before Unity starts**, `utils/build.sh` and `utils/upload.sh` touch every
  `.cs` under the mod's `unity/<Mod>/`, which makes Unity recompile the mod and
  run its generators. It costs a recompile per build, which is seconds.
- **After the build**, the result is checked: when the compiled
  `Library/ScriptAssemblies/<Mod>.dll` contains `DOTSCompilerGenerated`
  or `__AssignQueries` and the built mod has no `Scripts/Generated/*.g.cs`, the run stops.
  `build.sh` does it through `utils/check_dots_codegen.py` and exits **4**; a
  publish does it inside `CLIPublishHelper`, between the build and the first
  mod.io call, because `upload.sh` builds in its own Unity session and never
  goes through `build.sh`. `upload.sh --steam-only` makes that same publish
  build and is checked inside it; it no longer ships the last local build, which
  nothing had checked and which could be one `build.sh` had just rejected. Its
  override, `CK_STEAM_CONTENT` pointing at a downloaded mod.io modfile, has no
  build and so no check — the compiled assembly belongs to the checkout, not to
  that folder — and the run says so. A mod's own
  `Generated/DevFlags.generated.cs` does not count — only `*.g.cs` is codegen. A
  compiled assembly that cannot be found (not named after `MOD_NAME`) skips the
  check with a warning; one that cannot be read fails it.

The touch is the remedy and the check the net under it: both failure runs it was
tested with (a build and a publish dry run, each with the touch disabled) were
stopped, and the same runs with it passed. The check catches the failure it was
built for, not every way a build can go stale: the two names are signs of
generated code rather than proof, with the gaps on either side listed in
`utils/check_dots_codegen.py`, and it trusts the last compile's
assembly, so a mod whose sources gained their first DOTS system without Unity
recompiling would pass — which cannot happen through an edit, because the edit
itself triggers the recompile. When the check fires, touch a source file by hand
and build again.

## A build is checked against the game's sandbox

Core Keeper verifies a script mod's code when it loads it, and one denied
reference costs the whole mod ([the handbook](ck/sandbox.md)). Unity knows nothing of that, so a
build could succeed with code no game would load; on 2026-12-20 a
`typeof(T).Name` in a log line did exactly that.

`utils/check_sandbox.py` closes the gap by asking the game. It compiles the
sources the built mod ships with the game's compiler settings, against the game's
own assemblies, and calls both passes of the game's check on the result, in the
installed game's own code (through `utils/sandbox-verify.cs`). The deny lists and
the settings come out of the game's `resources.assets`, so a game update that
changes them is in force with the next build. The little that is written down here
— the order of the settings' fields, the default C# version of the game's compiler
— is held against the game at every run, and the game also has to refuse its own
mod loader each time: a check that has stopped checking is reported, not believed.
It needs a .NET SDK of version 10 or later and takes a second or two.

Unity's own assembly would be nearer at hand and is the wrong thing to judge. It
is compiled with optimisation, which drops a denied type that only an unread local
carries, and with `UNITY_EDITOR` and `DEBUG` defined, whose code the game never
sees: the first lets code through that the game refuses, the second the reverse.

| | `build.sh` | a publish, `--steam-only` included |
|---|---|---|
| the game accepts the code | goes on | goes on |
| the game would refuse it | exits **5** before anything is installed, and moves the build to `<Mod>.refused` | stops before the first upload |
| the check cannot be made | goes on, says why, and ends with a line that starts `! NOT CHECKED` | stops; `CK_PUBLISH_UNCHECKED=1` publishes without it |

The check cannot be made where there is no game, no `dotnet`, where a game
update moved something it relies on, where the shipped code does not compile
this way or the manifest lacks `accessesExtraAssemblies`, or when the script
itself fails. A publish treats that as a refusal because a release cannot be
taken back. The game is looked for in the CrossOver bottle that `CK_BOTTLE_PATH`
or `CK_BOTTLE_NAME` names; `CK_GAME_DIR` names an install folder outright.

A pass is strong evidence, and the log of a real start is proof. Every compiled
mod is at hand here, so a dependency missing from the `.asset` is not noticed. The
game also rewrites some sources first, putting the bodies from the shipped `*.g.cs`
in place of the originals; both are judged here, so nothing denied can hide in that
step. And a mod whose manifest sets `skipSafetyChecks` is not checked, because the
flag is there for code the check would refuse; on mod.io and Steam the game ignores
it unless the listing carries the elevated-access tag.

## A mod build reproduces byte for byte

`upload.sh --steam-only` compares the size of the build it just made with the
`filesize_uncompressed` mod.io holds for that version, and refuses on a
mismatch. That is only sound if rebuilding a released commit gives the released
bytes, so it was measured on 2026-10-23, in the Steam-only build mode:

- **Same commit, same toolchain.** caveling-divining-rod at `e93cde8`, its
  `main` on the day, identical in `unity/`, `localization/` and `CHANGELOG.md`
  to its 1.2.1 release, built twice: 13 files and 80420 bytes each time, every
  file byte-identical — to each other, to the folder that 1.2.1 was published
  from twelve days earlier, and in total to mod.io's `filesize_uncompressed`.
- **Across an SDK update.** sign-labels 1.0.0, published on 2026-10-01, rebuilt
  from its tag after the SDK update of 2026-10-08 (`6753598`): 60624 bytes,
  mod.io's figure for that modfile.
- **Not across the SDK's 1.3.1.0 update.** It writes a new field, `"version": ""`,
  into every `ModManifest.json`. map-markers-enhanced, built on 2026-12-17 from
  the code of its published version, came out 19 bytes larger, and the manifest
  was the only file that differed. So `--steam-only` refuses a release that was
  published before that update; the repair is `CK_STEAM_CONTENT` with mod.io's own
  modfile ([publishing](publishing.md#publishing-to-the-steam-workshop)).

Two conditions belong to the result. The recompile `touch` above is part of
it: two map-markers-enhanced publish builds from 2026-10-07, made while one
commit was the newest, differ — the earlier one lacks `Scripts/Generated/`,
built before the `touch` existed. And a build from a git worktree needs that
worktree's own `.envrc` (it is gitignored, so a new worktree has none): without
it direnv loads the main checkout's, `LOC_OUT` points there, and
`LocalizationGenerator` stops the build because the linked tree holds no
generated localisation.

Two mods and one SDK update are evidence, not a law. A game or SDK update that
changes how bundles are written would show up as a refused `--steam-only` for
an older release; the refusal says so and names the override.

## `Access token is unavailable` is noise, not a diagnosis

```
[Licensing::Module] Error: Access token is unavailable; failed to update
```

This line appears in **successful** builds too — it was present in the 75-second
run above. It is tempting to read it as the cause when a build then fails or
hangs, and that reading sends you after the licensing system instead of the
ILPP runner. Treat it as background noise unless something else corroborates.

## A batchmode Editor's working directory is the project, not your shell

A `-batchmode` Unity runs with its working directory set to `-projectPath`, the
SDK clone — measured with `lsof -d cwd` on a running publish, 2026-08-24. Every
raw `File`/`Directory` call in an Editor helper therefore resolves against the
SDK rather than against the directory the build was started from, and an Editor
menu item is a third case again.

The symptom is a plainly correct path being reported as missing: `upload.sh .`
died two minutes into a publish with `No CHANGELOG.md at ./CHANGELOG.md`, while
standing in the very directory that holds it. Nothing in the message hints at a
working directory, which is what makes it cost a whole Editor start to learn.

Two ways out, and the code uses both. For anything under the project's own
`Assets/`, `Application.dataPath` — Unity's own absolute path, used by
`CLIBuildHelper.GenerateDevFlags` and by the localisation generator's "packed"
lookup. For anything that arrives from the caller, `EnvPaths` (bottom of
`utils/CLIBuildHelper.cs`), which resolves relative values against
`MOD_CALLER_CWD`, the shell's directory as exported by `build.sh`/`upload.sh`.
What must never happen is a relative path from the shell reaching `System.IO`
unresolved.

## Keep the full log, or you will have nothing to read

`build.sh` streams a very long log. Piping it straight into `grep` **buffers**,
so a hung build shows no output at all while it hangs, and a failed one shows
only what the pattern happened to match. Tee it first:

```bash
utils/build.sh 2>&1 | tee "$SCRATCH/pch-build.log" | grep -E "✓ Build|✗ Build|error CS"
```

The filtered view stays readable, and the full log survives for the diagnosis
you did not know you would need.

## The Unity CLI: a wrapper, not a replacement

Unity Hub 3.21 ships a CLI at

```
/Applications/Unity Hub.app/Contents/Resources/cli/unity
```

(currently `1.0.0-beta.5`, documented under Unity Production Pipeline and
labelled **experimental**). Its `build` command describes itself precisely:

> Build a Unity project from the command line. **Spawns the editor in batch
> mode** and forwards conventional CI flags.

And it takes `--execute-method <method>` — which is exactly what `build.sh`
already passes. **So it would not have prevented the hang above:** same editor,
same batch mode, same licensing IPC. Switching to it is a change of spelling,
not of mechanism.

It is worth knowing about anyway, for three things this setup currently hand-
rolls:

| Feature | What it would replace |
|---|---|
| `--log-file`, default `Logs/build-<target>-<timestamp>.log` | the `tee` above |
| `doctor` / `diagnose` (redacted, paste-safe) | reading `ps`/`pgrep` by hand |
| `job` — detached editor command jobs | polling loops that wait for the lock |
| `--json` / `--non-interactive` | grepping human-readable log lines |

Deliberately **not** adopted for now: it is beta, the current script works, and
a build system is a bad thing to change in the middle of an iteration. If it is
picked up later, `doctor` is the piece with the clearest immediate value — it is
the information that was missing while diagnosing the licensing line above.
