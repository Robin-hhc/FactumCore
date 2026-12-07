"""Only the two SDD delta documents enter codespec ingestion and patrol."""

import hashlib
from pathlib import Path
import sys

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "support"))
from contracts import module


def library_root(tmp_path):
    root = tmp_path / "library"
    for directory in ("docs-raw", "knowledge", "governance", "artifacts"):
        (root / directory).mkdir(parents=True)
    return root


def document(root, relative):
    target = root / "docs-raw" / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# Synthetic SDD document\n\nA documented requirement.\n", encoding="utf-8")
    return target


def observed_paths(root, **options):
    with module("catalog").Catalog(root) as catalog:
        pending = module("ingest").observe(root, catalog, **options)
    return {row["path"] for row in pending}


def test_codespec_adopts_both_delta_documents_for_each_feature_without_changing_originals(tmp_path):
    root = library_root(tmp_path)
    allowed = {
        f"codespec/{feature}/sdd/{name}"
        for feature in ("roaming", "wifi-qos-2027")
        for name in ("delta-design.md", "delta-spec.md")
    }
    excluded = {
        "codespec/roaming/sdd/design.md", "codespec/roaming/sdd/spec.md",
        "codespec/roaming/sdd/tasks.md", "codespec/roaming/sdd/proposal.md",
        "codespec/roaming/README.md", "codespec/roaming/sdd/README.md",
        "codespec/README.md", "codespec/wifi-qos-2027/sdd/notes.md",
    }
    originals = [document(root, relative) for relative in allowed | excluded]
    before = {path: path.read_bytes() for path in originals}

    assert observed_paths(root) == {"docs-raw/" + relative for relative in allowed}
    assert {path: path.read_bytes() for path in originals} == before
    with module("catalog").Catalog(root) as catalog:
        assert {row["path"] for row in catalog.list_files(kind="raw")} == {
            "docs-raw/" + relative for relative in allowed
        }


@pytest.mark.parametrize("relative", [
    "codespec/delta-design.md",
    "codespec/sdd/delta-design.md",
    "codespec/roaming/delta-design.md",
    "codespec/roaming/design/delta-design.md",
    "codespec/roaming/subfeature/sdd/delta-design.md",
    "codespec/roaming/sdd/nested/delta-design.md",
    "codespec/roaming/sdd/delta-design.txt",
    "codespec/roaming/sdd/delta-spec.pdf.md",
    "codespec/roaming/sdd/delta-design-copy.md",
    "codespec/roaming/sdd/design.md",
    "codespec/roaming/sdd/spec.md",
    "codespec/roaming/sdd/tasks.md",
    "codespec/roaming/sdd/proposal.md",
])
def test_other_codespec_deliverables_and_near_matches_are_not_candidates(tmp_path, relative):
    root = library_root(tmp_path)
    original = document(root, relative)

    assert observed_paths(root) == set()
    assert original.is_file()
    with module("catalog").Catalog(root) as catalog:
        assert catalog.list_files(kind="raw") == []


@pytest.mark.parametrize("missing", [False, True])
@pytest.mark.parametrize("selection", [None, "id", "path"])
@pytest.mark.parametrize("reprocess", [False, True])
def test_previously_registered_excluded_deliverable_is_not_treated_as_deleted_or_reprocessed(
        tmp_path, missing, selection, reprocess):
    root = library_root(tmp_path)
    relative = "docs-raw/codespec/roaming/sdd/tasks.md"
    original = document(root, relative.removeprefix("docs-raw/"))
    with module("catalog").Catalog(root) as catalog:
        source = catalog.register("raw", relative, source_id="old-sdd-tasks")
        catalog.mark_processed(source["id"], hashlib.sha256(original.read_bytes()).hexdigest())
        before = catalog.get_file(source["id"])
        if missing:
            original.unlink()
        else:
            original.write_text("# Updated tasks\n\n- [ ] Another task.\n", encoding="utf-8")
        selected = {None: None, "id": source["id"], "path": relative}[selection]

        if selection is None:
            pending = module("ingest").observe(
                root, catalog, include_code=True, reprocess=reprocess)
            assert pending == []
        else:
            with pytest.raises(module("validation").ContractError) as raised:
                module("ingest").observe(
                    root, catalog, selected=selected, include_code=True, reprocess=reprocess)
            assert raised.value.code == "SOURCE_EXCLUDED_FROM_SCAN"
        assert catalog.get_file(source["id"]) == before


@pytest.mark.parametrize("selected", [
    "docs-raw/codespec/roaming/sdd/delta-spec.md",
    "docs-raw/codespec/roaming",
    "codespec/roaming/sdd",
])
def test_explicit_codespec_file_and_directory_scan_prepare_only_a_delta_document(tmp_path, selected):
    root = library_root(tmp_path)
    expected = document(root, "codespec/roaming/sdd/delta-spec.md")
    document(root, "codespec/roaming/sdd/aaa-tasks.md")
    document(root, "codespec/roaming/aaa-proposal.md")
    document(root, "codespec/unrelated/sdd/delta-design.md")

    result, status = module("ingest").scan(root, {"source": selected})

    assert status == "prepared", result
    assert result["source"]["path"] == "docs-raw/codespec/roaming/sdd/delta-spec.md"
    assert result["source"]["change"] == "added"
    assert (root / result["source"]["original_ref"]).read_bytes() == expected.read_bytes()


def test_regular_categories_keep_recursive_scanning_and_navigation_is_ignored(tmp_path):
    root = library_root(tmp_path)
    allowed = {
        "features/roaming/requirements.md",
        "protocols/2027/80211/design.md",
        "custom-category/codespec/topic/sdd/tasks.md",
        "agent-notes/analysis.md",
        "specs/sdd/proposal.md",
    }
    for relative in allowed | {"features/README.md", "protocols/2027/README.md"}:
        document(root, relative)

    assert observed_paths(root) == {"docs-raw/" + relative for relative in allowed}


@pytest.mark.parametrize("selection", ["path", "id"])
def test_explicit_excluded_codespec_source_has_a_clear_diagnostic(tmp_path, selection):
    root = library_root(tmp_path)
    original = document(root, "codespec/roaming/sdd/tasks.md")
    relative = original.relative_to(root).as_posix()
    selected = relative
    if selection == "id":
        with module("catalog").Catalog(root) as catalog:
            selected = catalog.register("raw", relative, source_id="old-sdd-tasks")["id"]

    with pytest.raises(module("validation").ContractError) as raised:
        module("ingest").scan(root, {"source": selected})

    assert raised.value.code == "SOURCE_EXCLUDED_FROM_SCAN"
    assert not (root / ".build/task.json").exists()
    assert original.read_text(encoding="utf-8").startswith("# Synthetic SDD document")


def test_explicit_codespec_directory_with_only_excluded_documents_is_unchanged(tmp_path):
    root = library_root(tmp_path)
    document(root, "codespec/roaming/sdd/tasks.md")

    result, status = module("ingest").scan(root, {"source": "docs-raw/codespec/roaming"})

    assert status == "unchanged", result
    assert result["pending"] == 0
    assert not (root / ".build/task.json").exists()
