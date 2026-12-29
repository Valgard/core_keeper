"""Fail a build that ships a mod without the DOTS codegen its systems need.

Why this exists: a mod's DOTS system (`SystemAPI`, `Entities.ForEach`, …) is
compiled twice. Unity's source generators write the real method bodies into
`Temp/GeneratedCode/<Mod>/`, and ModBuilder copies that folder into the built
mod as `Scripts/Generated/*.g.cs`; the loader later swaps those bodies in for
the stubs in the mod's own source. But `Temp` starts empty in every batchmode
session, and the generators only run when Unity recompiles the assembly -- which
it does not do when no source changed since the last build. Such a build reports
success and ships the stubs alone, and the game throws "This method should have
been replaced by codegen" the first time the system runs.

The compiled assembly in `Library/ScriptAssemblies/` tells the two cases apart.
It is the output of the *last* compile, so after a build that did not recompile
it still contains the generated code while the built mod has none. That is
exactly the failure, detected without guessing from source text which constructs
trigger generation.

Two names serve as the sign of generated code, and neither is exact:

- `__AssignQueries` is a method the generator writes into a system that uses an
  entity query. It means a `.g.cs` is needed.
- `DOTSCompilerGenerated` is an attribute Unity's jobs post-processor adds to an
  assembly with jobs. Generated systems often bring jobs, but a mod with only
  hand-written jobs or RPCs would carry it too, need no `.g.cs`, and be failed
  here wrongly. No mod here is in that state.

Complete Tools has only the first, Mod Settings Menu only the second. By the
generator's source, a system whose only generated construct is `SystemAPI.Time`
leaves neither and passes unchecked; that case was never built.

Only `*.g.cs` counts as codegen. A mod may keep its own `Generated/` files
(`DevFlags.generated.cs`), which ship beside the codegen and are not it. A mod
file of its own named `*.g.cs` and shipped into `Scripts/Generated/` would be
mistaken for codegen; none does today.

A missing assembly does not fail the build: usually the assembly is not named
after MOD_NAME, which is worth a warning and not worth blocking every build of
that mod. An assembly that exists but cannot be read does fail it -- the check
cannot vouch for a build it could not look at.

The same rule is implemented in `DotsCodegen` in CLIPublishHelper.cs for the
publish path; test_check_dots_codegen.py pins the two to the same markers and
file pattern.

Usage:
    check_dots_codegen.py <compiled-assembly.dll> <built-mod-content-folder>
Exit codes: 0 fine or not applicable, 1 codegen missing, 2 bad usage.
"""

import sys
from pathlib import Path

MARKERS = (b"DOTSCompilerGenerated", b"__AssignQueries")
GENERATED_PATTERN = "*.g.cs"


def generated_files(content_dir: Path) -> list[Path]:
    """The codegen files the built mod ships, `Scripts/Generated/*.g.cs`."""
    return sorted((content_dir / "Scripts" / "Generated").glob(GENERATED_PATTERN))


def check(assembly: Path, content_dir: Path) -> tuple[int, str]:
    """Return (exit code, message) for one built mod."""
    if not assembly.exists():
        return 0, f"  ! codegen check skipped: compiled assembly not found at {assembly}"
    try:
        data = assembly.read_bytes()
    except OSError as exc:
        return 1, f"✗ codegen check failed: cannot read {assembly}: {exc}"

    if not any(marker in data for marker in MARKERS):
        return 0, "  DOTS codegen: none needed"

    files = generated_files(content_dir)
    if files:
        noun = "file" if len(files) == 1 else "files"
        return 0, f"  DOTS codegen: {len(files)} generated {noun} shipped"

    return 1, (
        f"✗ {assembly.name} contains DOTS codegen, but the built mod ships no "
        f"Scripts/Generated/*.g.cs under {content_dir}.\n"
        "  Unity did not recompile the mod this session, so its source generators did "
        "not run and the game would throw 'This method should have been replaced by "
        "codegen'.\n"
        "  Touch one of the mod's .cs files and build again."
    )


def main(argv: list[str]) -> int:
    """CLI entry point; build.sh turns a nonzero return into its own exit code."""
    if len(argv) != 3:
        print(f"usage: {Path(argv[0]).name} <assembly.dll> <content-folder>", file=sys.stderr)
        return 2
    code, message = check(Path(argv[1]), Path(argv[2]))
    print(message, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
