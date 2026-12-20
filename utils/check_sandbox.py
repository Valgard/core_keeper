"""Fail a build whose code the game would refuse at load.

Why this exists: Core Keeper verifies every script mod when it loads it, against
deny lists of namespaces, types and members, and a mod that mentions one entry
does not load at all -- `CompileFailed`, and the mods that depend on it go down
with it. Unity knows nothing of that check: the denied types are ordinary .NET
types, so the build reports success, and the first sign is the next start of the
game. It takes one innocent expression. `typeof(T).Name` in a log line is enough,
because `Type.Name` is inherited from `System.Reflection.MemberInfo`.

Both passes of the check are the game's own code, run by `sandbox-verify.cs`, and
the deny lists and the compiler settings are read out of the installed game's
`resources.assets`. A game update that changes them is therefore in force with the
next build. What is written down here -- the order of the settings' fields, and the
C# version the game's compiler takes by default -- `sandbox-verify.cs` holds
against the game, and every run also verifies an assembly of the game that must be
refused, so a check that has stopped checking is noticed instead of believed. The
chapter on it is `docs/ck/sandbox.md`.

What is verified is the code the mod ships, compiled with the game's settings
against the game's assemblies and the other mods'. Unity's own assembly would not
do. It is optimised, which drops a denied type that only an unread local carries,
as in `catch (IOException e)`; and it has `UNITY_EDITOR` and `DEBUG` defined, whose
code the game never sees. DLLs that the mod ships are verified as they are, as the
game does.

Two differences to the game remain, so a pass is strong evidence and the log of a
real start is proof. Every compiled mod is at hand here, so a dependency that the
manifest does not declare is not missed. And the game rewrites some sources first:
it puts the bodies from the shipped `*.g.cs` in place of the originals. Both are
verified here, so nothing denied can hide in that step.

A mod whose manifest sets `skipSafetyChecks` is not verified: that flag switches
the game's check off (for a side-loaded mod, and for a published one that carries
the elevated-access tag).

When the check cannot run -- no game, no .NET, a list that no longer parses, code
that does not compile this way, an error in here -- that is said and returned as a
code of its own. What to do about it is the caller's: build.sh goes on, a publish
stops.

Usage:
    check_sandbox.py <built-mod-content-folder> <folder-of-compiled-mods>
                     The second is Unity's Library/ScriptAssemblies, for the mods
                     this one depends on.
Environment:
    CK_GAME_DIR     the game's install folder; by default the one in the CrossOver
                    bottle that CK_BOTTLE_PATH or CK_BOTTLE_NAME names
    MOD_CALLER_CWD  what a relative path in these is relative to
Exit codes: 0 fine or not applicable, 1 refused, 2 bad usage, 3 could not check.
"""

import json
import os
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

VERIFIER = Path(__file__).resolve().with_name("sandbox-verify.cs")
SETTINGS_NAME = "RoslynCSharpSettings"
GROUPS = ("assemblyReferences", "namespaceReferences", "typeReferences", "memberReferences")
STEAM_GAME = Path("drive_c/Program Files (x86)/Steam/steamapps/common/Core Keeper")
# The mod loader itself: full of System.IO and System.Reflection, and in every game.
MUST_BE_REFUSED = "PugMod.Loader.dll"
LANGUAGE = (
    "11.0"  # the default of the game's compiler; a newer one finds some of our calls ambiguous
)
TIMEOUT_SECONDS = 60  # for each .NET program; together they take a second or two


class CannotCheckError(Exception):
    """The check could not be made, which says nothing about the mod."""


class _Reader:
    """Reads the fields of a serialized MonoBehaviour in order: little-endian, 4-byte aligned."""

    def __init__(self, data: bytes, position: int):
        self.data = data
        self.position = position

    def flag(self) -> bool:
        value = self.integer()
        if value not in (0, 1):
            raise ValueError(f"expected 0 or 1, found {value}")
        return value == 1

    def integer(self) -> int:
        value = struct.unpack_from("<i", self.data, self.position)[0]
        self.position += 4
        return value

    def count(self, limit: int) -> int:
        value = self.integer()
        if not 0 <= value <= limit:
            raise ValueError(f"implausible length {value}")
        return value

    def string(self) -> str:
        length = self.count(4096)
        raw = self.data[self.position : self.position + length]
        self.position += length + -length % 4
        return raw.decode()

    def strings(self) -> list[str]:
        return [self.string() for _ in range(self.count(1000))]


def parse_settings(data: bytes) -> dict:
    """The game's settings for mod code, out of the bytes of a `resources.assets`.

    Unity writes the fields without their names, so the object is found by its own
    name and read in the order the class declares them. `sandbox-verify.cs` holds
    that order against the game's classes; here a changed layout only shows as a
    value that cannot be one, or as a list without entries.
    """
    marker = struct.pack("<i", len(SETTINGS_NAME)) + SETTINGS_NAME.encode()
    start = data.find(marker)
    if start < 0:
        raise CannotCheckError(f"the game's data holds no {SETTINGS_NAME}")
    if data.find(marker, start + 1) >= 0:
        raise CannotCheckError(f"the game's data holds more than one {SETTINGS_NAME}")
    reader = _Reader(data, start + len(marker) + -len(SETTINGS_NAME) % 4)
    try:
        settings: dict = {"securityCheckCode": reader.flag(), "allowPInvoke": reader.flag()}
        for group in GROUPS:
            settings[group] = {
                "defaultBehaviour": reader.count(1),
                "allowEntries": reader.strings(),
                "denyEntries": reader.strings(),
                "useRegexMatch": reader.flag(),
            }
        settings["ignoreCase"] = reader.flag()
        reader.flag()  # allowPInvoke once more; the game overwrites it with the one above
        reader.integer()  # logDetail
        settings["allowUnsafeCode"] = reader.flag()
        settings["allowOptimizeCode"] = reader.flag()
        for _ in ("allowConcurrentCompile", "deterministic", "generateInMemory", "generateSymbols"):
            reader.flag()
        reader.integer()  # warningLevel
        settings["languageVersion"] = reader.integer()
        reader.integer()  # targetPlatform
        reader.strings()  # references
        assets = reader.count(1000)
        reader.position += 12 * assets  # referenceAssets: a file and an object id each
        settings["defineSymbols"] = reader.strings()
    except (ValueError, struct.error) as exc:
        raise CannotCheckError(
            f"{SETTINGS_NAME} has a layout this script does not know: {exc}"
        ) from exc
    empty = [group for group in GROUPS if not settings[group]["denyEntries"]]
    if empty:
        raise CannotCheckError(
            f"{SETTINGS_NAME} denies nothing under {', '.join(empty)}, "
            "which is more likely misread than true"
        )
    return settings


def settings_of(data_dir: Path) -> dict:
    """The settings of the installed game, where they leave this script something to do."""
    try:
        settings = parse_settings((data_dir / "resources.assets").read_bytes())
    except OSError as exc:
        raise CannotCheckError(f"cannot read the game's data: {exc}") from exc
    if not settings["securityCheckCode"]:
        raise CannotCheckError("the game's own check is switched off, or its settings are misread")
    if settings["languageVersion"]:
        raise CannotCheckError("the game asks for a C# version of its own; this script knows one")
    settings["defaultLanguage"] = LANGUAGE
    return settings


def game_data_dir(environ) -> Path:
    """The installed game's data folder: `CoreKeeper_Data`, or a dedicated server's counterpart."""
    if environ.get("CK_GAME_DIR"):
        game = Path(environ["CK_GAME_DIR"])
    else:
        bottles = Path.home() / "Library/Application Support/CrossOver/Bottles"
        bottle = environ.get("CK_BOTTLE_PATH") or bottles / (
            environ.get("CK_BOTTLE_NAME") or "Core Keeper"
        )
        game = Path(bottle) / STEAM_GAME
    game = Path(environ.get("MOD_CALLER_CWD") or Path.cwd(), game)
    found = sorted(path.parent for path in game.glob("*_Data/Managed") if path.is_dir())
    if not found:
        raise CannotCheckError(f"no Core Keeper at {game} (set CK_GAME_DIR to its install folder)")
    return found[0]


def run(command: list, what: str) -> subprocess.CompletedProcess:
    """Run a .NET program, whatever its exit code."""
    try:
        return subprocess.run(
            list(map(str, command)),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CannotCheckError(f"{what} did not run: {exc}") from exc


def compiler() -> Path:
    """The C# compiler of the newest installed .NET SDK."""
    listed = run(["dotnet", "--list-sdks"], "dotnet").stdout
    sdks = re.findall(r"^(\d+(?:\.\d+)+)\S* \[(.+)\]$", listed, re.MULTILINE)
    for version, folder in sorted(sdks, key=lambda sdk: [int(n) for n in sdk[0].split(".")])[::-1]:
        for path in Path(folder).glob(f"{version}*/Roslyn/bincore/csc.dll"):
            return path
    raise CannotCheckError("no .NET SDK with a C# compiler is installed")


def compile_like_the_game(sources, references, target: Path, settings: dict) -> None:
    """Compile shipped sources into `target`, with the game's settings."""
    options = ["-nologo", "-noconfig", "-nostdlib+", "-target:library", "-debug:portable"]
    options += [f"-langversion:{LANGUAGE}", "-nowarn:1701,1702"]
    options += ["-optimize" + ("+" if settings["allowOptimizeCode"] else "-")]
    options += ["-unsafe" + ("+" if settings["allowUnsafeCode"] else "-")]
    options += [f"-define:{symbol}" for symbol in settings["defineSymbols"]]
    response = target.with_suffix(".rsp")
    response.write_text(
        "\n".join(
            [
                *options,
                f'-out:"{target}"',
                *(f'-r:"{path}"' for path in references),
                *(f'"{path}"' for path in sources),
            ]
        )
    )
    done = run(["dotnet", compiler(), f"@{response}"], "the C# compiler")
    if done.returncode:
        lines = (done.stdout + done.stderr).splitlines()
        errors = [line for line in lines if re.search(r"\berror\b", line)] or lines
        raise CannotCheckError(
            "the shipped code does not compile against the installed game, "
            "where the game's own compiler would likely fail too:\n    " + "\n    ".join(errors[:5])
        )


def verify(assemblies: list[Path], data_dir: Path, settings: dict) -> list[dict]:
    """The game's verdict on each assembly: `refused`, and the `report` it would log."""
    managed = data_dir / "Managed"
    judged = [managed / MUST_BE_REFUSED, *assemblies]
    with tempfile.TemporaryDirectory(prefix="ck-sandbox-") as work:
        restrictions = Path(work) / "restrictions.json"
        restrictions.write_text(json.dumps(settings))
        command = ["dotnet", VERIFIER, "--", managed, restrictions, *judged]
        done = run(command, "the verifier")
    lines = (done.stderr.strip() or done.stdout.strip() or "no output").splitlines()
    said = "\n    ".join(lines[:8])
    if done.returncode:
        raise CannotCheckError(f"the verifier failed: {said}")
    try:
        verdicts = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
    except ValueError as exc:
        raise CannotCheckError(f"the verifier's answer is not readable: {said}") from exc
    if [verdict.get("assembly") for verdict in verdicts] != list(map(str, judged)):
        raise CannotCheckError(f"the verifier did not judge what it was given: {said}")
    if not verdicts[0]["refused"]:
        raise CannotCheckError(f"the verifier accepts {MUST_BE_REFUSED}, so it refuses nothing")
    return verdicts[1:]


def manifest_of(content_dir: Path) -> dict:
    """The built mod's manifest, which names the mod and may switch the game's check off."""
    try:
        manifest = json.loads((content_dir / "ModManifest.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise CannotCheckError(f"cannot read the built mod's manifest: {exc}") from exc
    if not isinstance(manifest, dict) or not manifest.get("name"):
        raise CannotCheckError(f"{content_dir / 'ModManifest.json'} is not a mod's manifest")
    return manifest


def judge(content_dir: Path, name: str, others: Path, data_dir: Path) -> list[dict]:
    """The game's verdicts on a built mod: its scripts first, then every DLL it ships."""
    sources = sorted((content_dir / "Scripts").rglob("*.cs"))
    shipped = sorted(content_dir.rglob("*.dll"))
    game = sorted((data_dir / "Managed").glob("*.dll"))
    known = {path.name for path in [*game, *shipped]} | {f"{name}.dll"}
    # The game references every mod loaded so far. Unity's folder also has the packages
    # the game ships itself, which must come from the game, and the Editor's assemblies.
    mods = [path for path in sorted(others.glob("*.dll")) if path.name not in known]
    mods = [path for path in mods if not re.search(r"^UnityEditor|\.Editor\b", path.stem)]
    settings = settings_of(data_dir)
    with tempfile.TemporaryDirectory(prefix="ck-sandbox-") as work:
        assemblies = list(shipped)
        if sources:
            compiled = Path(work) / f"{name}.dll"
            compile_like_the_game(sources, [*game, *shipped, *mods], compiled, settings)
            assemblies.insert(0, compiled)
        return verify(assemblies, data_dir, settings) if assemblies else []


def check(content_dir: Path, others: Path, environ) -> tuple[int, str]:
    """Return (exit code, message) for one built mod."""
    try:
        manifest = manifest_of(content_dir)
        if manifest.get("skipSafetyChecks"):
            return 0, "  Sandbox: not verified, the manifest sets skipSafetyChecks"
        verdicts = judge(content_dir, manifest["name"], others, game_data_dir(environ))
        if verdicts and not manifest.get("accessesExtraAssemblies"):
            raise CannotCheckError(
                "the manifest does not set accessesExtraAssemblies, so the game gives this code "
                "fewer references than this check did, and refuses a DLL outright"
            )
    except CannotCheckError as exc:
        return 3, f"  ! NOT CHECKED whether the game would refuse this mod's code: {exc}"
    except Exception as exc:  # left alone it would end as code 1, which says "refused"
        return 3, f"  ! NOT CHECKED, because check_sandbox.py itself failed: {exc!r}"
    refused = [verdict for verdict in verdicts if verdict["refused"]]
    if not refused:
        return 0, "  Sandbox: " + (
            "the game accepts this code" if verdicts else "no code to verify"
        )
    report = "\n".join(verdict["report"] for verdict in refused)
    return 1, (
        f"✗ the game would refuse {manifest['name']} at load (CompileFailed), "
        "though Unity built it.\n"
        + "".join(f"    {line}\n" for line in report.splitlines() if line.strip())
        + "  What is denied, and the usual ways around it: docs/ck/sandbox.md."
    )


def main(argv: list[str]) -> int:
    """CLI entry point; the callers turn a nonzero return into their own."""
    if len(argv) != 3:
        print(f"usage: {Path(argv[0]).name} <content-folder> <compiled-mods>", file=sys.stderr)
        return 2
    code, message = check(Path(argv[1]).resolve(), Path(argv[2]).resolve(), os.environ)
    print(message, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
