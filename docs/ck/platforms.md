# Platforms and hosts

Where Core Keeper actually runs, where it keeps its files, and what breaks on a
host the game was never built for. Most of this chapter matters only if you mod
from macOS — but the file layout section below covers the paths this
handbook names most often, not every path it uses.

## There is no macOS build

Core Keeper ships **Windows and Linux builds only** for the game — measured
2026-09-01 by querying the Steam store API for app `1621690`, which reports
`platforms: {windows: true, mac: false, linux: true}`. On macOS the usual route
runs the Windows build under a Wine-based translation layer — CrossOver, or Wine
directly; it is the route this chapter is about. On Apple Silicon that stacks a
second translation underneath, since the Windows build is x86-64.

This has one consequence that is easy to miss and expensive to rediscover: **a
macOS modder is running the Windows build**, so it is Windows path, registry
and `System.IO` behaviour that applies — filtered through an implementation
that is close but not identical. Most of the failures later in this chapter
live in that gap; one may not, and says so where it appears.

The dedicated server is a different Steam app, `1963720` (see [multiplayer and server](multiplayer-and-server.md)),
and it has no store entry at all, so the store-API check above says nothing
about it. Its own manifest does: **measured** 2026-09-01 via `steamcmd +login
anonymous +app_info_print 1963720` — the same `steamcmd` that installs the
server itself (see [multiplayer and server](multiplayer-and-server.md)) — whose `common.oslist` field lists
`windows,linux` only, and whose only two *own* content depots are tagged windows
and linux. Three more depots are Steam redistributables mounted from app `1007`,
one per OS; the macos one is zero-size, and none of them is game content
(re-queried 2026-10-15 through `api.steamcmd.net`, same result). There is no
macOS build of the dedicated server either. This repository happens to run it
under CrossOver too, in the same bottle as the client, but that is local
practice, not the reason it needs to: the manifest above is.

The Unity Editor, by contrast, runs natively on macOS. Building a mod and
running the game are therefore two different worlds on the same machine, which
is why an SDK problem and a loading problem look nothing alike. The Editor has
macOS snags of its own — two the handbook covers are a freshly cloned SDK that
refuses to compile, which is a plugin import setting, and an Inspector that
drops edits on components referencing a data block, because the SDK calls a
Windows-only library there. Both live with the toolchain requirements rather
than in this chapter: [the first](toolchain.md#on-macos-a-fresh-clone-does-not-compile-at-all), [the second](toolchain.md#on-macos-the-inspector-loses-edits-on-components-that-reference-a-data-block).

## Where the files live

These locations account for most of the paths this handbook names. Under Wine
they sit inside the bottle's virtual drive, otherwise at the platform's own
equivalent.

| What | Where |
|---|---|
| Game assemblies a mod binds against | `<install>/CoreKeeper_Data/Managed/` — the dedicated server has its own under `CoreKeeperServer_Data/` |
| Mods installed through mod.io, unpacked | `…/Public/mod.io/5289/mods/<modId>_<modfileId>/` |
| Subscriptions, per user | `…/Public/mod.io/5289/state.json` |
| Side-loaded mods — the dedicated server's only route | `<install>/CoreKeeper_Data/StreamingAssets/Mods/`, on the server under `CoreKeeperServer_Data/` |
| Client saves, logs, mod config, loader config | `…/LocalLow/Pugstorm/Core Keeper/` — the server's data sits in its own subtree (below), and its stock `Launch.ps1` writes the log to `CoreKeeperServerLog.txt` in the install directory |
| Where the loader writes what it compiles and loads — a mod's sources after its own rewrite, and copies of its DLLs | client: `…/Temp/Pugstorm/Core Keeper/ModLoader/<Mod>/`; server: `…/ModLoader/DedicatedServer/<new GUID>/` |

`5289` is Core Keeper's mod.io game id, from the mod.io settings asset the game
ships, so it is the same on every install. The two mod.io paths are the plugin's
defaults: a `RootLocalStoragePath` in mod.io's `globalsettings.json` moves the
root, and a `rootLocalStoragePath` in the user's own `user.json` overrides that
file and is taken as written, without the `/5289` the plugin appends otherwise
(`modio.UnityPlugin:SystemIODataService:IPersistentDataService.Initialize:9`).
The `<modId>_<modfileId>` pair means a published mod's directory name **changes
with every release** — anything that remembers the path rather than resolving it
goes stale on the next update. The dedicated server reads none of the mod.io
paths: its start-up sets up the side-loader and no other mod source
(`DedicatedServer/Pug.Other:Manager:EarlyInit:73`), so a mod reaches it through
`StreamingAssets/Mods/` or not at all.

The loader rows differ because the two `PugMod.Loader` builds differ in exactly
that line: the client writes to a fixed directory per mod
(`PugMod.Loader:Loader:Load:11`), the server to a fresh GUID on every load
(`DedicatedServer/PugMod.Loader:Loader:Load:11`). What lands there is not the
shipped mod as it is: the loader writes each source file after its own source
rewrite (`PugMod.Loader:Loader:LoadScripts:58`), and a copy of every DLL the mod
ships, which it then loads from there (`PugMod.Loader:Loader:LoadDll:19`).

The dedicated server keeps its own tree (`…/DedicatedServer/`) beside the
client's — in the server build `StandaloneFilesystem` has two constructors, and
each reads `-datapath` off the command line first and only falls back to that
suffix when the flag is absent
(`DedicatedServer/Pug.Other:StandaloneFilesystem:StandaloneFilesystem(string, PlatformInterface):1-17`;
the second constructor repeats the same read and fallback at
`DedicatedServer/Pug.Other:StandaloneFilesystem:StandaloneFilesystem(string, string, …):3-12`,
then layers a subfolder argument on top) — which is why a server and a client on
one machine do not share a world by default. The client build's constructors
never read `-datapath`; they place the tree under the platform name and account
id instead (`Pug.Other:StandaloneFilesystem:StandaloneFilesystem(string, PlatformInterface):8`).

## What Wine breaks, and how it looks

These are not mod bugs, and none of them names Wine in its error message. All
of them have been observed on CrossOver, and each has a point in the installed
assemblies where an IL patch can intercept it — for most, the method where it
fails; for the Roslyn one, the loader's start-up, where a patch forces the
culture before any compile runs.

**Recursive directory deletion fails.** On the client, the loader writes a mod's
files to a fixed working directory and deletes what the previous launch left
there first (`PugMod.Loader:Loader:Load:14`); nothing removes that directory
after a load, so every launch after a mod's first reaches the delete. Under Wine
that delete throws on some launches, and nothing catches it on the way up to the
loader's `Update`: the throw ends the whole load pass, after the pass has
already cleared its reload flag (`PugMod.Loader:Loader:Reload:14`), so the
failing mod and every mod after it in load order stay unloaded and nothing
retries. The failing mod does not even appear among the mods that failed to
load. The mods *before* it are left half-loaded: each was compiled and had its
Harmony patches applied as it loaded (`PugMod.Loader:Loader:LoadScripts:84`),
but the step that hands their `IMod` handlers `EarlyInit` — and with it every
later `Init` and `Update` — comes only after the last mod has loaded
(`PugMod.Loader:Loader:Reload:107-110`), and the throw skips it. It surfaces as
a mod that worked yesterday and does not today. Why the delete fails on some
launches and not on others is **unverified**. On the dedicated server the same
code runs against a fresh GUID directory, so there is nothing to delete and this
path does not arise — nor does anything remove those directories afterwards: one
is left per code-carrying mod per server start, 2,398 of them under
`ModLoader/DedicatedServer/` on this host by 2026-12-17.

The game's `StandaloneFilesystem.DeleteDirectory` hits the same wall unguarded,
but not on a loader path: the game calls it when it backs up save data after
detecting a new application version (`Pug.Other:PrefsManager:Init:53`, rotating
folders at `Pug.Other:FilesystemManager:BackupFolder:14-19`, so from the second
version change a save tree sees, once there is an earlier backup to move aside),
and mods reach it through `API.ConfigFilesystem`. A throw there costs more than
the loader's: it leaves `PrefsManager.Init`, the start-up loop logs `Init failed
for PrefsManager` and initialises no further manager
(`Pug.Other:Manager:InitializeManagers:116-117`), and since the version stamp is
only updated after the backup (`Pug.Other:PrefsManager:Init:54`), every
following launch runs into it again — on 1.2.1.4 under CrossOver, a game that
quit before reaching the main menu. The mod.io plugin's
`SystemIOWrapper.DeleteDirectory` hits it too but catches the exception and
returns a result code instead of throwing, logging it only at the plugin's
verbose level (`modio.UnityPlugin:SystemIOWrapper:DeleteDirectory:15`). Its
callers act on that code, though: an uninstall leaves the mod's directory in
place (`modio.UnityPlugin:DataStorage:TryDeleteInstalledMod:4`), and an
installation into a directory that already exists stops before moving the new
files in
(`modio.UnityPlugin:DataStorage:MakeInstallationFromExtractionDirectory:8-9`).

**Roslyn chases a satellite assembly that is not there — and this one may not be
Wine's doing.** What this project met under CrossOver, on a host whose system
language is German: the load-time compile throws a `FileNotFoundException` for
`de-DE/Microsoft.CodeAnalysis.resources.dll`, a resource assembly the game does
not ship — an error that talks about resources rather than about code. The
project's record of that incident ties it to mods containing an iterator method.
Where the lookup is made is not settled by the source. One place it shows: the
compiler formats every diagnostic it keeps — warnings and infos included, not
only errors (`RoslynCSharp.Compiler:CompilationResult:CreateErrors:7`) — with
`diagnostic.GetMessage()` and no culture argument
(`RoslynCSharp.Compiler:CompilationError:CompilationError:5`), so any host with
a non-English UI reaches that call, Wine or not, for every compile that emits a
diagnostic. Whether that call is the one that failed, or a lookup elsewhere in
`Microsoft.CodeAnalysis`, which is not decompiled here, is **unverified**; so is
whether a native Windows host with a German UI fails at all, since .NET normally
falls back to the neutral resources when a satellite is missing. What the source
does settle is the consequence: nothing catches an exception the compiler lets
escape, from the unguarded call in the loader
(`PugMod.Loader:Loader:LoadScripts:61`) up to its `Update`, so it ends the whole
load pass the same way the directory delete above does — not one mod's compile
but every mod from that one on. Forcing the invariant culture before the
compiler runs removes it.

**The first save of a new world or character can fail to write — and deleting
one can fail to finish.** Observed on 1.2.1.3: under Wine a file call reports
failure without setting an error code, so the exception carries `ERROR_SUCCESS`
and the log reads `Write failed: Erfolg : '<path>.pugbackup' (-2147024896)`
(`Pug.Other:StandaloneFilesystem:Write(string, string, …):71`). The path in that
message names the failing call. `Write` first deletes the previous `.pugbackup`
when `File.Exists` reports one
(`Pug.Other:StandaloneFilesystem:Write(string, string, …):13-15`), then writes
the data to `<path>.pugtmp` and replaces or moves it into place; of those calls,
only the delete puts a path into its exception in the `mscorlib` the game ships
— `File.Replace` and `File.Move` throw without one (read from the 1.3.1.3
client's copy, which the server's matches byte for byte). So the failure comes
before anything is written, not even the `.pugtmp`. `Write` catches it, so the
caller never learns; the target keeps its previous content, and on a first save,
where there is none, the world is created and then lost. A direct write as a
fallback recovers it — this project's patch adds one after the logged failure,
so on a patched install that line marks a recovered write rather than a lost
one. The failure itself is still live on 1.3.1.3 (below); whether an unpatched
1.3 build still loses a first save is **unverified**. The same failure also
breaks `StandaloneFilesystem.Delete`, which is not a directory deletion at all:
it renames the file to `<path>.pugbackup` via `File.Move`, after deleting any
pre-existing backup — a soft delete of one file, and the generic remove for
every file the game and mods ask the filesystem layer to delete, not only
worlds. Unlike the two unguarded directory deletes above, this one is guarded:
`Delete` is wrapped in `try { } catch (IOException)` and logs `Delete failed: …`
rather than throwing. The caller would not learn of it either way — the delete
runs later, on the save queue's thread — and by then the game has already marked
the files gone (`Pug.Other:FilesystemManager:Delete:12`) and cleared the slot
(`Pug.Other:SaveManager:RemoveWorld:13`). So the symptom differs from the
loader's directory-delete failure too: a deleted world that disappears and is
back after the next launch, rather than a mod that fails to load. The catch is
narrower than it looks, though — `UnauthorizedAccessException` is not an
`IOException` and leaves `Delete`, as does `Rel2Abs`'s
`InvalidOperationException` for a path outside the root. On the main path the
save queue's own `catch (Exception)` stops it one frame up and logs `Exception
trying to write <path>: …` (`Pug.Other:FilesystemManager:WriteHandler:110-112`),
so the caller still never learns. The fix is the same shape as before: a hard
delete in place of the rename — one that also removes any existing `.pugbackup`
and swallows every exception without logging, so on a patched install a failed
delete leaves no line in the log at all.

Two things about patching the installed assemblies are worth knowing before
relying on it:

- **An update reverts every patched assembly it ships, and only those.** The
  patches live in the shipped DLLs, so an update that replaces one restores it
  to stock and its failures return. Until 2026-10-15 this read "every game
  update has reverted them"; the 1.3.0.6 server update replaced `Pug.Other`
  but left the patched `PugMod.Loader` and `modio.UnityPlugin` in place, while
  the 1.3.1.3 update replaced all three in both installations. So after an
  update, check each assembly rather than assuming all are stock or all are
  patched. Treat this as maintenance, not a one-time fix.
- **Each installation needs its own.** The client and the dedicated server are
  separate installations with separate copies of the same-named assemblies —
  and not identical copies: in 1.3.1.3 the server's `Pug.Other` differs from
  the client's in about 13,500 changed lines and its `PugMod.Loader` in the
  extraction path alone, so a patch has to find its target in each build
  separately. A server missing the Roslyn fix, on a host where the lookup fails,
  stops its load pass at the first mod whose compile hits it; on this host's
  server none of its mods compiled. The joining client then reports a protocol
  mismatch, not a compile failure — see [multiplayer and server](multiplayer-and-server.md) for why that
  surfaces as "Game version mismatch".

The same write failure goes on hitting files that already exist, and not at
random. A client log on this host from 2026-10-12 showed fifteen
`Write failed: Erfolg` lines, every one on a `.pugbackup` path — fourteen for a
character save `saves/<n>.json`, one for a `.mapparts.gzip`, which is either a
character's map of a world (`maps/<character>/<world>`) or a world's own
(`servermaps/<world>`); which of the two, that log no longer shows — while the
JSON configuration side files there (`ServerConfig.json`, `Admins.json`,
`prefs.json`) got their `.pugbackup` written. An earlier case on the same host
hit the client's cloud-conflict backups the same way (see [troubleshooting](troubleshooting.md)).
On the 1.3.1.3 dedicated server on 2026-12-17 the configuration files were among
the failures — `ServerConfig.json`, `Admins.json` and `PlayerBans.json` —
together with a world file, twenty times in one session. What separates the two
groups is **measured** on that same day across the client's 36 save files, by
the creation time a file keeps when it is rewritten in place and loses when
`Write`'s own replace puts a new file there: none of the 22 last rewritten in
place — the fallback's write, after a failure — had a `.pugbackup`, all 9 with a
`.pugbackup` had been written by the replace, and the other 5 had been written
only once, so their creation time cannot tell which write made them. The
server's `ServerConfig.json` still carries its creation date of 2026-08-10. So a
file without a backup fails on every write, and since the fallback writes in
place, it never gets one. The backup delete runs only when `File.Exists`
reports a backup, so this points at `File.Exists` reporting one that is not
there — which a debug build of the fallback on 1.2.1.3 also caught it doing, for
save files that did not exist; why it does so for some files and not others is
**unverified**. The fallback does not always land either: the server's
`Admins.json` kept its morning timestamp through three such failures that
evening, for a reason that is **unverified**. Until 2026-10-15 this paragraph
named `ServerConfig.json` and its siblings as the files that fail and said
worlds were unaffected; the first holds for the server and not for the client,
and the server's failing world file contradicts the second.

## Reading logs on a translated host

The client's `Player.log` and the dedicated server's `CoreKeeperServerLog.txt`
both grep directly under Wine — plain UTF-8 text with no NUL bytes, confirmed for
both on this host, the server's on 2026-12-17 — though both end their lines with
CRLF, which a pattern anchored with `$` has to allow for. How far that extends
beyond a Wine host is not recorded, and is **unverified**. Their Windows-side
error strings still arrive in the **host system's language**, though, which
produces the memorable case of a write failure whose error text is the locale's
word for success — `ERROR_SUCCESS` rendered as `Erfolg`. Match on the numeric
code, not on the message, where the line carries one: `Write failed` and
`Delete failed` do, the save queue's `Exception trying to write <path>: …` does
not.

Both processes write two different per-mod lines, and the difference comes from
the loader *stage* rather than from the build — see [multiplayer and server](multiplayer-and-server.md),
which has the forms and the pattern that finds them.
