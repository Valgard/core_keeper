"""Tests for the check that says whether the SDK will accept an export.

The export itself needs the game and AssetRipper. What can be wrong without either
is the verdict: a run that reports success for a folder the SDK then refuses.
"""

import export_game_assets as ega
import pytest


def complete_export(tmp_path):
    """An export folder holding every path the SDK requires or copies, empty."""
    assets = tmp_path / "ExportedProject" / "Assets"
    for path in [*ega.SDK_REQUIRES, *ega.SDK_EXPECTS]:
        target = assets / path
        if target.suffix:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
        else:
            target.mkdir(parents=True, exist_ok=True)
    return tmp_path, assets


def test_a_complete_export_passes(tmp_path):
    """Nothing to report when every path is there."""
    export, _ = complete_export(tmp_path)
    assert ega.verify_export(export) == ([], [])


@pytest.mark.parametrize("path", ega.SDK_REQUIRES)
def test_each_required_path_blocks(tmp_path, path):
    """The SDK refuses the folder for any one of them, so the script must too."""
    export, assets = complete_export(tmp_path)
    target = assets / path
    target.rmdir() if target.is_dir() else target.unlink()

    blocking, _ = ega.verify_export(export)
    assert len(blocking) == 1
    assert path in blocking[0]


def test_a_folder_the_import_skips_is_only_a_warning(tmp_path):
    """The import runs without it and leaves those assets out."""
    export, assets = complete_export(tmp_path)
    (assets / "Shader").rmdir()

    blocking, warnings = ega.verify_export(export)
    assert blocking == []
    assert len(warnings) == 1


def test_the_catalog_is_copied_from_the_game(tmp_path):
    """AssetRipper leaves it out, and the SDK refuses an export without it."""
    data = tmp_path / "CoreKeeper_Data"
    (data / "StreamingAssets/aa").mkdir(parents=True)
    (data / ega.ADDRESSABLES_CATALOG).write_bytes(b"catalog")

    ega.copy_catalog(data, tmp_path / "export")

    copied = tmp_path / "export/ExportedProject/Assets" / ega.ADDRESSABLES_CATALOG
    assert copied.read_bytes() == b"catalog"
