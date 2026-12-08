"""Public raw upload behavior during a cooperating process's directory creation."""

import hashlib
import importlib.util
import os
from pathlib import Path

import pytest


_spec = importlib.util.spec_from_file_location(
    "raw_materials_contract_support", Path(__file__).resolve().parents[1] / "support/contracts.py",
)
_helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helper)
module = _helper.module


@pytest.mark.parametrize("query", [{"path": "specs/uploaded.md"},
                                     {"path": "docs-raw/specs/uploaded.md", "path_base": "knowledge-root"}])
def test_raw_file_lookup_accepts_manifest_and_legacy_paths(tmp_path, query):
    root = tmp_path / "knowledge-root"
    target = root / "docs-raw/specs/uploaded.md"
    target.parent.mkdir(parents=True)
    content = b"# Uploaded material\n"
    target.write_bytes(content)

    result, phase = module("panel").run(root, "raw-path", query)

    assert phase == "resolved"
    assert result == {"name": target.name, "path": "specs/uploaded.md", "kind": "file",
                      "size": len(content), "absolute_path": str(target)}
    assert target.read_bytes() == content


def test_raw_file_lookup_preserves_a_category_named_docs_raw(tmp_path):
    root = tmp_path / "knowledge-root"
    ordinary = root / "docs-raw/specs/a.md"
    nested = root / "docs-raw/docs-raw/specs/a.md"
    for target, body in ((ordinary, b"Ordinary source"), (nested, b"Nested category source")):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    listed, _ = module("panel").run(root, "raw-list", {"path": "docs-raw/specs"})
    legacy = listed["items"][0]["path"]
    assert legacy == "docs-raw/specs/a.md"
    original, _ = module("panel").run(root, "raw-path", {"path": legacy})
    manifest, _ = module("panel").run(root, "raw-path", {"path": legacy, "path_base": "knowledge-root"})
    assert Path(original["absolute_path"]).read_bytes() == b"Nested category source"
    assert Path(manifest["absolute_path"]).read_bytes() == b"Ordinary source"


@pytest.mark.parametrize("path", ["docs-raw/../outside.md", "docs-raw//specs/file.md",
                                 "docs-raw/.private/file.md"])
def test_manifest_raw_file_paths_keep_the_raw_directory_boundary(tmp_path, path):
    root = tmp_path / "knowledge-root"
    (root / "docs-raw").mkdir(parents=True)
    with pytest.raises(module("validation").ContractError, match="RAW_UNSAFE_PATH"):
        module("panel").run(root, "raw-path", {"path": path, "path_base": "knowledge-root"})


def test_raw_file_lookup_rejects_unknown_bases(tmp_path):
    with pytest.raises(module("validation").ContractError, match="RAW_INVALID_PATH_BASE"):
        module("panel").run(tmp_path, "raw-path", {"path": "specs/a.md", "path_base": "cwd"})


@pytest.mark.parametrize("path", ["docs-raw", "DOCS-RAW", "specs/docs-raw", "specs/Docs-Raw"])
def test_docs_raw_is_reserved_for_new_category_directories(tmp_path, path):
    root = tmp_path / "knowledge-root"
    (root / "docs-raw/specs").mkdir(parents=True)
    with pytest.raises(module("validation").ContractError, match="RAW_UNSAFE_PATH"):
        module("panel").run(root, "raw-mkdir", {"path": path})
    assert not (root / "docs-raw" / path).exists()


@pytest.mark.parametrize("category", ["docs-raw", "DOCS-RAW", "specs/docs-raw", "specs/Docs-Raw"])
def test_existing_reserved_categories_remain_readable_but_cannot_receive_uploads(tmp_path, category):
    root = tmp_path / "knowledge-root"
    directory = root / "docs-raw" / category
    directory.mkdir(parents=True)
    original = directory / "original.md"
    original.write_bytes(b"# Existing original\n")
    staged = tmp_path / "new.md"
    content = b"# New material\n"
    staged.write_bytes(content)
    materials = module("raw_materials")

    categories = materials.categories(root)
    assert category not in {row["id"] for row in categories}
    parent, _, name = category.rpartition("/")
    listed = materials.list_entries(root, parent, "", 100)
    row = next(row for row in listed if row["name"] == name)
    assert row["category"] is False
    resolved = materials.file_path(root, category + "/original.md", path_base="docs-raw")
    assert Path(resolved["absolute_path"]).read_bytes() == original.read_bytes()

    with pytest.raises(module("validation").ContractError, match="RAW_UNSAFE_PATH"):
        materials.mkdir(root, category + "/child")
    with pytest.raises(module("validation").ContractError, match="RAW_UNSAFE_PATH"):
        materials.save(root, {"path": category + "/new.md", "staged_path": str(staged)})
    with pytest.raises(module("validation").ContractError, match="INTAKE_CATEGORY_INVALID"):
        module("intake").save(root, {"category": category, "document_path": "new.md", "files": [{
            "path": "new.md", "staged_path": str(staged), "expected_size": len(content),
            "expected_sha256": hashlib.sha256(content).hexdigest(),
        }]})
    assert list(directory.iterdir()) == [original]


def test_existing_empty_reserved_directory_can_be_removed(tmp_path):
    root = tmp_path / "knowledge-root"
    (root / "docs-raw/docs-raw/child").mkdir(parents=True)
    assert module("raw_materials").rmdir(root, "docs-raw/child") == {"path": "docs-raw/child"}
    assert module("raw_materials").rmdir(root, "docs-raw") == {"path": "docs-raw"}


def test_reserved_category_name_does_not_restrict_original_filenames(tmp_path):
    root = tmp_path / "knowledge-root"
    (root / "docs-raw/specs").mkdir(parents=True)
    staged = tmp_path / "staged.md"
    staged.write_bytes(b"# An ordinary original\n")
    result = module("raw_materials").save(root, {"path": "specs/docs-raw.md", "staged_path": str(staged)})
    assert result["path"] == "specs/docs-raw.md"
    assert (root / "docs-raw/specs/docs-raw.md").read_bytes() == staged.read_bytes()


@pytest.mark.skipif(os.name != "nt", reason="Windows realpath prefix race")
def test_raw_save_handles_artifact_directory_created_during_lock_path_resolution(tmp_path, monkeypatch):
    import ntpath

    root = tmp_path / "knowledge-root"
    (root / "docs-raw/specs").mkdir(parents=True)
    staged = tmp_path / "staged.md"
    content = b"# Complete uploaded document\n"
    staged.write_bytes(content)
    target = root / "artifacts/raw-save.lock"
    original = ntpath._getfinalpathname

    def create_parent_after_missing_path(path):
        try:
            return original(path)
        except OSError as error:
            if str(path) == str(target) and error.winerror == 3:
                # A cooperating upload creates artifacts after the first
                # realpath miss, changing Windows' next error from 3 to 2.
                target.parent.mkdir(exist_ok=True)
            raise

    monkeypatch.setattr(ntpath, "_getfinalpathname", create_parent_after_missing_path)
    result, phase = module("panel").run(root, "raw-save", {
        "path": "specs/uploaded.md", "staged_path": str(staged),
        "expected_size": len(content), "expected_sha256": hashlib.sha256(content).hexdigest(),
    })
    assert phase == "saved"
    assert result["sha256"] == hashlib.sha256(content).hexdigest()
    assert (root / "docs-raw/specs/uploaded.md").read_bytes() == content
    assert [path.name for path in (root / "docs-raw/specs").iterdir()] == ["uploaded.md"]


def test_raw_save_refuses_an_artifact_directory_case_alias(tmp_path):
    root = tmp_path / "knowledge-root"
    (root / "docs-raw/specs").mkdir(parents=True)
    (root / "Artifacts").mkdir()
    staged = tmp_path / "staged.md"
    staged.write_bytes(b"# Upload\n")
    with pytest.raises(module("validation").ContractError, match="PATH_CASE_ALIAS"):
        module("panel").run(root, "raw-save", {
            "path": "specs/uploaded.md", "staged_path": str(staged),
        })
    assert list((root / "Artifacts").iterdir()) == []
    assert list((root / "docs-raw/specs").iterdir()) == []


def test_raw_save_refuses_linked_artifacts_without_writing_outside_root(tmp_path):
    root = tmp_path / "knowledge-root"
    (root / "docs-raw/specs").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (root / "artifacts").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks are unavailable")
    staged = tmp_path / "staged.md"
    staged.write_bytes(b"# Upload\n")
    with pytest.raises(module("validation").ContractError, match="PATH_ESCAPE"):
        module("panel").run(root, "raw-save", {
            "path": "specs/uploaded.md", "staged_path": str(staged),
        })
    assert list(outside.iterdir()) == []
    assert list((root / "docs-raw/specs").iterdir()) == []
