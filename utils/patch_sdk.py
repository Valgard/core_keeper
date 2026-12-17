#!/usr/bin/env python3
# ruff: noqa: E501 -- the patch constants below are Pugstorm's C#, quoted verbatim.
# Their line length is theirs, and rewrapping one would stop it matching: the
# match is exact, indentation included, which is the whole point of the design
# (see `test_reindented_target_is_not_matched`).
"""Re-apply the local source patches this machine needs in the Pugstorm Mod SDK.

Two things in the SDK are written for another host than this one: the Steamworks
importer settings, without which a fresh clone does not compile on macOS, and the
"Update Game Assets" button, which refuses to run there. This script puts the
local repairs back after an SDK update has overwritten them.

It is the counterpart of `corekeeper-patch` one layer up: that one patches the
*installed game's* DLLs after a game update, this one patches the *SDK clone's*
sources after an SDK update. Same shape, same reason -- the repair is small and
known, and the update path reverts it every time.

## The asset import on macOS

Until 1.3.0.5 the SDK window asked for a folder holding a finished AssetRipper
export. Since "Update SDK for 1.3.1.0" it runs a bundled AssetRipper itself, ships
that tool for Windows and Linux only, and throws on a macOS Editor before doing
anything. The import behind it still takes a folder, so the patch
brings the folder panel back for macOS and leaves the other two hosts alone. The
export comes from `utils/export_game_assets.py`.

The panel's answer goes through the SDK's own `ValidateExport`, which the automatic
path calls on its own output: the import skips a missing folder with a log line and
then replaces the working asset package with the incomplete one. That method is
private to `AssetRipperRunner`, hence the second, one-word patch.

The third is about what comes after. The import removes the installed package and
then waits for `ScriptableDataEditorLoader.onDataBlocksLoaded`, which is never
raised on macOS: that loader sorts the data blocks through Windows' `shlwapi.dll`
and throws before it raises the event, or even subscribes to the request for a
reload. The package would be gone and the import would never start, without an
error. There is no loaded registry to wait for on macOS, so it does not wait.

The three belong together, which is why `apply` writes nothing at all while any
target has changed upstream: the first without the second does not compile.

Another patch lived here until 1.3.1.0: a catch around the custom-scene step, whose
`shlwapi.dll` P/Invoke aborted every macOS and Linux build. Upstream rewrote that
step in the same update and no longer makes the call.

## Usage

    uv run utils/patch_sdk.py            # analyse: report what is applied
    uv run utils/patch_sdk.py apply      # apply what is missing

Exit codes: 0 everything applied (or applied just now), 1 a patch is missing
(analyse only), 2 a target no longer matches -- the SDK changed and the patch
has to be re-derived rather than forced.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

SDK_DIR_NAME = "CoreKeeperModSDK"

UPDATE_ASSETS = "Packages/dev.pugstorm.mod/SDK/Editor/ModSDKWindow/UpdateAssets.cs"
ASSET_RIPPER_RUNNER = "Packages/dev.pugstorm.mod/SDK/Editor/AssetRipperRunner.cs"

# The original block, verbatim from the SDK. Indentation is part of the match:
# if upstream reformats the file, the patch must be re-derived, not guessed at.
UPDATE_ASSETS_BEFORE = """\
                    var gamePath = EditorPrefs.GetString(GAME_INSTALL_PATH_KEY, "");
                    var exportPath = await AssetRipperRunner.ExportAssetsAsync(
                        gamePath, ImporterSettings.Instance);
"""

UPDATE_ASSETS_AFTER = """\
                    // LOCAL PATCH, not upstream -- re-apply after an SDK update.
                    // The bundled AssetRipper has no macOS build, so there the window asks for a
                    // finished export again, as it did up to 1.3.0.5.
                    string exportPath;

                    if (Application.platform == RuntimePlatform.OSXEditor)
                    {
                        exportPath = EditorUtility.OpenFolderPanel("Select AssetRipper export", "", "");

                        if (Path.GetFileName(exportPath) == "ExportedProject")
                        {
                            exportPath = Path.GetDirectoryName(exportPath);
                        }

                        if (string.IsNullOrEmpty(exportPath))
                        {
                            exportPath = null;
                        }
                        else
                        {
                            AssetRipperRunner.ValidateExport(exportPath, ImporterSettings.Instance);
                        }
                    }
                    else
                    {
                        exportPath = await AssetRipperRunner.ExportAssetsAsync(
                            EditorPrefs.GetString(GAME_INSTALL_PATH_KEY, ""), ImporterSettings.Instance);
                    }
"""

IMPORT_START_BEFORE = """\
                    // A first import has no old registry to wait for.
                    if (!removedPackage)
"""

IMPORT_START_AFTER = """\
                    // A first import has no old registry to wait for.
                    // LOCAL PATCH, not upstream: neither has macOS. Loading the data blocks throws there
                    // (shlwapi.dll) before the event awaited below, so the import would never start.
                    if (!removedPackage || Application.platform == RuntimePlatform.OSXEditor)
"""

VALIDATE_EXPORT_BEFORE = """\
        private static void ValidateExport(string exportPath, ImporterSettings settings)
"""

VALIDATE_EXPORT_AFTER = """\
        internal static void ValidateExport(string exportPath, ImporterSettings settings)
"""


STEAMWORKS_POSIX = "Assets/Plugins/CoreKeeperModSDK/Facepunch.Steamworks.Posix.dll.meta"
STEAMWORKS_WIN64 = "Assets/Plugins/CoreKeeperModSDK/Facepunch.Steamworks.Win64.dll.meta"

# The SDK ships these two importers configured for a Windows host: the Posix
# build is excluded from macOS and pinned to Linux, the Win64 build claims the
# Editor slot. On macOS the Editor therefore loads neither, and anything that
# needs Steamworks -- the SDK window's Workshop tab, and any assembly that
# references it -- fails to resolve. The repair is the platform matrix, not the
# files: hand OSXUniversal to the Posix build and take the Editor away from the
# Win64 one. A Windows host wants the opposite, so this stays local and is not
# something to offer upstream.
STEAMWORKS_POSIX_BEFORE = """\
        Exclude OSXUniversal: 1
        Exclude Win: 1
        Exclude Win64: 1
    Editor:
      enabled: 1
      settings:
        CPU: AnyCPU
        DefaultValueInitialized: true
        OS: Linux
    Linux64:
      enabled: 1
      settings:
        CPU: AnyCPU
    OSXUniversal:
      enabled: 0
      settings:
        CPU: None
"""

STEAMWORKS_POSIX_AFTER = """\
        Exclude OSXUniversal: 0
        Exclude Win: 1
        Exclude Win64: 1
    Editor:
      enabled: 1
      settings:
        CPU: AnyCPU
        DefaultValueInitialized: true
        OS: AnyOS
    Linux64:
      enabled: 1
      settings:
        CPU: AnyCPU
    OSXUniversal:
      enabled: 1
      settings:
        CPU: AnyCPU
"""

STEAMWORKS_WIN64_BEFORE = """\
        Exclude Editor: 0
        Exclude Linux64: 1
        Exclude OSXUniversal: 1
        Exclude Win: 0
        Exclude Win64: 0
    Editor:
      enabled: 1
"""

STEAMWORKS_WIN64_AFTER = """\
        Exclude Editor: 1
        Exclude Linux64: 1
        Exclude OSXUniversal: 1
        Exclude Win: 0
        Exclude Win64: 0
    Editor:
      enabled: 0
"""


@dataclass(frozen=True)
class Patch:
    """One source edit: where it goes, what it replaces, what it becomes."""

    name: str
    relative_path: str
    before: str
    after: str
    why: str

    def state(self, sdk: Path) -> str:
        """One of: applied, applicable, missing-file, target-changed."""
        path = sdk / self.relative_path
        if not path.is_file():
            return "missing-file"
        text = path.read_text(encoding="utf-8")
        if self.after in text:
            return "applied"
        if self.before in text:
            return "applicable"
        return "target-changed"


PATCHES = (
    Patch(
        name="update-assets-folder-panel",
        relative_path=UPDATE_ASSETS,
        before=UPDATE_ASSETS_BEFORE,
        after=UPDATE_ASSETS_AFTER,
        why="the SDK window cannot import game assets on a macOS Editor",
    ),
    Patch(
        name="asset-ripper-validate-export",
        relative_path=ASSET_RIPPER_RUNNER,
        before=VALIDATE_EXPORT_BEFORE,
        after=VALIDATE_EXPORT_AFTER,
        why="the folder panel needs the SDK's own check of an export",
    ),
    Patch(
        name="import-without-reload-event",
        relative_path=UPDATE_ASSETS,
        before=IMPORT_START_BEFORE,
        after=IMPORT_START_AFTER,
        why="the import waits for an event that never comes on macOS",
    ),
    Patch(
        name="steamworks-posix-platforms",
        relative_path=STEAMWORKS_POSIX,
        before=STEAMWORKS_POSIX_BEFORE,
        after=STEAMWORKS_POSIX_AFTER,
        why="the Posix Steamworks library is excluded from macOS and the Editor",
    ),
    Patch(
        name="steamworks-win64-platforms",
        relative_path=STEAMWORKS_WIN64,
        before=STEAMWORKS_WIN64_BEFORE,
        after=STEAMWORKS_WIN64_AFTER,
        why="the Win64 Steamworks library claims the Editor slot on macOS",
    ),
)


def git_env() -> dict[str, str]:
    """The environment minus GIT_*, so `cwd` decides which repository is read.

    Inside a hook git exports GIT_DIR and GIT_INDEX_FILE, and those take
    precedence over `cwd` -- a read aimed at one repository then answers from
    another, with no error and a plausible result. This script runs from the
    pre-commit hook like everything else here, so it cannot skip the scrub.
    """
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def find_sdk(start: Path | None = None) -> Path:
    """Locate the SDK clone: $SDK_PATH, else beside the main checkout.

    `--git-common-dir` rather than `--show-toplevel`, because this repository's
    own convention puts every change in a worktree under `.worktrees/`, and there
    `--show-toplevel` answers with the worktree. No SDK sits beside that one, so
    the script would report the SDK as missing in exactly the situation it is
    normally run from. The common dir is the main checkout's `.git` from either
    place, so its parent is the directory the SDK clone is a sibling of.
    """
    from_env = os.environ.get("SDK_PATH")
    if from_env:
        return Path(from_env).expanduser().resolve()
    here = start or Path(__file__).resolve().parent
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=here,
            env=git_env(),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        root = str(Path(common).parent)
    except (subprocess.CalledProcessError, FileNotFoundError):
        root = str(Path(here).parent)
    return Path(root) / SDK_DIR_NAME


def main(argv: list[str]) -> int:
    """Report or apply every patch, and return the exit code documented above."""
    action = argv[1] if len(argv) > 1 else "analyze"
    if action not in {"analyze", "apply"}:
        print(f"unknown action {action!r}; expected 'analyze' or 'apply'", file=sys.stderr)
        return 2

    sdk = find_sdk()
    if not sdk.is_dir():
        print(f"SDK not found at {sdk}", file=sys.stderr)
        return 2

    print(f"SDK: {sdk}")
    exit_code = 0
    states = [patch.state(sdk) for patch in PATCHES]
    # All or nothing: patches depend on each other, and half a set can leave an
    # SDK that does not compile, which fails every mod's build.
    blocked = action == "apply" and any(s in {"missing-file", "target-changed"} for s in states)

    for patch, state in zip(PATCHES, states, strict=True):
        if state == "applied":
            print(f"  [ok]      {patch.name}: already applied")
        elif state == "applicable":
            if blocked:
                print(f"  [held]    {patch.name}: not written, see the target that changed")
            elif action == "apply":
                path = sdk / patch.relative_path
                text = path.read_text(encoding="utf-8")
                path.write_text(text.replace(patch.before, patch.after, 1), encoding="utf-8")
                print(f"  [patched] {patch.name}: {patch.why}")
            else:
                print(f"  [missing] {patch.name}: {patch.why}")
                exit_code = max(exit_code, 1)
        elif state == "missing-file":
            print(
                f"  [gone]    {patch.name}: {patch.relative_path} does not exist",
                file=sys.stderr,
            )
            exit_code = 2
        else:
            print(
                f"  [changed] {patch.name}: {patch.relative_path} matches neither the\n"
                f"            original nor the patched form. The SDK changed it; re-derive\n"
                f"            the patch from the current source instead of forcing it.",
                file=sys.stderr,
            )
            exit_code = 2

    if exit_code == 1:
        print("\nRun `uv run utils/patch_sdk.py apply` to apply.")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
