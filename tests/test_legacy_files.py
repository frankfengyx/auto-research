"""Legacy readers must retain the anchored-file boundary of the new file API."""
from pathlib import Path
import os

from fastapi.testclient import TestClient
import pytest

from autoresearch.app import create_app


@pytest.fixture(params=["references", "artifacts"])
def legacy_file(request, tmp_path):
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "Legacy file fixture"}).json()["id"]
        if request.param == "references":
            record = client.post(f"/api/projects/{pid}/references",
                                 files={"files": ("original.txt", b"PROJECT_ORIGINAL", "text/plain")}).json()[0]
        else:
            record = app.state.engine.add_artifact(pid, {"id": "fixture_run", "stage": "research"},
                                                   "Original", "PROJECT_ORIGINAL")
        path = app.state.store.project_dir(pid) / record["path"]
        yield app, client, path, f"/api/projects/{pid}/{request.param}/{record['id']}"


@pytest.mark.parametrize("replace_parent", [False, True])
def test_legacy_download_uses_open_descriptor_after_path_replacement(legacy_file, tmp_path, monkeypatch, replace_parent):
    app, client, path, endpoint = legacy_file
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / path.name).write_text("OUTSIDE_DUMMY_FIXTURE")
    original = app.state.engine.files.open_download
    opened = []

    def open_then_replace(pid, relative):
        stream = original(pid, relative)
        opened.append(stream)
        if replace_parent:
            path.parent.rename(path.parent.with_name("preserved-original-directory"))
            path.parent.symlink_to(outside, target_is_directory=True)
        else:
            path.unlink()
            path.symlink_to(outside / path.name)
        return stream

    monkeypatch.setattr(app.state.engine.files, "open_download", open_then_replace)
    response = client.get(endpoint + "/raw")
    assert response.status_code == 200, response.text
    assert response.content == b"PROJECT_ORIGINAL"
    assert len(opened) == 1 and opened[0].closed


def test_legacy_preview_and_download_reject_external_symlink(legacy_file, tmp_path):
    _, client, path, endpoint = legacy_file
    outside = tmp_path / "external.txt"
    outside.write_text("OUTSIDE_DUMMY_FIXTURE")
    path.unlink()
    path.symlink_to(outside)
    for url in (endpoint, endpoint + "/raw"):
        response = client.get(url)
        assert response.status_code == 400, response.text
        assert "OUTSIDE_DUMMY_FIXTURE" not in response.text


def test_upload_parent_replacement_cannot_redirect_binary_write(tmp_path, monkeypatch):
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "Upload race fixture"}).json()["id"]
        root = app.state.store.project_dir(pid)
        references = root / "references"
        preserved = root / "original-references"
        outside = tmp_path / "outside"
        outside.mkdir()
        original = os.link
        replacements = []

        def replace_parent_then_link(source, destination, **kwargs):
            if str(source).startswith(".upload-"):
                references.rename(preserved)
                references.symlink_to(outside, target_is_directory=True)
                replacements.append(destination)
            return original(source, destination, **kwargs)

        monkeypatch.setattr(os, "link", replace_parent_then_link)
        payload = b"\x00\xffBINARY_UPLOAD_FIXTURE"
        response = client.post(f"/api/projects/{pid}/references",
                               files={"files": ("data.bin", payload, "application/octet-stream")})
        assert response.status_code == 201, response.text
        assert len(replacements) == 1
        assert list(outside.iterdir()) == []
        assert (preserved / response.json()[0]["filename"]).read_bytes() == payload
        assert not list(preserved.glob(".upload-*"))


@pytest.mark.parametrize("leaf_kind", ["regular", "symlink", "directory"])
def test_binary_upload_does_not_replace_existing_leaf(tmp_path, leaf_kind):
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "Create-only upload fixture"}).json()["id"]
        root = app.state.store.project_dir(pid)
        path = root / "references/existing.bin"
        path.parent.mkdir()
        outside = tmp_path / "outside.bin"
        outside.write_bytes(b"OUTSIDE_ORIGINAL")
        if leaf_kind == "regular":
            path.write_bytes(b"EXISTING_ORIGINAL")
        elif leaf_kind == "symlink":
            path.symlink_to(outside)
        else:
            path.mkdir()
        with pytest.raises(FileExistsError):
            app.state.engine.files.create_binary(pid, "references/existing.bin", b"REPLACEMENT")
        assert outside.read_bytes() == b"OUTSIDE_ORIGINAL"
        if leaf_kind == "regular":
            assert path.read_bytes() == b"EXISTING_ORIGINAL"
        elif leaf_kind == "symlink":
            assert path.is_symlink()
        else:
            assert path.is_dir()
        assert not list(path.parent.glob(".upload-*"))
