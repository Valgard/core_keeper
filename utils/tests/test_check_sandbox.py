"""Tests for the build guard against code the game refuses to load.

Two kinds. The plain ones feed made-up bytes and a stubbed verifier, and pin what
the script decides: above all that "refused" and "could not check" never look
alike, because a guard that calls its own breakdown a pass is worse than none.

The others ask the installed game, and are skipped where there is none. They are
the ones that notice a game update: deny lists that no longer parse, a verifier
that takes other arguments, a second pass that is gone. The probes are one denied
reference each, next to code that is like it and passes.
"""

import json
import os
import re
import shutil
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import check_sandbox as cs
import new_mod as nm  # only for resolve_mods_dir(): the mods lie beside the MAIN checkout
import pytest

UTILS = Path(__file__).resolve().parent.parent
ROOT = nm.resolve_mods_dir()
ASSEMBLIES = ROOT / "CoreKeeperModSDK" / "Library" / "ScriptAssemblies"


# --- the deny lists, out of the game's data ---------------------------------


def _integer(value):
    return struct.pack("<i", value)


def _string(text):
    raw = text.encode()
    return _integer(len(raw)) + raw + b"\0" * (-len(raw) % 4)


def _group(deny, allow=(), default=0, regex=0):
    allowed = _integer(len(allow)) + b"".join(map(_string, allow))
    denied = _integer(len(deny)) + b"".join(map(_string, deny))
    return _integer(default) + allowed + denied + _integer(regex)


def game_data(check=1, groups=None, name="RoslynCSharpSettings", language=0, symbols=()):
    """Bytes as `resources.assets` holds them: other objects, then the settings."""
    if groups is None:
        groups = [
            _group(["UnityEditor.dll"]),
            _group(["System.IO.*", "System.Reflection.*"]),
            _group(["System.AppDomain"]),
            _group(["System.Type.GetType"]),
        ]
    flags = (0, 0, 3, 0, 0, 1, 0, 1, 1, 4, language, 0)  # ignoreCase ... targetPlatform
    references = _integer(1) + _string("UnityEngine.dll") + _integer(1) + b"\xff" * 12
    defined = _integer(len(symbols)) + b"".join(map(_string, symbols))
    return (
        b"\x01\x02\x03\x04" * 5
        + _string(name)
        + _integer(check)
        + _integer(0)
        + b"".join(groups)
        + b"".join(map(_integer, flags))
        + references
        + defined
        + b"more"
    )


def test_the_lists_are_read_in_order():
    """Every group keeps its own entries, whatever their lengths do to the alignment."""
    settings = cs.parse_settings(game_data())

    assert settings["securityCheckCode"] is True
    assert settings["assemblyReferences"]["denyEntries"] == ["UnityEditor.dll"]
    assert settings["namespaceReferences"]["denyEntries"] == ["System.IO.*", "System.Reflection.*"]
    assert settings["typeReferences"]["denyEntries"] == ["System.AppDomain"]
    assert settings["memberReferences"]["denyEntries"] == ["System.Type.GetType"]


def test_the_compiler_settings_are_read_past_everything_between():
    """They stand last, so a field miscounted on the way would show here."""
    settings = cs.parse_settings(game_data(symbols=["PUG", "CK"]))

    assert settings["allowOptimizeCode"] is False
    assert settings["allowUnsafeCode"] is False
    assert settings["languageVersion"] == 0
    assert settings["defineSymbols"] == ["PUG", "CK"]


@pytest.mark.parametrize(
    ("given", "said"),
    [({"check": 0}, "switched off"), ({"language": 900}, "C# version of its own")],
    ids=["check off", "another language version"],
)
def test_settings_that_leave_nothing_to_say_are_not_a_pass(tmp_path, given, said):
    """Both are possible settings, and with both this check would answer another question."""
    (tmp_path / "resources.assets").write_bytes(game_data(**given))

    with pytest.raises(cs.CannotCheckError, match=re.escape(said)):
        cs.settings_of(tmp_path)


@pytest.mark.parametrize(
    ("data", "said"),
    [
        (b"nothing of the kind" * 4, "holds no RoslynCSharpSettings"),
        (game_data(check=7), "does not know"),
        (game_data(groups=[_integer(0) + _integer(-5)]), "does not know"),
        (
            game_data(groups=[_group(["A.dll"]), _group([]), _group(["B"]), _group(["C"])]),
            "denies nothing under namespaceReferences",
        ),
        (game_data()[:60], "does not know"),
        (game_data() * 2, "more than one"),
    ],
    ids=["absent", "not a flag", "negative length", "empty list", "cut off", "twice"],
)
def test_data_that_cannot_be_the_lists_is_not_a_pass(data, said):
    """A layout changed by a game update must be reported, not read as "nothing is denied"."""
    with pytest.raises(cs.CannotCheckError, match=said):
        cs.parse_settings(data)


# --- where the game is ------------------------------------------------------


def _install(game, data="CoreKeeper_Data"):
    (game / data / "Managed").mkdir(parents=True)
    return game / data


def test_game_dir_wins_over_the_bottle(tmp_path):
    """CK_GAME_DIR names the install itself, so it outranks the bottle variables."""
    data = _install(tmp_path / "game")

    assert (
        cs.game_data_dir({"CK_GAME_DIR": str(tmp_path / "game"), "CK_BOTTLE_PATH": "/nowhere"})
        == data
    )


def test_the_bottle_leads_to_the_game(tmp_path):
    """The variable install-macos.sh uses is enough to find the game."""
    data = _install(tmp_path / cs.STEAM_GAME)

    assert cs.game_data_dir({"CK_BOTTLE_PATH": str(tmp_path)}) == data


def test_a_relative_game_dir_is_the_callers(tmp_path):
    """Unity runs in the SDK's folder, so a publish would look for it there."""
    data = _install(tmp_path / "game")

    assert cs.game_data_dir({"CK_GAME_DIR": "game", "MOD_CALLER_CWD": str(tmp_path)}) == data


def test_no_game_is_said_with_the_remedy(tmp_path):
    """Without a game the message names the variable that points to one."""
    with pytest.raises(cs.CannotCheckError, match="CK_GAME_DIR"):
        cs.game_data_dir({"CK_GAME_DIR": str(tmp_path)})


# --- the verifier's answer --------------------------------------------------


@pytest.fixture
def answer(monkeypatch, tmp_path):
    """Judge one assembly with a stand-in for the verifier that gives this answer."""
    managed = _install(tmp_path) / "Managed"
    mod = tmp_path / "SomeMod.dll"
    judged = [str(managed / cs.MUST_BE_REFUSED), str(mod)]

    def ask(*refused, code=0, extra=""):
        lines = [
            json.dumps({"assembly": path, "refused": verdict, "report": "why" if verdict else None})
            for path, verdict in zip(judged, refused, strict=False)
        ]
        done = subprocess.CompletedProcess([], code, "\n".join([*lines, extra]), "it broke")
        monkeypatch.setattr(cs.subprocess, "run", lambda *_, **__: done)
        return cs.verify([mod], managed.parent, {})

    return ask


def test_the_mods_verdict_is_passed_on(answer):
    """The game's own loader is judged along with it and is not part of the answer."""
    assert [verdict["refused"] for verdict in answer(True, False)] == [False]
    assert [verdict["refused"] for verdict in answer(True, True)] == [True]


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ({"refused": (False, False)}, "refuses nothing"),
        ({"refused": (True,)}, "did not judge"),
        ({"refused": (True, False), "code": 134}, "it broke"),
        ({"refused": (True, False), "extra": "{ not json"}, "not readable"),
    ],
    ids=["refuses nothing", "stopped early", "crashed at the end", "garbled"],
)
def test_a_verifier_that_did_not_do_its_work_is_not_a_pass(answer, given, said):
    """Each of these has an accepted mod in it, or would if it were taken at its word."""
    refused = given.pop("refused")

    with pytest.raises(cs.CannotCheckError, match=said):
        answer(*refused, **given)


# --- the verdict on a built mod ---------------------------------------------


MANIFEST = '{"name": "SomeMod", "skipSafetyChecks": false, "accessesExtraAssemblies": true}'


@pytest.fixture
def built(tmp_path):
    """A built mod's content folder, and the folder of compiled mods beside it."""
    content, others = tmp_path / "SomeMod", tmp_path / "mods"
    (content / "Scripts").mkdir(parents=True)
    others.mkdir()
    (content / "ModManifest.json").write_text(MANIFEST)
    (content / "Scripts" / "SomeMod.cs").write_text("class SomeMod { }")
    return content, others


def _verdicts(monkeypatch, tmp_path, *verdicts):
    monkeypatch.setattr(cs, "game_data_dir", lambda environ: tmp_path)
    monkeypatch.setattr(cs, "judge", lambda *_: list(verdicts))


ACCEPTED = {"refused": False, "report": None}
REFUSED = {"refused": True, "report": "first\n\nSystem.Reflection.MemberInfo"}


def test_accepted_code_passes(built, monkeypatch, tmp_path):
    """The everyday case."""
    _verdicts(monkeypatch, tmp_path, ACCEPTED)

    assert cs.check(*built, {})[0] == 0


@pytest.mark.parametrize("verdicts", [[REFUSED], [ACCEPTED, REFUSED]], ids=["scripts", "a DLL"])
def test_refused_code_fails_with_the_games_report(built, monkeypatch, tmp_path, capsys, verdicts):
    """The report is what leads to the line, so it must reach the person building."""
    _verdicts(monkeypatch, tmp_path, *verdicts)

    assert cs.main(["check_sandbox.py", *map(str, built)]) == 1
    said = capsys.readouterr().err
    assert "CompileFailed" in said
    assert "System.Reflection.MemberInfo" in said


def test_a_missing_game_is_neither_pass_nor_refusal(built, tmp_path):
    """The code of its own is what lets a publish stop where a build goes on."""
    code, message = cs.check(*built, {"CK_GAME_DIR": str(tmp_path / "none")})

    assert code == 3
    assert "NOT CHECKED" in message


def test_an_error_in_the_script_is_not_a_refusal(built, monkeypatch):
    """Python ends an uncaught error with 1, which the callers read as "refused"."""
    monkeypatch.setattr(cs, "game_data_dir", lambda environ: 1 / 0)

    code, message = cs.check(*built, {})
    assert code == 3
    assert "ZeroDivisionError" in message


def test_a_mod_without_the_games_references_is_not_a_pass(built, monkeypatch, tmp_path):
    """The compile here gives it all of them, the game only a short list."""
    (built[0] / "ModManifest.json").write_text('{"name": "SomeMod"}')
    _verdicts(monkeypatch, tmp_path, ACCEPTED)

    code, message = cs.check(*built, {})
    assert code == 3
    assert "accessesExtraAssemblies" in message


def test_a_mod_without_code_passes(built, monkeypatch, tmp_path):
    """Nothing to refuse, and nothing to ask the game about."""
    _verdicts(monkeypatch, tmp_path)

    assert cs.check(*built, {}) == (0, "  Sandbox: no code to verify")


def test_a_mod_that_skips_the_checks_is_not_verified(built, monkeypatch):
    """The game does not verify it either, and its code may well use System.IO."""
    (built[0] / "ModManifest.json").write_text('{"name": "SomeMod", "skipSafetyChecks": true}')
    monkeypatch.setattr(cs, "judge", lambda *_: pytest.fail("verified all the same"))

    code, message = cs.check(*built, {})
    assert code == 0
    assert "skipSafetyChecks" in message


@pytest.mark.parametrize(
    "manifest", [None, "{", "[]", "{}"], ids=["absent", "cut off", "a list", "no name"]
)
def test_a_folder_that_is_no_built_mod_is_not_a_pass(built, manifest):
    """Without the manifest nobody knows whether the game verifies this mod."""
    path = built[0] / "ModManifest.json"
    if manifest is None:
        path.rename(path.with_suffix(".elsewhere"))
    else:
        path.write_text(manifest)

    assert cs.check(*built, {})[0] == 3


def test_the_compile_sees_what_the_game_would(built, monkeypatch, tmp_path):
    """The game's own assemblies win over Unity's copies, and the Editor's stay out."""
    content, others = built
    managed = _install(tmp_path / "game") / "Managed"
    for path in (
        managed / "Pug.Other.dll",
        managed / "Unity.Entities.dll",
        content / "Shipped.dll",
    ):
        path.write_bytes(b"MZ")
    for name in (
        "Unity.Entities",
        "CoreLib",
        "CoreLib.Editor",
        "UnityEditor.UI",
        "SomeMod",
        "Shipped",
    ):
        (others / f"{name}.dll").write_bytes(b"MZ")
    seen = {}
    monkeypatch.setattr(
        cs,
        "compile_like_the_game",
        lambda sources, references, *_: seen.update(sources=sources, references=references),
    )
    monkeypatch.setattr(cs, "settings_of", lambda data_dir: {})
    monkeypatch.setattr(cs, "verify", lambda found, *_: [path.name for path in found])

    assert cs.judge(content, "SomeMod", others, managed.parent) == ["SomeMod.dll", "Shipped.dll"]
    assert [path.name for path in seen["sources"]] == ["SomeMod.cs"]
    assert seen["references"] == [
        managed / "Pug.Other.dll",
        managed / "Unity.Entities.dll",
        content / "Shipped.dll",
        others / "CoreLib.dll",
    ]


@pytest.mark.parametrize(
    ("listed", "chosen"),
    [
        (["9.0.100", "10.0.405", "11.0.101"], "11.0.101"),
        (["10.0.405", "9.0.100"], "10.0.405"),
        (["8.0.203", "12.0.100-preview.2"], "12.0.100-preview.2"),
    ],
)
def test_the_newest_sdk_compiles(monkeypatch, tmp_path, listed, chosen):
    """Newest by number, not by spelling, where 9 would come after 11."""
    for version in listed:
        (tmp_path / version / "Roslyn/bincore").mkdir(parents=True)
        (tmp_path / version / "Roslyn/bincore/csc.dll").write_bytes(b"MZ")
    lines = "\n".join(f"{version} [{tmp_path}]" for version in listed)
    monkeypatch.setattr(cs, "run", lambda *_: subprocess.CompletedProcess([], 0, lines, ""))

    assert cs.compiler() == tmp_path / chosen / "Roslyn/bincore/csc.dll"


def test_no_compiler_is_not_a_pass(monkeypatch):
    """A machine with the .NET runtime alone lists no SDK."""
    monkeypatch.setattr(cs, "run", lambda *_: subprocess.CompletedProcess([], 0, "", ""))

    with pytest.raises(cs.CannotCheckError, match=r"no \.NET SDK"):
        cs.compiler()


def test_a_missing_or_hung_program_is_not_a_pass(monkeypatch):
    """Both reach the caller as "could not check", with the program's name."""
    with pytest.raises(cs.CannotCheckError, match="the tool did not run"):
        cs.run(["/nowhere/dotnet"], "the tool")
    monkeypatch.setattr(cs, "TIMEOUT_SECONDS", 0.05)
    with pytest.raises(cs.CannotCheckError, match="the tool did not run"):
        cs.run(["sleep", "5"], "the tool")


def test_wrong_usage_has_its_own_code(capsys):
    """Distinct from a refusal and from a check that could not be made."""
    assert cs.main(["check_sandbox.py"]) == 2
    assert "usage" in capsys.readouterr().err


# --- build.sh and the publish helper ----------------------------------------


@pytest.mark.parametrize(("verdict", "exit_code"), [(0, 0), (1, 5), (2, 0), (3, 0), (127, 0)])
def test_build_sh_acts_on_the_verdict(tmp_path, verdict, exit_code):
    """Only a refusal ends the build, and it leaves nothing that could be installed by hand."""
    repo, sdk, shims = tmp_path / "repo", tmp_path / "sdk", tmp_path / "bin"
    (repo / "unity" / "SomeMod").mkdir(parents=True)
    (sdk / "Assets").mkdir(parents=True)
    shims.mkdir()
    unity = shims / "unity"
    unity.write_text(
        '#!/bin/sh\nmkdir -p "$MOD_INSTALL_PATH/$MOD_NAME"\n'
        'echo "{}" > "$MOD_INSTALL_PATH/$MOD_NAME/ModManifest.json"\n'
    )
    refused = tmp_path / "out" / "SomeMod.refused"
    (refused / "from an earlier build").mkdir(parents=True)
    python = shims / "python3"
    python.write_text(
        f'#!/bin/sh\ncase "$1" in */check_sandbox.py) exit {verdict} ;; esac\n'
        f'exec "{shutil.which("python3")}" "$@"\n'
    )
    for shim in (unity, python):
        shim.chmod(0o755)
    environ = os.environ | {
        "UNITY_BIN": str(unity),
        "SDK_PATH": str(sdk),
        "MOD_INSTALL_PATH": str(tmp_path / "out"),
        "MOD_NAME": "SomeMod",
        "SKIP_MACOS_INSTALL": "1",
        "PATH": f"{shims}:{os.environ['PATH']}",
    }

    done = subprocess.run(
        [str(UTILS / "build.sh"), str(repo)],
        env=environ,
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == exit_code, done.stdout + done.stderr
    assert ("Build complete" in done.stdout) is (exit_code == 0)
    assert done.stdout.splitlines()[-1].startswith("! NOT CHECKED") is (verdict not in (0, 1))
    assert (tmp_path / "out" / "SomeMod").is_dir() is (verdict != 1)
    left = [path.name for path in refused.iterdir()] if refused.is_dir() else []
    assert left == (["ModManifest.json.refused"] if verdict == 1 else [])


def test_upload_sh_starts_methods_that_exist():
    """The entry points carry the check in their names, so that an old copy has none to start."""
    started = set(re.findall(r"CLIPublishHelper\.(\w+) \\", (UTILS / "upload.sh").read_text()))
    source = (UTILS / "CLIPublishHelper.cs").read_text()
    entry_points = set(re.findall(r"public static void (\w+)\(\)", source))

    assert started == {"PublishVerified", "PublishSteamOnlyVerified"}
    assert started <= entry_points
    assert not entry_points & {"Publish", "PublishSteamOnly"}


def test_the_publish_helper_knows_the_same_code():
    """CLIPublishHelper tells "could not check" from "refused" by this number."""
    source = (UTILS / "CLIPublishHelper.cs").read_text()

    assert re.search(r"CouldNotCheck = 3;", source)
    assert "check_sandbox.py" in source


# --- against the installed game ---------------------------------------------


@pytest.fixture(scope="module")
def game():
    """The installed game's data folder, where the real checks can run."""
    if shutil.which("dotnet") is None:
        pytest.skip("dotnet is not installed")
    try:
        return cs.game_data_dir(os.environ)
    except cs.CannotCheckError as exc:
        pytest.skip(str(exc))


# Body of a class, and what the refusal must name -- None where the game accepts it.
PROBES = {
    "type_name": ("public static string F<T>() => typeof(T).Name;", "System.Reflection.MemberInfo"),
    "full_name": ("public static string F<T>() => typeof(T).FullName;", None),
    "quit": (
        "public static void F() => UnityEngine.Application.Quit();",
        "UnityEngine.Application.Quit",
    ),
    "file": ('public static bool F() => System.IO.File.Exists("x");', "System.IO.File"),
    "pinvoke": (
        '[System.Runtime.InteropServices.DllImport("x")] public static extern void F();',
        "PInvoke",
    ),
    "unread_local": (
        "public static void F() { try { G(); } catch (System.IO.IOException e) { } }"
        " static void G() { }",
        "System.IO.IOException",
    ),
    "debug_only": ('public static void F() => System.Diagnostics.Debug.WriteLine("x");', None),
    "editor_only": (
        '\n#if UNITY_EDITOR\npublic static bool F() => System.IO.File.Exists("x");\n#endif\n',
        None,
    ),
}


@pytest.fixture(scope="module")
def settings(game):
    """The installed game's settings."""
    return cs.settings_of(game)


@pytest.fixture(scope="module")
def probes(game, settings, tmp_path_factory):
    """The game's verdict on one small assembly per probe."""
    folder = tmp_path_factory.mktemp("probes")
    references = [
        game / "Managed" / f"{name}.dll"
        for name in ("mscorlib", "System", "netstandard", "UnityEngine.CoreModule")
    ]

    def compiled(name):
        source = folder / f"{name}.cs"
        source.write_text(f"public static class Probe {{ {PROBES[name][0]} }}\n")
        cs.compile_like_the_game([source], references, folder / f"{name}.dll", settings)
        return folder / f"{name}.dll"

    with ThreadPoolExecutor(3) as pool:
        assemblies = list(pool.map(compiled, PROBES))
    return dict(zip(PROBES, cs.verify(assemblies, game, settings), strict=True))


@pytest.mark.parametrize("name", PROBES)
def test_the_games_verdict_on_a_probe(probes, name):
    """Denied references are refused and named; code that is like them passes.

    `type_name` does not look like a denied reference at all, `quit` is refused only
    by the second pass, `unread_local` only in an unoptimised compile, and the last
    two would be refused if a symbol of Unity's were defined.
    """
    expected = PROBES[name][1]

    assert probes[name]["refused"] is (expected is not None), probes[name]["report"]
    if expected:
        assert expected in probes[name]["report"]


@pytest.mark.parametrize(
    ("code", "error"),
    [("class Broken { int F() => missing; }", "CS0103"), ("class required { }", "CS9029")],
    ids=["broken", "valid for Unity's C# 9 alone"],
)
def test_code_that_does_not_compile_is_not_a_pass(game, settings, tmp_path, code, error):
    """Nor is it a refusal: the reason may be this compile and not the game's."""
    source = tmp_path / "broken.cs"
    source.write_text(code)
    references = [game / "Managed" / "mscorlib.dll"]

    with pytest.raises(cs.CannotCheckError, match=error):
        cs.compile_like_the_game([source], references, tmp_path / "broken.dll", settings)


RESTRICTIONS = list(cs.GROUPS)


@pytest.mark.parametrize(
    ("groups", "base", "accepted"),
    [
        (RESTRICTIONS, "object", True),
        ([*RESTRICTIONS[:3], "attributeReferences", RESTRICTIONS[3]], "object", False),
        ([RESTRICTIONS[1], RESTRICTIONS[0], *RESTRICTIONS[2:]], "object", False),
        (RESTRICTIONS, "Base", False),
    ],
    ids=["as today", "a new group", "two swapped", "a base class"],
)
def test_a_changed_layout_is_noticed(game, settings, tmp_path, groups, base, accepted):
    """All groups look alike in the data, so only the game's classes can tell them apart.

    Stand-ins for the game's two assemblies, with nothing in them but the classes the
    layout is read from. Accepted, the verifier goes on and misses the rest of them.
    """
    managed = _install(tmp_path) / "Managed"
    fields = "".join(f"[SerializeField] Entry {name};" for name in groups)
    (tmp_path / "security.cs").write_text(
        "class SerializeField : System.Attribute { }\n"
        "namespace Trivial.CodeSecurity {\n"
        " public class Base { public int added; }\n"
        " class Entry { }\n"
        " public class CodeSecurityRestrictionsEntry { public int defaultBehaviour, allowEntries,"
        " denyEntries, useRegexMatch; }\n"
        f" public class CodeSecurityRestrictions : {base} {{ {fields}"
        " [SerializeField] bool ignoreCase; [SerializeField] bool allowPInvoke; } }\n"
    )
    names = (
        "securityCheckCode allowPInvoke securityRestrictions logDetail allowUnsafeCode"
        " allowOptimizeCode allowConcurrentCompile deterministic generateInMemory generateSymbols"
        " warningLevel languageVersion targetPlatform refeferences referenceAssets defineSymbols"
    )
    (tmp_path / "roslyn.cs").write_text(
        "namespace RoslynCSharp { public class RoslynCSharp { public int "
        f"{', '.join(names.split())}; }} }}"
    )
    references = [game / "Managed" / "mscorlib.dll"]
    for source, name in (("security", "Trivial.CodeSecurity"), ("roslyn", "RoslynCSharp")):
        target = managed / f"{name}.dll"
        cs.compile_like_the_game([tmp_path / f"{source}.cs"], references, target, settings)

    with pytest.raises(cs.CannotCheckError) as raised:
        cs.verify([], managed.parent, settings)
    assert ("is laid out differently now" in str(raised.value)) is not accepted, raised.value


# One with DOTS codegen and a dependency, one with a call that a newer language version
# finds ambiguous, and a small one.
@pytest.mark.parametrize(
    "name", ["ModSettingsMenu", "MapMarkersEnhanced", "SimpleCraftingPoolExtender"]
)
def test_an_installed_mod_of_ours_is_accepted(game, name):
    """The game loads it, so a refusal would be the guard's mistake.

    Unless a build rewrites the compiled mods meanwhile, or what is installed is a
    build of one's own that was never checked -- hence the subscribed copy first.
    """
    drive = next((path for path in game.parents if path.name == "drive_c"), None)
    cache = drive / "users/Public/mod.io/5289/mods" if drive else Path("/nowhere")
    installed = [
        path.parent
        for path in sorted(cache.glob("*/ModManifest.json"))  # a fake id starts with 9999
        if json.loads(path.read_text(encoding="utf-8-sig")).get("name") == name
    ]
    if not installed or not ASSEMBLIES.is_dir():
        pytest.skip(f"{name} is not installed here, or there is no built SDK clone")

    code, message = cs.check(installed[0], ASSEMBLIES, os.environ)
    assert (code, message) == (0, "  Sandbox: the game accepts this code")
