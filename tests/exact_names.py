"""A disk that keeps "ü" and "u" + dots apart, as Windows and Linux do, for tests on a Mac (whose disk takes
both for one name). ``exact_names(monkeypatch, root)`` stores every name under ``root`` with its form in front
and takes that off again when a folder is listed. Does nothing where the disk already does this."""

import builtins
import io
import os
import unicodedata


def NFC(text: str) -> str:
    """"ü" as one character: Windows, and most of what is typed."""
    return unicodedata.normalize("NFC", text)


def NFD(text: str) -> str:
    """"ü" as u + dots: what Dropbox gives a Mac."""
    return unicodedata.normalize("NFD", text)


_MARKS = {"NFC": "~c~", "NFD": "~d~"}


def tells_forms_apart(folder) -> bool:
    probe = os.path.join(folder, NFC("ü-probe"))
    open(probe, "w").close()
    try:
        return not os.path.exists(os.path.join(folder, NFD("ü-probe")))
    finally:
        os.unlink(probe)


def _stored(part: str) -> str:
    if part.isascii():
        return part
    return _MARKS["NFC" if unicodedata.is_normalized("NFC", part) else "NFD"] + part


def _shown(part: str) -> str:
    return part[3:] if part[:3] in _MARKS.values() else part


class _Entry:
    """os.DirEntry with the name as the program gave it."""

    def __init__(self, entry, folder):
        self._entry, self.name = entry, _shown(entry.name)
        self.path = os.path.join(folder, self.name)

    def __getattr__(self, name):
        return getattr(self._entry, name)

    def __fspath__(self):
        return self.path


class _Listing(list):
    def __enter__(self):
        return iter(self)

    def __exit__(self, *_):
        pass

    def close(self):
        pass


def exact_names(monkeypatch, root) -> None:
    if tells_forms_apart(root):
        return
    root = os.path.realpath(root)

    def real(path):
        if isinstance(path, (int, bytes)) or path is None:
            return path
        text = os.fspath(path)
        if not isinstance(text, str) or not text.startswith(root + os.sep):
            return path
        return root + os.sep + os.sep.join(_stored(p) for p in text[len(root) + 1:].split(os.sep))

    def patch(module, name, paths=1):
        original = getattr(module, name)

        def call(*args, **kw):
            return original(*(real(a) if i < paths else a for i, a in enumerate(args)), **kw)
        monkeypatch.setattr(module, name, call)

    listdir, scandir = os.listdir, os.scandir
    monkeypatch.setattr(os, "listdir", lambda path=".": [_shown(n) for n in listdir(real(path))])
    monkeypatch.setattr(os, "scandir", lambda path=".": scandir(path) if isinstance(path, int) else _Listing(
        _Entry(e, os.fspath(path)) for e in scandir(real(path))))   # (rmtree goes by numbers)
    for name in ("stat", "lstat", "open", "mkdir", "rmdir", "unlink", "remove", "utime", "chmod", "access",
                 "chflags", "listxattr", "getxattr", "setxattr"):
        if hasattr(os, name):
            patch(os, name)
    for name in ("rename", "replace", "link"):
        patch(os, name, 2)
    symlink, readlink = os.symlink, os.readlink
    monkeypatch.setattr(os, "symlink", lambda src, dst, *a, **k: symlink(real(src), real(dst), *a, **k))
    monkeypatch.setattr(os, "readlink", lambda path, **k: os.sep.join(_shown(p) for p in readlink(real(path), **k).split(os.sep)))
    patch(io, "open")
    monkeypatch.setattr(builtins, "open", io.open)
