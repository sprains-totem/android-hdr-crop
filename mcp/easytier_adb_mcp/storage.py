"""Local roots are trusted configuration. Walk and open each component relative to its pinned parent."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory

from .executor import ToolError
from .policy import normalize_path


@contextmanager
def _parent(root, relative, *, create):
    if normalize_path(relative) != relative or not relative:
        raise ToolError("deny.path")
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise ToolError("storage.unsupported")
    absolute = Path(root).absolute()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(absolute.anchor, flags)
    try:
        for part in (*absolute.parts[1:], *relative.split("/")[:-1]):
            if part in (".", ".."):
                raise ToolError("deny.path")
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd, relative.split("/")[-1]
    finally:
        os.close(fd)


@contextmanager
def staged_input(root, relative, limit):
    """Copy a bounded snapshot from a regular file. ADB never reopens the supplied path."""
    with TemporaryDirectory(prefix="easytier-adb-") as temp:
        staged = Path(temp) / ("input.apk" if relative.lower().endswith(".apk") else "input.bin")
        with _parent(root, relative, create=False) as (parent, leaf):
            flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
            with os.fdopen(os.open(leaf, flags, dir_fd=parent), "rb") as source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ToolError("deny.path")
                if info.st_size > limit:
                    raise ToolError("file.too_large")
                size = 0
                with staged.open("xb") as target:
                    while chunk := source.read(65536):
                        size += len(chunk)
                        if size > limit:
                            raise ToolError("file.too_large")
                        target.write(chunk)
                if size != info.st_size:
                    raise ToolError("file.changed")
        yield str(staged), size


def save_output(root, relative, data, limit):
    if len(data) > limit:
        raise ToolError("file.too_large")
    with _parent(root, relative, create=True) as (parent, leaf):
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(leaf, flags, 0o600, dir_fd=parent)
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(data)
        except OSError:
            os.unlink(leaf, dir_fd=parent)
            raise
