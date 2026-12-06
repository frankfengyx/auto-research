from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
from pathlib import Path
import stat
import threading

import pytest

from autoresearch.store import Store
from autoresearch.workspace import MAX_TEXT_BYTES, WorkspaceConflict, WorkspaceService, WorkspaceUploadTooLarge


@pytest.fixture
def workspace(tmp_path):
    store = Store(tmp_path / "data")
    store.put("project", {"id": "proj_one", "name": "Research", "goal": "Test the user's question",
                          "mode": "autonomous", "language": "zh"})
    return store, WorkspaceService(store), "proj_one"


def test_defaults_only_once_preserve_edits_deletions_and_legacy(workspace):
    store, service, pid = workspace
    base = store.project_dir(pid)
    (base / "memory").mkdir()
    (base / "memory/user.md").write_text("existing user experience")
    (base / "artifacts").mkdir()
    (base / "artifacts/failed.csv").write_text("attempt,result\nold,negative\n")
    service.ensure(pid)
    assert (base / "memory/user.md").read_text() == "existing user experience"
    assert (base / "skills/research/SKILL.md").is_file()
    (base / "skills/research/SKILL.md").write_text("custom guidance; no stages")
    (base / "memory/agent.md").unlink()
    (base / "RESEARCH.md").unlink()
    WorkspaceService(store).ensure(pid)
    assert (base / "skills/research/SKILL.md").read_text() == "custom guidance; no stages"
    assert not (base / "memory/agent.md").exists()
    assert not (base / "RESEARCH.md").exists()
    assert "negative" in (base / "artifacts/failed.csv").read_text()
    assert (store.root / "history" / pid / "initialized.json").is_file()
    assert not (base / "history").exists()


def test_english_templates_and_context_are_optional_paths(workspace):
    store, service, pid = workspace
    store.update(pid, language="en")
    service.ensure(pid)
    skill = service.read_file(pid, "skills/research/SKILL.md")["text"]
    assert "no required order" in skill
    assert "continue until the goal is met" in skill
    context = service.context(pid)
    assert "Mode: autonomous" in context and "Test the user's question" in context
    assert "memory/user.md" in context and "artifacts/" in context and "workspace/" in context
    assert ".autoresearch/context.json" in context and ".autoresearch/conversation.md" in context
    assert "checkpoint.json" in context
    assert "next_action" not in context


def test_directory_tracks_real_files_and_skips_internal_and_links(workspace, tmp_path):
    store, service, pid = workspace
    service.ensure(pid)
    base = store.project_dir(pid)
    for directory in ("references", "workspace/results", "logs", ".autoresearch", "node_modules/pkg"):
        (base / directory).mkdir(parents=True, exist_ok=True)
        (base / directory / "data.txt").write_text(directory)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside")
    (base / "escape.txt").symlink_to(outside)
    (base / "linked.txt").symlink_to(base / "memory/user.md")
    (base / "linked_dir").symlink_to(tmp_path)
    files = {f["path"]: f for f in service.list_files(pid)["files"]}
    assert files["references/data.txt"]["category"] == "reference"
    assert "workspace/results/data.txt" in files
    assert not {"escape.txt", "linked.txt", "logs/data.txt", ".autoresearch/data.txt", "node_modules/pkg/data.txt"} & files.keys()
    (base / "fresh.md").write_text("created by an agent without a DB record")
    assert "fresh.md" in {f["path"] for f in service.list_files(pid)["files"]}
    assert files["memory/user.md"]["editable"] is True


def test_native_skill_folders_are_editable_and_tracked_without_auth_state(workspace):
    store, service, pid = workspace
    service.ensure(pid)
    base = store.project_dir(pid)
    for root in (".agents", ".codex"):
        path = f"{root}/skills/my-research/SKILL.md"
        result = service.write_file(pid, path, "My editable native guidance", None)
        assert service.read_file(pid, path)["text"] == result["text"]
        assert service.versions(pid, path)["versions"][0]["actor"] == "user"
        (base / path).write_text("Agent improved the guidance")
        (base / root / "auth.json").write_text("private-account-state")
        (base / root / "skills/my-research/.env").write_text("private-key")
        for private in (f"{root}/auth.json", f"{root}/skills/my-research/.env"):
            with pytest.raises(ValueError):
                service.read_file(pid, private)
    assert service.capture(pid, "agent", "run_native")["captured"] == 2
    files = {f["path"]: f for f in service.list_files(pid)["files"]}
    for root in (".agents", ".codex"):
        path = f"{root}/skills/my-research/SKILL.md"
        assert files[path]["editable"] and files[path]["category"] == "skill"
        assert service.versions(pid, path)["versions"][0]["run_id"] == "run_native"
        assert f"{root}/auth.json" not in files
        assert f"{root}/skills/my-research/.env" not in files


def test_binary_upload_streams_bounded_chunks_and_cleans_failed_upload(workspace):
    store, service, pid = workspace
    data = b"large input" * 300000
    class BoundedReader(BytesIO):
        def read(self, size=-1):
            assert 0 < size <= 1024 * 1024
            return super().read(size)
    measured = service.create_binary_stream(pid, "references/stream.bin", BoundedReader(data))
    assert measured == {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    assert (store.project_dir(pid) / "references/stream.bin").read_bytes() == data
    with pytest.raises(WorkspaceUploadTooLarge, match="configured limit"):
        service.create_binary_stream(pid, "references/too-big.bin", BoundedReader(data), 1024)
    root = store.project_dir(pid) / "references"
    assert not (root / "too-big.bin").exists() and not list(root.glob(".upload-*"))


@pytest.mark.parametrize("path", ["../outside", "/etc/passwd", "workspace/../../x", "a\\b", "./a", "a//b", ".git/config", "logs/run.jsonl", "checkpoint.json", "a\x00b"])
def test_paths_reject_traversal_and_internal_files(workspace, path):
    _, service, pid = workspace
    with pytest.raises(ValueError):
        service.read_file(pid, path)
    with pytest.raises(ValueError):
        service.write_file(pid, path, "changed", None)


def test_read_write_never_follow_file_or_parent_symlinks(workspace, tmp_path):
    store, service, pid = workspace
    service.ensure(pid)
    base = store.project_dir(pid)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file.txt").write_text("unchanged")
    (base / "escape").symlink_to(outside)
    (base / "escape.txt").symlink_to(outside / "file.txt")
    for path in ("escape/file.txt", "escape.txt"):
        with pytest.raises(ValueError):
            service.read_file(pid, path)
        with pytest.raises(ValueError):
            service.write_file(pid, path, "bad", None)
    assert (outside / "file.txt").read_text() == "unchanged"


def test_create_edit_history_and_optimistic_conflict(workspace):
    store, service, pid = workspace
    first = service.write_file(pid, "notes/method.md", "First method\n", None)
    second = service.write_file(pid, "notes/method.md", "修订方法\n", first["sha256"])
    assert second["sha256"] == hashlib.sha256("修订方法\n".encode()).hexdigest()
    with pytest.raises(WorkspaceConflict):
        service.write_file(pid, "notes/method.md", "stale overwrite", first["sha256"])
    assert service.read_file(pid, "notes/method.md")["text"] == "修订方法\n"
    versions = service.versions(pid, "notes/method.md")["versions"]
    assert len(versions) == 2 and all(v["actor"] == "user" for v in versions)
    assert service.read_version(pid, "notes/method.md", versions[-1]["id"])["text"] == "First method\n"
    assert not service.read_version(pid, "notes/method.md", versions[0]["id"])["editable"]
    assert list((store.root / "history" / pid).glob("*.txt"))


def test_two_editors_using_same_hash_do_not_overwrite_each_other(workspace):
    store, service, pid = workspace
    initial = service.write_file(pid, "notes.md", "initial", None)
    barrier = threading.Barrier(2)
    def save(text):
        barrier.wait()
        try:
            return WorkspaceService(store).write_file(pid, "notes.md", text, initial["sha256"])["text"]
        except WorkspaceConflict:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(save, ("editor one", "editor two")))
    assert outcomes.count("conflict") == 1
    assert service.read_file(pid, "notes.md")["text"] in {"editor one", "editor two"}
    assert len(service.versions(pid, "notes.md")["versions"]) == 2


def test_capture_tracks_guidance_changes_and_deletion_but_not_experimental_data(workspace):
    store, service, pid = workspace
    service.ensure(pid)
    base = store.project_dir(pid)
    initial = service.versions(pid, "memory/agent.md")["versions"][0]
    (base / "memory/agent.md").write_text("Rare failure applies only to parser v2; see workspace/evidence.txt")
    (base / "workspace").mkdir()
    (base / "workspace/evidence.txt").write_text("actual evidence")
    change = service.capture(pid, actor="agent", run_id="run_a")
    assert change["captured"] == 1
    versions = service.versions(pid, "memory/agent.md")["versions"]
    assert versions[0]["actor"] == "agent" and versions[0]["run_id"] == "run_a"
    assert versions[-1]["id"] == initial["id"]
    assert service.capture(pid, "agent", "run_b")["captured"] == 0
    assert service.versions(pid, "workspace/evidence.txt")["versions"] == []
    (base / "memory/agent.md").unlink()
    service.capture(pid, "user")
    deleted = service.versions(pid, "memory/agent.md")["versions"][0]
    assert deleted["deleted"] is True
    assert service.read_version(pid, "memory/agent.md", deleted["id"])["deleted"] is True
    service.ensure(pid)
    assert not (base / "memory/agent.md").exists()


def test_versions_cannot_be_read_from_another_path_or_project(workspace):
    store, service, pid = workspace
    service.ensure(pid)
    version = service.versions(pid, "memory/user.md")["versions"][0]
    with pytest.raises(FileNotFoundError):
        service.read_version(pid, "memory/agent.md", version["id"])
    store.put("project", {"id": "proj_other", "name": "Other", "goal": "", "language": "en"})
    with pytest.raises(FileNotFoundError):
        service.read_version("proj_other", "memory/user.md", version["id"])
    with pytest.raises(ValueError):
        service.read_version(pid, "memory/user.md", "../../outside")
    (store.root / "history" / pid / f"{version['id']}.txt").write_text("tampered")
    with pytest.raises(ValueError, match="integrity"):
        service.read_version(pid, "memory/user.md", version["id"])


def test_large_binary_and_pdf_files_remain_visible_but_are_not_text_editable(workspace):
    store, service, pid = workspace
    service.ensure(pid)
    base = store.project_dir(pid)
    (base / "large.txt").write_bytes(b"a" * (MAX_TEXT_BYTES + 1))
    (base / "binary.bin").write_bytes(b"\x00\xff\x01")
    (base / "paper.pdf").write_bytes(b"%PDF-1.7\nASCII PDF bytes\n")
    files = {f["path"]: f for f in service.list_files(pid)["files"]}
    for path in ("large.txt", "binary.bin", "paper.pdf"):
        assert path in files and not files[path]["editable"]
        result = service.read_file(pid, path)
        assert not result["previewable"] and not result["editable"]
        with pytest.raises(ValueError):
            service.write_file(pid, path, "oops", result["sha256"])
    assert service.read_file(pid, "large.txt")["sha256"] is None
    with pytest.raises(ValueError):
        service.write_file(pid, "too-large.md", "a" * (MAX_TEXT_BYTES + 1), None)


def test_editor_preserves_executable_mode_and_handles_empty_text(workspace):
    store, service, pid = workspace
    result = service.write_file(pid, "run.sh", "#!/bin/sh\necho old\n", None)
    path = store.project_dir(pid) / "run.sh"
    path.chmod(0o755)
    service.write_file(pid, "run.sh", "", result["sha256"])
    assert stat.S_IMODE(path.stat().st_mode) == 0o755
    assert service.read_file(pid, "run.sh")["text"] == ""


def test_listing_and_capture_are_bounded_without_inventing_deletions(workspace, monkeypatch):
    import autoresearch.workspace as module
    store, service, pid = workspace
    service.ensure(pid)
    before = service.versions(pid, "memory/user.md")["versions"]
    monkeypatch.setattr(module, "MAX_FILES", 1)
    assert service.list_files(pid)["truncated"] is True
    assert service.capture(pid, "agent")["truncated"] is True
    assert service.versions(pid, "memory/user.md")["versions"] == before


def test_capture_does_not_follow_replaced_memory_directory(workspace, tmp_path):
    store, service, pid = workspace
    service.ensure(pid)
    base = store.project_dir(pid)
    (base / "memory").rename(base / "old_memory")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "agent.md").write_text("outside text must not enter history")
    (base / "memory").symlink_to(outside)
    result = service.capture(pid, "agent")
    assert "memory/agent.md" in result["skipped"]
    latest = service.versions(pid, "memory/agent.md")["versions"][0]
    assert "outside text" not in service.read_version(pid, "memory/agent.md", latest["id"])["text"]


def test_special_files_are_rejected_without_blocking(workspace):
    import os
    store, service, pid = workspace
    service.ensure(pid)
    os.mkfifo(store.project_dir(pid) / "pipe")
    with pytest.raises(ValueError, match="regular"):
        service.read_file(pid, "pipe")
    assert "pipe" not in {f["path"] for f in service.list_files(pid)["files"]}


def test_download_descriptor_survives_path_replacement(workspace, tmp_path):
    store, service, pid = workspace
    service.write_file(pid, "download.txt", "original", None)
    stream = service.open_download(pid, "download.txt")
    path = store.project_dir(pid) / "download.txt"
    path.unlink()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside")
    path.symlink_to(outside)
    try:
        assert stream.read() == b"original"
    finally:
        stream.close()
    with pytest.raises(ValueError):
        service.open_download(pid, "download.txt")
