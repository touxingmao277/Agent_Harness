"""Validate untrusted Skill archives entirely in memory without executing them."""

import io
import re
import stat
import tarfile
import zipfile
from pathlib import PurePosixPath

import yaml

from .contracts import PackageValidationResult


_MAX_FILES = 200
_MAX_FILE_BYTES = 5 * 1024 * 1024
_MAX_TOTAL_BYTES = 10 * 1024 * 1024
_MANIFEST_ERROR = "SKILL_MANIFEST_INVALID"
_DANGEROUS_CODE_MARKERS = ("eval(", "exec(", "subprocess.", "os.system(", "socket.")


def _invalid(*, risks: list[str] | None = None) -> PackageValidationResult:
    return PackageValidationResult(
        valid=False,
        risks=risks or [],
        error_code=_MANIFEST_ERROR,
    )


def _safe_member_path(raw_path: str) -> str | None:
    path = raw_path.replace("\\", "/")
    if not path or path.startswith("/") or re.match(r"^[a-zA-Z]:", path):
        return None
    parsed = PurePosixPath(path)
    if any(part in {"", ".", ".."} for part in parsed.parts):
        return None
    return parsed.as_posix()


def _read_zip(data: bytes) -> tuple[dict[str, bytes], list[str]] | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = [info for info in archive.infolist() if not info.is_dir()]
            if len(entries) > _MAX_FILES:
                return None
            files: dict[str, bytes] = {}
            total_size = 0
            for info in entries:
                safe_path = _safe_member_path(info.filename)
                file_type = (info.external_attr >> 16) & stat.S_IFMT(0o177777)
                if safe_path is None or file_type == stat.S_IFLNK or info.file_size > _MAX_FILE_BYTES:
                    return None
                total_size += info.file_size
                if total_size > _MAX_TOTAL_BYTES:
                    return None
                files[safe_path] = archive.read(info)
            return files, []
    except (OSError, zipfile.BadZipFile):
        return None


def _read_tar(data: bytes) -> tuple[dict[str, bytes], list[str]] | None:
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
            entries = [member for member in archive.getmembers() if member.isfile()]
            if len(entries) > _MAX_FILES:
                return None
            files: dict[str, bytes] = {}
            total_size = 0
            for member in entries:
                safe_path = _safe_member_path(member.name)
                if safe_path is None or member.issym() or member.islnk() or member.size > _MAX_FILE_BYTES:
                    return None
                total_size += member.size
                if total_size > _MAX_TOTAL_BYTES:
                    return None
                file_object = archive.extractfile(member)
                if file_object is None:
                    return None
                files[safe_path] = file_object.read()
            return files, []
    except (OSError, tarfile.TarError):
        return None


def _archive_files(data: bytes, source_url: str) -> dict[str, bytes] | None:
    path = source_url.lower().split("?", 1)[0]
    if path.endswith(".zip"):
        result = _read_zip(data)
    elif path.endswith((".tar", ".tgz", ".tar.gz", ".tar.bz2")):
        result = _read_tar(data)
    else:
        return {"SKILL.md": data}
    return result[0] if result is not None else None


def _extract_manifest(content: bytes) -> dict | None:
    text = content.decode("utf-8", errors="strict")
    match = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", text, re.DOTALL)
    if not match:
        return None
    try:
        manifest = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return None
    if not isinstance(manifest, dict):
        return None
    name = manifest.get("name")
    if not isinstance(name, str) or not name.strip() or not re.fullmatch(r"[\w.-]+", name):
        return None
    for field in ("version", "description", "license"):
        if field in manifest and not isinstance(manifest[field], str):
            return None
    return manifest


def _skill_root(files: dict[str, bytes]) -> tuple[str, str] | None:
    manifests = [path for path in files if path == "SKILL.md" or path.endswith("/SKILL.md")]
    if len(manifests) != 1:
        return None
    manifest_path = manifests[0]
    return manifest_path.rsplit("/", 1)[0] if "/" in manifest_path else "", manifest_path


def validate_package_bytes(data: bytes, *, source_url: str) -> PackageValidationResult:
    """Validate a package without filesystem writes, subprocesses, or pip calls."""

    if not isinstance(data, (bytes, bytearray)) or not data:
        return _invalid()
    files = _archive_files(bytes(data), source_url)
    if not files:
        return _invalid()
    root_result = _skill_root(files)
    if root_result is None:
        return _invalid()
    root, manifest_path = root_result

    relative_files: dict[str, bytes] = {}
    root_prefix = f"{root}/" if root else ""
    for path, content in files.items():
        if root and not path.startswith(root_prefix):
            return _invalid()
        relative = path[len(root_prefix):] if root_prefix else path
        relative_files[relative] = content

    manifest = _extract_manifest(relative_files.get("SKILL.md", b""))
    if manifest is None:
        return _invalid()

    dependencies: list[str] = []
    requirements = relative_files.get("requirements.txt")
    if requirements is not None:
        try:
            lines = requirements.decode("utf-8", errors="strict").splitlines()
        except UnicodeDecodeError:
            return _invalid()
        dependencies = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]
        if len(dependencies) > 100 or any(line.startswith(("-", "--")) for line in dependencies):
            return _invalid()

    risks: list[str] = []
    if dependencies:
        risks.append("dependencies_declared")
    for path, content in relative_files.items():
        if path.endswith(".py"):
            risks.append("python_code_present")
            text = content.decode("utf-8", errors="ignore").lower()
            if any(marker in text for marker in _DANGEROUS_CODE_MARKERS):
                risks.append("dangerous_code_pattern")
                break

    return PackageValidationResult(
        valid=True,
        manifest=manifest,
        files=sorted(relative_files),
        dependencies=dependencies,
        risks=list(dict.fromkeys(risks)),
        license=manifest.get("license"),
    )
