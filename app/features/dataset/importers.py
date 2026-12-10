import os
import posixpath
import re
import stat
import tempfile
from dataclasses import dataclass, field
from typing import BinaryIO, Callable, Optional
from urllib.parse import quote, urlsplit
from zipfile import BadZipFile, ZipFile, ZipInfo

import requests

from app.features.dataset.dataset_types import DatasetType

CHUNK_SIZE = 64 * 1024


def human_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size // (1024 * 1024)} MB"
    if size >= 1024:
        return f"{size // 1024} KB"
    return f"{size} bytes"


class ModelImportError(Exception):
    pass


@dataclass
class ImportReport:
    imported: list[str] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)

    def reject(self, name: str, reason: str) -> None:
        self.rejected.append({"file": name, "reason": reason})

    def as_dict(self) -> dict:
        return {"imported": self.imported, "rejected": self.rejected, "ignored": self.ignored}


def free_target(folder: str, filename: str) -> tuple[str, str]:
    base, ext = os.path.splitext(filename)
    candidate = filename
    index = 1
    while os.path.exists(os.path.join(folder, candidate)):
        candidate = f"{base} ({index}){ext}"
        index += 1
    return candidate, os.path.join(folder, candidate)


def store_validated_model(
    folder: str, filename: str, dataset_type: DatasetType, write: Callable[[str], None]
) -> tuple[Optional[str], list[str]]:
    os.makedirs(folder, exist_ok=True)
    stored_name, target = free_target(folder, filename)
    try:
        write(target)
        errors = dataset_type.validate(target)
    except Exception as exc:
        errors = [str(exc)]
    if errors:
        if os.path.exists(target):
            os.remove(target)
        return None, errors
    return stored_name, []


def safe_member_path(name: str) -> Optional[str]:
    if not name or "\x00" in name:
        return None
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        return None
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if not parts or ".." in parts:
        return None
    return "/".join(parts)


class _LimitExceeded(Exception):
    pass


class ZipModelImporter:
    max_archive_size = 50 * 1024 * 1024
    max_entries = 2000
    max_file_size = 10 * 1024 * 1024
    max_total_size = 100 * 1024 * 1024

    def __init__(self, dataset_type: DatasetType, temp_folder: str):
        self.dataset_type = dataset_type
        self.temp_folder = temp_folder

    def import_archive(self, archive: BinaryIO, subfolder: str = "", strip_root: bool = False) -> ImportReport:
        archive.seek(0, os.SEEK_END)
        if archive.tell() > self.max_archive_size:
            raise ModelImportError(f"The ZIP file exceeds the maximum size of {human_size(self.max_archive_size)}")
        archive.seek(0)

        try:
            zip_file = ZipFile(archive)
        except BadZipFile:
            raise ModelImportError("The file is not a valid ZIP archive")

        with zip_file:
            entries = zip_file.infolist()
            if len(entries) > self.max_entries:
                raise ModelImportError(f"The ZIP file contains more than {self.max_entries} entries")
            return self._extract_models(zip_file, entries, subfolder, strip_root)

    def _extract_models(self, zip_file: ZipFile, entries: list[ZipInfo], subfolder: str, strip_root: bool):
        report = ImportReport()
        prefix = f"{subfolder.strip('/')}/" if subfolder.strip("/") else ""
        extracted_total = 0

        for entry in entries:
            if entry.is_dir():
                continue
            path = safe_member_path(entry.filename)
            if path is None:
                report.reject(entry.filename, "Unsafe path inside the archive")
                continue
            if strip_root:
                path = path.split("/", 1)[1] if "/" in path else ""
                if not path:
                    continue
            if prefix and not path.startswith(prefix):
                continue
            relative = path[len(prefix) :]
            filename = posixpath.basename(relative)
            if relative.startswith("__MACOSX/") or not self.dataset_type.accepts(filename):
                report.ignored.append(relative)
                continue
            if entry.flag_bits & 0x1:
                report.reject(relative, "Encrypted files are not supported")
                continue
            if stat.S_ISLNK(entry.external_attr >> 16):
                report.reject(relative, "Symbolic links are not supported")
                continue
            if entry.file_size > self.max_file_size:
                report.reject(relative, f"File exceeds the maximum size of {human_size(self.max_file_size)}")
                continue
            if extracted_total + entry.file_size > self.max_total_size:
                report.reject(relative, f"Archive content exceeds {human_size(self.max_total_size)} once unpacked")
                continue

            written = {"bytes": 0}
            remaining_total = self.max_total_size - extracted_total
            stored_name, errors = store_validated_model(
                self.temp_folder,
                filename,
                self.dataset_type,
                lambda target: self._copy_member(zip_file, entry, target, written, remaining_total),
            )
            extracted_total += written["bytes"]
            if stored_name is None:
                report.reject(relative, "; ".join(errors))
            else:
                report.imported.append(stored_name)

        return report

    def _copy_member(self, zip_file: ZipFile, entry: ZipInfo, target: str, written: dict, remaining_total: int) -> None:
        limit = min(entry.file_size, self.max_file_size, remaining_total)
        with zip_file.open(entry) as source, open(target, "wb") as destination:
            while chunk := source.read(CHUNK_SIZE):
                written["bytes"] += len(chunk)
                if written["bytes"] > limit:
                    raise _LimitExceeded("Unpacked size does not match the size declared in the archive")
                destination.write(chunk)


_GITHUB_HOSTS = {"github.com", "www.github.com"}
_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")
_REF_PATTERN = re.compile(r"^[A-Za-z0-9_./-]+$")


@dataclass
class GitHubSource:
    owner: str
    repo: str
    branch: str = ""
    folder: str = ""

    def zipball_url(self) -> str:
        base = f"https://api.github.com/repos/{self.owner}/{self.repo}/zipball"
        return f"{base}/{quote(self.branch, safe='/')}" if self.branch else base


def parse_github_url(url: str, branch: str = "", folder: str = "") -> GitHubSource:
    parsed = urlsplit((url or "").strip())
    if (
        parsed.scheme not in ("http", "https")
        or (parsed.hostname or "").lower() not in _GITHUB_HOSTS
        or parsed.username
        or parsed.password
        or parsed.port
    ):
        raise ModelImportError("Only public repositories hosted on https://github.com are supported")

    segments = [segment for segment in parsed.path.split("/") if segment]
    if len(segments) < 2:
        raise ModelImportError("The URL must point to a repository: https://github.com/<owner>/<repo>")
    owner, repo = segments[0], segments[1].removesuffix(".git")
    if not _NAME_PATTERN.match(owner) or not _NAME_PATTERN.match(repo) or owner in (".", "..") or repo in (".", ".."):
        raise ModelImportError("The repository owner or name is not valid")

    url_branch, url_folder = "", ""
    if len(segments) > 3 and segments[2] == "tree":
        url_branch = segments[3]
        url_folder = "/".join(segments[4:])

    source = GitHubSource(
        owner=owner,
        repo=repo,
        branch=(branch or "").strip() or url_branch,
        folder=(folder or "").strip().strip("/") or url_folder,
    )
    if source.branch and (
        not _REF_PATTERN.match(source.branch) or any(part in ("", ".", "..") for part in source.branch.split("/"))
    ):
        raise ModelImportError("The branch name is not valid")
    if source.folder and safe_member_path(source.folder) is None:
        raise ModelImportError("The folder path is not valid")
    return source


class GitHubModelImporter:
    timeout = (5, 30)

    def __init__(self, zip_importer: ZipModelImporter, http_get: Optional[Callable] = None):
        self.zip_importer = zip_importer
        self.http_get = http_get or requests.get

    def import_repository(self, url: str, branch: str = "", folder: str = "") -> ImportReport:
        source = parse_github_url(url, branch, folder)
        with tempfile.TemporaryFile() as archive:
            self._download(source, archive)
            report = self.zip_importer.import_archive(archive, subfolder=source.folder, strip_root=True)
        if source.folder and not (report.imported or report.rejected or report.ignored):
            raise ModelImportError(f"The folder '{source.folder}' does not exist or is empty in the repository")
        return report

    def _download(self, source: GitHubSource, archive: BinaryIO) -> None:
        try:
            response = self.http_get(
                source.zipball_url(),
                stream=True,
                timeout=self.timeout,
                headers={"Accept": "application/vnd.github+json"},
            )
        except requests.RequestException as exc:
            raise ModelImportError(f"Could not reach GitHub: {exc.__class__.__name__}")

        with response:
            if response.status_code == 404:
                raise ModelImportError("Repository or branch not found, or the repository is not public")
            if response.status_code != 200:
                raise ModelImportError(f"GitHub answered with status {response.status_code}")
            downloaded = 0
            limit = self.zip_importer.max_archive_size
            try:
                for chunk in response.iter_content(CHUNK_SIZE):
                    if not chunk:
                        continue
                    downloaded += len(chunk)
                    if downloaded > limit:
                        raise ModelImportError(f"The repository exceeds the maximum size of {human_size(limit)}")
                    archive.write(chunk)
            except requests.RequestException as exc:
                raise ModelImportError(f"Download from GitHub failed: {exc.__class__.__name__}")
