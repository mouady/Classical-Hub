import io
import os
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
import requests

from app.features.dataset.importers import (
    GitHubModelImporter,
    ModelImportError,
    ZipModelImporter,
    parse_github_url,
    safe_member_path,
)
from app.features.featuremodel.dataset_type import UVLDatasetType

pytestmark = pytest.mark.unit

VALID_UVL = b"features\n\tRoot\n"
INVALID_UVL = b"this is { not uvl\n"


def _zip(entries):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    buffer.seek(0)
    return buffer


def _importer(tmp_path):
    return ZipModelImporter(UVLDatasetType(), str(tmp_path / "temp"))


def _stored(tmp_path):
    folder = tmp_path / "temp"
    return sorted(os.listdir(folder)) if folder.exists() else []


def test_valid_zip_imports_models_and_reports_invalid_and_ignored_files(tmp_path):
    archive = _zip(
        {
            "model.uvl": VALID_UVL,
            "nested/deeper/other.UVL": VALID_UVL,
            "broken.uvl": INVALID_UVL,
            "README.md": b"# readme",
            "__MACOSX/._model.uvl": b"\x00\x05\x16\x07",
        }
    )

    report = _importer(tmp_path).import_archive(archive)

    assert report.imported == ["model.uvl", "other.UVL"]
    assert [item["file"] for item in report.rejected] == ["broken.uvl"]
    assert "The UVL has the following error" in report.rejected[0]["reason"]
    assert report.ignored == ["README.md", "__MACOSX/._model.uvl"]
    assert _stored(tmp_path) == ["model.uvl", "other.UVL"]


def test_zip_import_disambiguates_names_already_in_the_temp_folder(tmp_path):
    (tmp_path / "temp").mkdir()
    (tmp_path / "temp" / "model.uvl").write_bytes(VALID_UVL)
    archive = _zip({"a/model.uvl": VALID_UVL, "b/model.uvl": VALID_UVL})

    report = _importer(tmp_path).import_archive(archive)

    assert report.imported == ["model (1).uvl", "model (2).uvl"]
    assert _stored(tmp_path) == ["model (1).uvl", "model (2).uvl", "model.uvl"]


@pytest.mark.parametrize(
    "malicious_name",
    ["../evil.uvl", "a/../../evil.uvl", "/etc/evil.uvl", "..\\evil.uvl", "C:/evil.uvl", "C:\\evil.uvl"],
)
def test_zip_slip_entries_are_rejected_and_never_written(tmp_path, malicious_name):
    archive = _zip({malicious_name: VALID_UVL, "safe.uvl": VALID_UVL})

    report = _importer(tmp_path).import_archive(archive)

    assert report.imported == ["safe.uvl"]
    assert report.rejected == [{"file": malicious_name, "reason": "Unsafe path inside the archive"}]
    assert not (tmp_path / "evil.uvl").exists()
    assert _stored(tmp_path) == ["safe.uvl"]


def test_zip_bomb_entry_larger_than_the_file_limit_is_rejected_without_extracting(tmp_path):
    importer = _importer(tmp_path)
    importer.max_file_size = 1024
    archive = _zip({"bomb.uvl": b"\x00" * (1024 * 1024), "model.uvl": VALID_UVL})

    report = importer.import_archive(archive)

    assert report.imported == ["model.uvl"]
    assert report.rejected == [{"file": "bomb.uvl", "reason": "File exceeds the maximum size of 1 KB"}]
    assert _stored(tmp_path) == ["model.uvl"]


def test_zip_whose_unpacked_content_exceeds_the_total_limit_stops_extracting(tmp_path):
    importer = _importer(tmp_path)
    importer.max_total_size = len(VALID_UVL) * 2
    archive = _zip({"one.uvl": VALID_UVL, "two.uvl": VALID_UVL, "three.uvl": VALID_UVL})

    report = importer.import_archive(archive)

    assert report.imported == ["one.uvl", "two.uvl"]
    assert [item["file"] for item in report.rejected] == ["three.uvl"]
    assert "once unpacked" in report.rejected[0]["reason"]


def test_zip_with_too_many_entries_is_refused_as_a_whole(tmp_path):
    importer = _importer(tmp_path)
    importer.max_entries = 3
    archive = _zip({f"model{i}.uvl": VALID_UVL for i in range(4)})

    with pytest.raises(ModelImportError, match="more than 3 entries"):
        importer.import_archive(archive)
    assert _stored(tmp_path) == []


def test_zip_larger_than_the_archive_limit_is_refused(tmp_path):
    importer = _importer(tmp_path)
    importer.max_archive_size = 10

    with pytest.raises(ModelImportError, match="exceeds the maximum size"):
        importer.import_archive(_zip({"model.uvl": VALID_UVL}))


def test_file_that_is_not_a_zip_is_refused(tmp_path):
    with pytest.raises(ModelImportError, match="not a valid ZIP archive"):
        _importer(tmp_path).import_archive(io.BytesIO(b"definitely not a zip"))


def test_encrypted_entries_are_rejected(tmp_path):
    raw = bytearray(_zip({"secret.uvl": VALID_UVL}).getvalue())
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        position = raw.index(signature) + flag_offset
        raw[position] |= 0x1

    report = _importer(tmp_path).import_archive(io.BytesIO(bytes(raw)))

    assert report.rejected == [{"file": "secret.uvl", "reason": "Encrypted files are not supported"}]
    assert _stored(tmp_path) == []


def test_symlink_entries_are_rejected(tmp_path):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        link_info = ZipInfo("link.uvl")
        link_info.create_system = 3
        link_info.external_attr = (0o120777 << 16) | 0x10
        archive.writestr(link_info, "/etc/passwd")
        archive.writestr("good.uvl", VALID_UVL)
    buffer.seek(0)

    report = _importer(tmp_path).import_archive(buffer)

    assert report.imported == ["good.uvl"]
    assert report.rejected == [{"file": "link.uvl", "reason": "Symbolic links are not supported"}]
    assert _stored(tmp_path) == ["good.uvl"]


@pytest.mark.parametrize(
    "name, expected",
    [
        ("model.uvl", "model.uvl"),
        ("./a//b/model.uvl", "a/b/model.uvl"),
        ("a\\b\\model.uvl", "a/b/model.uvl"),
        ("../model.uvl", None),
        ("/model.uvl", None),
        ("D:model.uvl", None),
        ("", None),
        ("model\x00.uvl", None),
    ],
)
def test_safe_member_path_normalises_or_refuses_archive_paths(name, expected):
    assert safe_member_path(name) == expected


@pytest.mark.parametrize(
    "url, branch, folder, expected",
    [
        ("https://github.com/owner/repo", "", "", ("owner", "repo", "", "")),
        ("https://github.com/owner/repo.git", "", "", ("owner", "repo", "", "")),
        ("https://www.github.com/owner/repo/", "dev", "/models/", ("owner", "repo", "dev", "models")),
        ("https://github.com/owner/repo/tree/main/models/uvl", "", "", ("owner", "repo", "main", "models/uvl")),
        (
            "https://github.com/owner/repo/tree/main/models",
            "release/1.0",
            "other",
            ("owner", "repo", "release/1.0", "other"),
        ),
    ],
)
def test_parse_github_url_extracts_repository_branch_and_folder(url, branch, folder, expected):
    source = parse_github_url(url, branch, folder)

    assert (source.owner, source.repo, source.branch, source.folder) == expected


@pytest.mark.parametrize(
    "url, branch, folder, message",
    [
        ("https://gitlab.com/owner/repo", "", "", "github.com"),
        ("https://github.com.evil.example/owner/repo", "", "", "github.com"),
        ("git@github.com:owner/repo.git", "", "", "github.com"),
        ("file:///etc/passwd", "", "", "github.com"),
        ("https://github.com/owner", "", "", "must point to a repository"),
        ("https://github.com/own er/repo", "", "", "not valid"),
        ("https://github.com/../repo", "", "", "not valid"),
        ("https://user:pass@github.com/owner/repo", "", "", "github.com"),
        ("https://github.com:8443/owner/repo", "", "", "github.com"),
        ("https://github.com/owner/repo", "../main", "", "branch name is not valid"),
        ("https://github.com/owner/repo", "main;rm", "", "branch name is not valid"),
        ("https://github.com/owner/repo", "", "../secret", "folder path is not valid"),
    ],
)
def test_parse_github_url_refuses_unsupported_or_unsafe_input(url, branch, folder, message):
    with pytest.raises(ModelImportError, match=message):
        parse_github_url(url, branch, folder)


class _FakeResponse:
    def __init__(self, status_code=200, content=b""):
        self.status_code = status_code
        self._content = content

    def iter_content(self, chunk_size):
        for start in range(0, len(self._content), chunk_size):
            yield self._content[start : start + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeGitHub:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return self.response


def _zipball(entries, root="owner-repo-abc123"):
    return _zip({f"{root}/{name}": content for name, content in entries.items()}).getvalue()


def test_github_import_downloads_the_default_branch_zipball_and_imports_models(tmp_path):
    github = _FakeGitHub(
        _FakeResponse(content=_zipball({"model.uvl": VALID_UVL, "src/broken.uvl": INVALID_UVL, "README.md": b"readme"}))
    )

    report = GitHubModelImporter(_importer(tmp_path), http_get=github).import_repository(
        "https://github.com/owner/repo"
    )

    assert github.calls[0][0] == "https://api.github.com/repos/owner/repo/zipball"
    assert github.calls[0][1]["stream"] is True
    assert github.calls[0][1]["timeout"]
    assert report.imported == ["model.uvl"]
    assert [item["file"] for item in report.rejected] == ["src/broken.uvl"]
    assert report.ignored == ["README.md"]


def test_github_import_restricts_to_the_requested_branch_and_folder(tmp_path):
    github = _FakeGitHub(
        _FakeResponse(content=_zipball({"models/a.uvl": VALID_UVL, "models/sub/b.uvl": VALID_UVL, "c.uvl": VALID_UVL}))
    )

    report = GitHubModelImporter(_importer(tmp_path), http_get=github).import_repository(
        "https://github.com/owner/repo", branch="feature/x", folder="models"
    )

    assert github.calls[0][0] == "https://api.github.com/repos/owner/repo/zipball/feature/x"
    assert report.imported == ["a.uvl", "b.uvl"]
    assert report.rejected == []
    assert _stored(tmp_path) == ["a.uvl", "b.uvl"]


def test_github_import_reports_a_missing_folder(tmp_path):
    github = _FakeGitHub(_FakeResponse(content=_zipball({"model.uvl": VALID_UVL})))

    with pytest.raises(ModelImportError, match="folder 'missing' does not exist"):
        GitHubModelImporter(_importer(tmp_path), http_get=github).import_repository(
            "https://github.com/owner/repo", folder="missing"
        )


def test_github_import_reports_private_or_missing_repositories(tmp_path):
    github = _FakeGitHub(_FakeResponse(status_code=404))

    with pytest.raises(ModelImportError, match="not found"):
        GitHubModelImporter(_importer(tmp_path), http_get=github).import_repository("https://github.com/owner/nope")


def test_github_import_reports_other_http_errors(tmp_path):
    github = _FakeGitHub(_FakeResponse(status_code=403))

    with pytest.raises(ModelImportError, match="status 403"):
        GitHubModelImporter(_importer(tmp_path), http_get=github).import_repository("https://github.com/owner/repo")


def test_github_import_reports_network_failures(tmp_path):
    github = _FakeGitHub(error=requests.ConnectionError("boom"))

    with pytest.raises(ModelImportError, match="Could not reach GitHub"):
        GitHubModelImporter(_importer(tmp_path), http_get=github).import_repository("https://github.com/owner/repo")


def test_github_import_aborts_downloads_over_the_size_limit(tmp_path):
    importer = _importer(tmp_path)
    importer.max_archive_size = 100
    github = _FakeGitHub(_FakeResponse(content=b"x" * 1000))

    with pytest.raises(ModelImportError, match="exceeds the maximum size"):
        GitHubModelImporter(importer, http_get=github).import_repository("https://github.com/owner/repo")
    assert _stored(tmp_path) == []


def test_github_import_does_not_contact_github_for_invalid_urls(tmp_path):
    github = _FakeGitHub(_FakeResponse())

    with pytest.raises(ModelImportError):
        GitHubModelImporter(_importer(tmp_path), http_get=github).import_repository("https://example.com/owner/repo")
    assert github.calls == []
