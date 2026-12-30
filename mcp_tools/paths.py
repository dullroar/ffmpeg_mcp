"""Resolve and bound local media paths."""

import fnmatch
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import mcp_fs_policy as fs

MAX_INPUT_BYTES = 1 << 30
MAX_BATCH_FILES = 16
MAX_DIRECTORY_ENTRIES = 4096
MAX_PATH_LENGTH = 1024
_RESERVED = re.compile(r'[<>:"|%\[\]{}\x00-\x1f\x7f]')
_DEVICE = re.compile(r'(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?$')


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.stage = None

    def result(self) -> dict:
        return {"code": self.code, "message": str(self), **({"stage": self.stage} if self.stage else {})}


def invalid(message: str) -> ToolError:
    return ToolError("invalid_input", message)


def conflict() -> ToolError:
    return ToolError("conflict", "The output path already exists or is used by another input.")


def configured(*, output=False) -> list[Path] | None:
    key = "FFMPEG_MCP_OUTPUT_ROOT" if output else "FFMPEG_MCP_INPUT_ROOT"
    return [Path(os.environ[key])] if key in os.environ else None


def _parts(path: Path, glob: bool = False) -> None:
    parts = path.parts[1:] if path.anchor else path.parts
    for index, part in enumerate(parts):
        wildcard = "*" in part or "?" in part
        if (part == ".." or part.startswith("-") or part.endswith((" ", ".")) or _RESERVED.search(part)
                or _DEVICE.fullmatch(part)
                or (wildcard and (not glob or index != len(parts) - 1 or "**" in part))):
            raise invalid("The path contains an unsupported component.")


def local_path(value: str, *, output=False, glob=False) -> tuple[Path, Path]:
    if (not value or len(value) > MAX_PATH_LENGTH or value.startswith(("//", "\\"))
            or (os.name != "nt" and "\\" in value)):
        raise invalid("Use a local path under the configured media root.")
    path = Path(value)
    if path.drive and (not path.is_absolute() or not re.fullmatch(r"[A-Za-z]:", path.drive)):
        raise invalid("Use a local drive path.")
    if path.root and not path.is_absolute():
        raise invalid("Use a fully qualified absolute path or a relative path.")
    _parts(path, glob)
    roots = configured(output=output)
    try:
        directory, relative = fs.locate(value, output=output, roots=roots, glob=glob)
    except fs.Denied as exc:
        if output and exc.code == "link":
            # A link in the final position occupies the name even if dangling.
            # Reauthorize the parent first so links in directories stay denied.
            base, parent = fs.locate(str(path.parent), output=True, roots=roots)
            if (base / parent / path.name).is_symlink():
                raise conflict() from exc
        raise
    return directory, directory / relative


def resolve(path: Path, directory: Path) -> Path:
    _parts(path.relative_to(directory))
    try:
        canonical = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise invalid("The local path cannot be resolved.") from None
    if not canonical.is_relative_to(directory):
        raise invalid("The resolved path is outside the configured media root.")
    if canonical != directory:
        _parts(canonical.relative_to(directory))
    return canonical


def is_glob(path: Path) -> bool:
    return "*" in path.name or "?" in path.name


def expand(path: Path, directory: Path, *, probe=False) -> list[Path]:
    if not is_glob(path):
        return [path]
    parent = resolve(path.parent, directory)
    matches = []
    try:
        with pinned(parent, directory=True) as local, os.scandir(local.path) as entries:
            for count, entry in enumerate(entries, 1):
                if count > MAX_DIRECTORY_ENTRIES:
                    raise invalid("The glob directory exceeds the scan limit.")
                if not fnmatch.fnmatchcase(entry.name, path.name) or entry.is_dir(follow_symlinks=False):
                    continue
                try:
                    fs.check(parent / entry.name, discover=True)
                except fs.Denied as exc:
                    if not probe or exc.code != "hydration_required":
                        continue
                matches.append(path.parent / entry.name)
                if len(matches) > MAX_BATCH_FILES:
                    raise invalid("The glob exceeds the limit of 16 inputs.")
    except OSError:
        raise invalid("The glob directory cannot be read.") from None
    if not matches:
        raise invalid("The glob matched no input files.")
    return sorted(matches)


@dataclass(frozen=True)
class LocalFile:
    path: Path
    fds: tuple[int, ...] = ()


@contextmanager
def pinned(path: Path, *, directory: bool = False, probe=False):
    """Keep the validated object open during native operations on Linux."""
    if not Path("/proc/self/fd").is_dir():
        _check_type(path.stat(), directory, probe)
        yield LocalFile(path)
        return

    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    descriptor = os.open(path.anchor, flags | os.O_DIRECTORY)
    try:
        for index, part in enumerate(path.parts[1:], 2):
            entry_flags = flags
            if directory or index < len(path.parts):
                entry_flags |= os.O_DIRECTORY
            else:
                _check_type(os.stat(part, dir_fd=descriptor, follow_symlinks=False), directory=False, probe=probe)
            child = os.open(part, entry_flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        _check_type(os.fstat(descriptor), directory, probe)
        yield LocalFile(Path("/proc/self/fd") / str(descriptor), (descriptor,))
    finally:
        os.close(descriptor)


def _check_type(details: os.stat_result, directory: bool, probe=False) -> None:
    if directory:
        if not stat.S_ISDIR(details.st_mode):
            raise invalid("The output or glob directory must already exist.")
    elif not stat.S_ISREG(details.st_mode) or details.st_size <= 0:
        raise invalid("The input must be a nonempty regular file.")
    elif not probe and details.st_size > MAX_INPUT_BYTES:
        raise invalid("The input must be a nonempty regular file of at most 1 GiB.")
