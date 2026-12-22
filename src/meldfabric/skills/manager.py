"""Discover and load individual Skills from shared directories and uploaded packages."""

from __future__ import annotations

import hashlib
import logging
import re
import stat
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from io import BytesIO
from lzma import LZMAError
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo
from zlib import error as ZlibError

import yaml
from strands.vended_plugins.skills import Skill

from meldfabric.config.models import SkillBinding, SkillSource, WorkspaceConfig
from meldfabric.errors import ConfigurationError
from meldfabric.runtime.logging import log_event, resource_name

_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MAX_SKILL_UPLOAD_BYTES = 10 * 1024 * 1024
_MAX_PACKAGE_ENTRIES = 512
_MAX_PACKAGE_BYTES = 32 * 1024 * 1024
_MANIFEST = PurePosixPath("SKILL.md")


def _archive_path(filename: str) -> PurePosixPath:
    if any(part in {"", ".", ".."} for part in filename.split("/")) or any(
        char in filename for char in ("\\", ":", "\0")
    ):
        raise ValueError("Skill package contains an invalid file path")
    return PurePosixPath(filename)


def _read_archive(archive: bytes) -> dict[PurePosixPath, bytes]:
    try:
        with ZipFile(BytesIO(archive)) as package:
            entries = package.infolist()
            if (
                len(entries) > _MAX_PACKAGE_ENTRIES
                or sum(item.file_size for item in entries) > _MAX_PACKAGE_BYTES
            ):
                raise ValueError("A Skill package can expand to at most 512 entries and 32 MiB")
            files: dict[PurePosixPath, bytes] = {}
            seen: set[PurePosixPath] = set()
            for entry in entries:
                path = _archive_path(entry.orig_filename.rstrip("/"))
                file_type = stat.S_IFMT(entry.external_attr >> 16)
                if file_type not in {0, stat.S_IFREG, stat.S_IFDIR} or path in seen:
                    raise ValueError("Skill package contains a special file or duplicate path")
                seen.add(path)
                if entry.is_dir() or path.parts[0] == "__MACOSX" or path.name == ".DS_Store":
                    continue
                files[path] = package.read(entry)

        if any(parent in files for path in files for parent in path.parents):
            raise ValueError("Skill package uses the same path for a file and a directory")
        return files
    except (
        BadZipFile,
        LZMAError,
        NotImplementedError,
        OSError,
        RuntimeError,
        ValueError,
        ZlibError,
    ) as exc:
        raise ConfigurationError(f"Invalid Skill package: {exc}") from exc


def _read_package(archive: bytes) -> tuple[str, dict[PurePosixPath, bytes]]:
    files = _read_archive(archive)
    if _MANIFEST not in files:
        roots = {path.parts[0] for path in files}
        if len(roots) == 1:
            root = PurePosixPath(next(iter(roots)))
            files = {path.relative_to(root): data for path, data in files.items()}
    if _MANIFEST not in files:
        raise ConfigurationError(
            "Include one SKILL.md at the ZIP root or in a single Skill directory"
        )
    try:
        name, _, _ = _read_metadata(files[_MANIFEST])
    except (ValueError, yaml.YAMLError) as exc:
        raise ConfigurationError(f"Invalid Skill package: {exc}") from exc
    return name, files


def _write_archive(files: dict[PurePosixPath, bytes]) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w") as package:
        for path, data in sorted(files.items()):
            package.writestr(ZipInfo(path.as_posix()), data, compress_type=ZIP_DEFLATED)
    return buffer.getvalue()


def _read_metadata(data: bytes) -> tuple[str, str, tuple[str, ...]]:
    if len(data) > MAX_SKILL_UPLOAD_BYTES:
        raise ValueError("SKILL.md exceeds the 10 MiB limit")
    match = _FRONTMATTER.match(data.decode("utf-8"))
    if match is None:
        raise ValueError("SKILL.md has no valid YAML frontmatter")
    metadata = yaml.safe_load(match.group(1))
    if not isinstance(metadata, dict):
        raise ValueError("SKILL.md frontmatter must be a mapping")
    name = metadata.get("name", "")
    description = metadata.get("description", "")
    if not isinstance(name, str) or len(name) > 64 or not _SKILL_NAME.fullmatch(name):
        raise ValueError("Skill name must be at most 64 lowercase letters, digits or hyphens")
    if not isinstance(description, str) or not description.strip():
        raise ValueError("Skill description must be non-empty text")
    raw_allowed = metadata.get("allowed-tools", [])
    if isinstance(raw_allowed, str):
        allowed_tools = tuple(raw_allowed.split())
    elif isinstance(raw_allowed, list):
        allowed_tools = tuple(str(item) for item in raw_allowed)
    else:
        raise ValueError("allowed-tools must be a string or list")
    return name, description.strip()[:1024], allowed_tools


@dataclass(frozen=True, slots=True)
class DiscoveredSkill:
    name: str
    description: str
    path: str
    source_id: str
    standalone: bool
    allowed_tools: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "path": self.path,
            "source_id": self.source_id,
            "allowed_tools": list(self.allowed_tools),
        }


@dataclass(frozen=True, slots=True)
class SkillSourceScan:
    source_id: str
    path: str
    status: str
    skills: tuple[DiscoveredSkill, ...] = ()
    errors: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "path": self.path,
            "status": self.status,
            "skills": [item.as_dict() for item in self.skills],
            "errors": list(self.errors),
        }


@dataclass(frozen=True, slots=True)
class SkillImportPackage:
    name: str
    description: str
    origin: str
    archive: bytes

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.archive).hexdigest()


def _import_package(files: dict[PurePosixPath, bytes], origin: str) -> SkillImportPackage:
    name, description, _ = _read_metadata(files[_MANIFEST])
    return SkillImportPackage(name, description, origin, _write_archive(files))


def uploaded_skills(content: bytes, filename: str) -> Iterator[SkillImportPackage | str]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".md":
        try:
            yield _import_package({_MANIFEST: content}, filename)
        except (ValueError, yaml.YAMLError) as exc:
            yield f"{filename}: {exc}"
        return
    if suffix != ".zip":
        yield f"{filename}: Upload a Markdown file or a ZIP package"
        return
    try:
        files = _read_archive(content)
    except ConfigurationError as exc:
        yield f"{filename}: {exc.message}"
        return
    roots = {path.parts[0] for path in files}
    if len(roots) == 1 and all(len(path.parts) > 1 for path in files):
        wrapper = PurePosixPath(next(iter(roots)))
        files = {path.relative_to(wrapper): data for path, data in files.items()}
    if _MANIFEST in files:
        try:
            yield _import_package(files, filename)
        except (ValueError, yaml.YAMLError) as exc:
            yield f"{filename}: {exc}"
        return

    found = False
    for path, data in sorted(files.items()):
        origin = f"{filename} · {path}"
        if len(path.parts) == 1 and path.suffix.lower() == ".md":
            try:
                candidate = _import_package({_MANIFEST: data}, origin)
            except (ValueError, yaml.YAMLError):
                continue
        elif len(path.parts) == 2 and path.name == _MANIFEST.name:
            found = True
            root = path.parent
            try:
                candidate = _import_package(
                    {
                        member.relative_to(root): value
                        for member, value in files.items()
                        if member.is_relative_to(root)
                    },
                    f"{filename} · {root}",
                )
            except (ValueError, yaml.YAMLError) as exc:
                yield f"{origin}: {exc}"
                continue
        else:
            continue
        found = True
        yield candidate
    if not found:
        yield f"{filename}: No Skills found in this archive"


def _directory_files(root: Path) -> dict[PurePosixPath, bytes]:
    files: dict[PurePosixPath, bytes] = {}
    remaining = _MAX_PACKAGE_BYTES
    for item in root.rglob("*"):
        if item.name == ".DS_Store":
            continue
        if item.is_symlink():
            raise ValueError(f"Skill packages cannot include symlinks: {item.relative_to(root)}")
        if item.is_dir():
            continue
        if not item.is_file():
            raise ValueError(f"Skill packages require regular files: {item.relative_to(root)}")
        if len(files) >= _MAX_PACKAGE_ENTRIES:
            raise ValueError("A Skill package can contain at most 512 files")
        with item.open("rb") as stream:
            data = stream.read(remaining + 1)
        remaining -= len(data)
        if remaining < 0:
            raise ValueError("A Skill package can expand to at most 32 MiB")
        files[_archive_path(item.relative_to(root).as_posix())] = data
    if _MANIFEST not in files:
        raise ValueError("The Skill directory has no SKILL.md")
    return files


class SkillManager:
    def __init__(self, *, config_dir: Path, read_package: Callable[[str, str], bytes]) -> None:
        self.config_dir = config_dir.resolve()
        self.read_package = read_package

    def resolve_path(self, source: SkillSource, *, workspace_id: str | None = None) -> Path:
        if source.path is not None:
            path = Path(source.path).expanduser()
            return (self.config_dir / path).resolve()
        digest = source.package_digest
        if workspace_id is None or digest is None:
            raise ConfigurationError("A stored Skill package requires a workspace")
        destination = self.config_dir / "skill-cache" / workspace_id / digest
        if destination.is_dir():
            return destination
        archive = self.read_package(workspace_id, digest)
        if hashlib.sha256(archive).hexdigest() != digest:
            raise ConfigurationError("The stored Skill package checksum does not match")
        name, files = _read_package(archive)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as directory:
            staging = Path(directory)
            for relative_path, data in files.items():
                path = staging.joinpath(name, *relative_path.parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            try:
                staging.rename(destination)
            except OSError:
                if not destination.is_dir():
                    raise
        return destination

    def local_skills(self, source_path: str) -> Iterator[SkillImportPackage | str]:
        source = SkillSource(name="directory", path=source_path)
        try:
            path = self.resolve_path(source)
        except (OSError, RuntimeError, ValueError) as exc:
            yield str(exc)
            return
        if path.is_file() and path.suffix.lower() == ".md":
            manifests = [(path, True)]
        elif path.is_dir() and (path / _MANIFEST.name).is_file():
            manifests = [(path / _MANIFEST.name, False)]
        else:
            scan = self.scan_source(source)
            yield from scan.errors
            manifests = [(Path(skill.path), skill.standalone) for skill in scan.skills]
        for manifest, standalone in manifests:
            try:
                if not manifest.is_relative_to(path):
                    raise ValueError("The Skill must be within the selected path")
                if standalone:
                    with manifest.open("rb") as stream:
                        files = {_MANIFEST: stream.read(MAX_SKILL_UPLOAD_BYTES + 1)}
                else:
                    files = _directory_files(manifest.parent)
                origin = manifest if standalone else manifest.parent
                label = origin.name if origin == path else origin.relative_to(path).as_posix()
                yield _import_package(files, label)
            except (OSError, ValueError, yaml.YAMLError) as exc:
                yield f"{manifest}: {exc}"

    def runtime_skills(
        self,
        config: WorkspaceConfig,
        bindings: list[SkillBinding],
    ) -> list[Skill]:
        source_ids = {binding.skill_source_ref for binding in bindings}
        discovered: dict[tuple[str, str], DiscoveredSkill] = {}
        sources = {source.id: resource_name(source) for source in config.resources.skill_sources}
        for source in config.resources.skill_sources:
            if source.id in source_ids:
                scan = self.scan_source(source, workspace_id=config.workspace.id)
                discovered.update(((source.id, skill.name), skill) for skill in scan.skills)

        skills: list[Skill] = []
        for binding in bindings:
            reference = binding.skill_source_ref
            label = f'"{binding.skill_name}" from "{sources.get(reference, reference)}"'
            candidate = discovered.get((reference, binding.skill_name))
            if candidate is None:
                log_event(
                    "Skill", f"Unavailable {label}", level=logging.WARNING, source_id=reference
                )
                continue
            path = Path(candidate.path)
            try:
                skill = (
                    Skill.from_content(path.read_text(encoding="utf-8"))
                    if candidate.standalone
                    else Skill.from_file(path)
                )
            except (OSError, TypeError, ValueError, yaml.YAMLError) as exc:
                log_event(
                    "Skill",
                    f"Failed to load {label}",
                    level=logging.WARNING,
                    source_id=reference,
                    error=type(exc).__name__,
                )
                continue
            if skill.name == binding.skill_name:
                skills.append(skill)
            else:
                log_event(
                    "Skill",
                    f"Name changed while loading {label}",
                    level=logging.WARNING,
                    source_id=reference,
                )
        if bindings:
            log_event(
                "Skill",
                f"Loaded {len(skills)} of {len(bindings)} skills",
                skills=", ".join(skill.name for skill in skills) or None,
            )
        return skills

    def scan_source(
        self, source: SkillSource, *, workspace_id: str | None = None
    ) -> SkillSourceScan:
        try:
            path = self.resolve_path(source, workspace_id=workspace_id)
        except (ConfigurationError, OSError) as exc:
            return SkillSourceScan(source_id=source.id, path="", status="error", errors=(str(exc),))
        if not path.exists():
            return SkillSourceScan(
                source_id=source.id,
                path=str(path),
                status="error",
                errors=("Skill source directory does not exist",),
            )
        if not path.is_dir():
            return SkillSourceScan(
                source_id=source.id,
                path=str(path),
                status="error",
                errors=("Skill source path is not a directory",),
            )

        skills: list[DiscoveredSkill] = []
        errors: list[str] = []
        try:
            candidates = sorted([*path.glob("*.md"), *path.glob("*/SKILL.md")])
        except OSError as exc:
            return SkillSourceScan(
                source_id=source.id,
                path=str(path),
                status="error",
                errors=(f"Unable to list Skill source: {exc}",),
            )
        for skill_file in candidates:
            if not skill_file.is_file():
                continue
            standalone = skill_file.parent == path
            try:
                skill = self._read_skill(source, skill_file, standalone=standalone)
            except (OSError, ValueError, yaml.YAMLError) as exc:
                if not standalone or isinstance(exc, OSError):
                    errors.append(f"{skill_file}: {exc}")
                continue
            skills.append(skill)
        duplicates = {
            name for name, count in Counter(skill.name for skill in skills).items() if count > 1
        }
        errors.extend(
            f"Duplicate Skill name {name!r} in this source" for name in sorted(duplicates)
        )
        skills = [skill for skill in skills if skill.name not in duplicates]
        status = "partial" if errors and skills else "error" if errors else "ok"
        return SkillSourceScan(
            source_id=source.id,
            path=str(path),
            status=status,
            skills=tuple(skills),
            errors=tuple(errors),
        )

    @staticmethod
    def _read_skill(source: SkillSource, skill_file: Path, *, standalone: bool) -> DiscoveredSkill:
        with skill_file.open("rb") as content:
            name, description, allowed_tools = _read_metadata(
                content.read(MAX_SKILL_UPLOAD_BYTES + 1)
            )
        return DiscoveredSkill(
            name=name,
            description=description,
            path=str(skill_file.resolve()),
            source_id=source.id,
            standalone=standalone,
            allowed_tools=allowed_tools,
        )
