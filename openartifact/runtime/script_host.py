"""The host of a Code node's script (ADR-118): ``python -I script_host.py SCRIPT CONTEXT RESULT``, started by ``job_entry`` in the job's container.

It reads the script and the run context, narrows what the script's own code can reach, runs the script and writes the script's ``result``
to a file the entry hands on. It imports nothing of the application: only the standard library.

What it adds to the container, in two layers that are **depth, not a boundary** (the boundary is the container: no network, no application
data, no secrets, a read-only root, limits; see ADR-118 section 5):

1. The script runs with a copy of the builtins in which ``__import__`` only lets the modules of :data:`ALLOWED_MODULES` through, ``open`` only
   opens files in the working directory, and ``breakpoint``, ``input``, ``help``, ``exit`` and ``quit`` do not exist. Python can walk round
   this (every allowed module holds references to others); it keeps a script from importing ``os`` or ``subprocess`` by accident or by habit.
2. An audit hook (``sys.addaudithook``, which Python code cannot remove) refuses what a script could use to start a program, open a socket,
   load native code or touch a file outside the working directory, whatever way it got hold of the function: ``os.system``, ``subprocess``,
   ``os.fork`` and ``exec``, every ``socket`` and ``ctypes`` event, opening and listing files, loading a module from anywhere but the
   standard library.

The script sees ``context`` (the run as a dictionary, the same as ``context.json`` of Execute Command) and may set ``result`` to a dictionary
with ``output`` (text), ``data`` (an object) and ``files`` (a list of ``{"path": ..., "content": ...}``). The application checks all of it.

A script that does not set ``result["files"]`` (a missing ``result`` too) has the files it wrote taken: after a successful run
:func:`collect_work_files` reads the regular files of the working directory (the only place that exists just here) and the envelope carries
them as ``work_files``. It reads nothing but regular files, follows no link, never opens a pipe or a device, looks at sizes before reading and
stops at the first limit; what it refuses it reports as ``problems``. The application checks everything again: this is the carrier, not the judge.

The envelope written to the result file is ``{"ok": true, "result": ..., "work_files": ...}`` or ``{"ok": false, "error": {"type", "message", "line"}}``: an
error names the exception and the script's own line, never a frame of this host or of the standard library.
"""

from __future__ import annotations

import builtins
import importlib.util
import json
import os
import stat
import sys
import sysconfig
from collections.abc import Callable
from typing import Any

#: The modules a script may import by name, as full names. A package is reachable by ``from package import name`` only for the names that are
#: no submodule or are listed here. Everything else is refused: ``os``, ``sys``, ``subprocess``, ``socket``, ``ctypes``, ``importlib``,
#: ``pathlib``, ``shutil``, ``tempfile``, ``glob``, ``pickle``, ``urllib.request``, ``http``, ``asyncio``, ``threading``.
ALLOWED_MODULES = frozenset(
    {
        "abc",
        "array",
        "base64",
        "binascii",
        "bisect",
        "calendar",
        "cmath",
        "collections",
        "collections.abc",
        "contextlib",
        "copy",
        "csv",
        "dataclasses",
        "datetime",
        "decimal",
        "difflib",
        "enum",
        "fnmatch",
        "fractions",
        "functools",
        "graphlib",
        "hashlib",
        "heapq",
        "hmac",
        "html",
        "html.entities",
        "html.parser",
        "io",
        "itertools",
        "json",
        "math",
        "numbers",
        "operator",
        "pprint",
        "random",
        "re",
        "reprlib",
        "statistics",
        "string",
        "struct",
        "textwrap",
        "time",
        "tomllib",
        "typing",
        "unicodedata",
        "urllib.parse",
        "xml.etree.ElementTree",
    }
)
#: Builtins a script does not have.
REMOVED_BUILTINS = (
    "breakpoint",
    "input",
    "help",
    "exit",
    "quit",
    "copyright",
    "credits",
    "license",
)
#: Modules the audit hook never lets be loaded, whatever way the import came about (the allow-list above is the way in; this is the way the
#: allow-list is not).
FORBIDDEN_LOADS = frozenset(
    {
        "ctypes",
        "_ctypes",
        "subprocess",
        "_posixsubprocess",
        "socket",
        "_socket",
        "ssl",
        "_ssl",
        "multiprocessing",
        "_multiprocessing",
        "pty",
        "gc",
        "mmap",
        "_posixshmem",
        "webbrowser",
        "pdb",
        "code",
        "codeop",
        "idlelib",
        "tkinter",
        "sqlite3",
        "_sqlite3",
    }
)
#: Events of the audit hook that are refused whatever their arguments.
DENIED_EVENTS = frozenset(
    {
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.posix_spawn",
        "os.spawn",
        "os.fork",
        "os.forkpty",
        "os.kill",
        "os.killpg",
        "os.startfile",
        "os.chdir",
        "os.chroot",
        "os.link",
        "os.symlink",
        "os.mkfifo",
        "os.mknod",
        "pty.spawn",
        "webbrowser.open",
        "urllib.Request",
        "sys.setprofile",
        "sys.settrace",
    }
)
#: Events whose name starts with one of these are refused too (every socket event, every ``ctypes`` event, the clients of the network
#: modules).
DENIED_PREFIXES = (
    "socket.",
    "ctypes.",
    "ssl.",
    "http.client.",
    "smtplib.",
    "ftplib.",
    "imaplib.",
    "poplib.",
    "nntplib.",
    "telnetlib.",
    "multiprocessing.",
)
#: Events that name paths, and the places of the paths in their arguments; each must lie in the working directory.
PATH_EVENTS = {
    "os.mkdir": (0,),
    "os.remove": (0,),
    "os.rmdir": (0,),
    "os.rename": (0, 1),
    "os.chmod": (0,),
    "os.chown": (0,),
    "os.truncate": (0,),
    "os.utime": (0,),
    "sqlite3.connect": (0,),
}
#: The events that list a directory: allowed also where the import machinery must look (the ``sys.path`` entries, the standard library).
LISTING_EVENTS = frozenset({"os.listdir", "os.scandir"})
WRITE_MODE_LETTERS = "wax+"
_WRITE_FLAGS = (
    os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC | getattr(os, "O_TMPFILE", 0)
)

#: What the collection of the working directory's files takes at most; the application's limits (``script_runner``), which it checks again.
MAX_COLLECT_FILES = 50
MAX_COLLECT_FILE_BYTES = 1024 * 1024
MAX_COLLECT_TOTAL_BYTES = 5 * 1024 * 1024
#: Deeper than this a path is refused by the application anyway: the walk does not go there.
MAX_COLLECT_DEPTH = 8
#: Entries (files, links, folders) the walk looks at before it gives up, so that a folder full of names cannot hold the host.
MAX_COLLECT_ENTRIES = 2000
MAX_COLLECT_PROBLEMS = 20

#: Exit code of the host itself when it, and not the script, failed.
HOST_FAILED = 70
MAX_MESSAGE_CHARS = 500


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


#: Directories of installed packages (the application's own code and its dependencies live there): never read by a script, though they
#: lie below the standard library's directory.
PACKAGE_DIRECTORIES = ("site-packages", "dist-packages")


def _library(path: str, roots: tuple[str, ...]) -> bool:
    """Whether ``path`` is in the Python standard library (``roots``) and not in a directory of installed packages."""
    parts = path.split("/")
    return any(_inside(path, root) for root in roots) and not any(
        name in parts for name in PACKAGE_DIRECTORIES
    )


def make_audit_hook(
    work: str, read_roots: tuple[str, ...], listable: tuple[str, ...]
) -> Callable[[str, tuple[Any, ...]], None]:
    """The audit hook for a script that works in ``work``: it may read the Python standard library (``read_roots``) and list the directories
    of the import path (``listable``), and nothing else outside ``work``.

    Everything the hook uses is bound here, as an argument default or a closure, so that the hook looks up no name of this module or of the
    builtins at the time of an event."""

    def hook(
        event: str,
        args: tuple[Any, ...],
        *,
        _denied: frozenset[str] = DENIED_EVENTS,
        _prefixes: tuple[str, ...] = DENIED_PREFIXES,
        _forbidden: frozenset[str] = FORBIDDEN_LOADS,
        _paths: dict[str, tuple[int, ...]] = PATH_EVENTS,
        _listing: frozenset[str] = LISTING_EVENTS,
        _real: Callable[[str], str] = os.path.realpath,
        _decode: Callable[[Any], str] = os.fsdecode,
        _fspath: Callable[[Any], Any] = os.fspath,
        _is_inside: Callable[[str, str], bool] = _inside,
        _is_library: Callable[[str, tuple[str, ...]], bool] = _library,
        _work: str = work,
        _reads: tuple[str, ...] = read_roots,
        _lists: tuple[str, ...] = listable,
        _write_flags: int = _WRITE_FLAGS,
        _write_letters: str = WRITE_MODE_LETTERS,
        _str: Any = str,
        _int: Any = int,
        _bytes: Any = bytes,
        _type: Any = type,
        _any: Any = any,
        _bool: Any = bool,
        _hasattr: Any = hasattr,
        _error: type = PermissionError,
        _busy: list[bool] = [False],  # noqa: B006  (state of this hook only: it must not call itself)
    ) -> None:
        if event in _denied or event.startswith(_prefixes):
            raise _error(f"{event} is not available in a Code node")
        if event == "import":
            module = args[0]
            filename = args[1]
            if _str(module).split(".")[0] in _forbidden:
                raise _error(f"The module {module} is not available in a Code node")
            if filename is not None and not _busy[0]:
                _busy[0] = True
                try:
                    real = _real(_decode(filename))
                finally:
                    _busy[0] = False
                if not _is_library(real, _reads):
                    raise _error(
                        f"The module {module} cannot be loaded from outside the Python library"
                    )
            return
        checked = _paths.get(event)
        if checked is None and event != "open" and event not in _listing:
            return
        if _busy[0]:
            return
        _busy[0] = True
        try:
            if event == "open":
                target: Any = args[0]
                mode: Any = args[1]
                flags: Any = args[2]
                if _int is _type(target):  # a file that is already open
                    return
                real = _real(_decode(_fspath(target)))
                writing = _bool(_int is _type(flags) and flags & _write_flags) or _any(
                    letter in (mode if _str is _type(mode) else "") for letter in _write_letters
                )
                if _is_inside(real, _work):
                    return
                if not writing and _is_library(real, _reads):
                    return
                raise _error("A Code node's script may only use files in its working directory")
            if event in _listing:
                if args[0] is None or _int is _type(args[0]):
                    return
                real = _real(_decode(_fspath(args[0])))
                if _is_inside(real, _work) or real in _lists or _is_library(real, _reads):
                    return
                raise _error("A Code node's script may only list its working directory")
            for place in checked or ():
                value = args[place]
                if value is None or _int is _type(value):
                    continue
                if _str(value) == ":memory:":
                    continue
                known = (
                    _bytes is _type(value) or _str is _type(value) or _hasattr(value, "__fspath__")
                )
                if known and not _is_inside(_real(_decode(_fspath(value))), _work):
                    raise _error(
                        "A Code node's script may only change files in its working directory"
                    )
        finally:
            _busy[0] = False

    return hook


def make_builtins(work: str, allowed: frozenset[str]) -> dict[str, Any]:
    """The builtins of the script: a copy of the real ones with a guarded ``__import__`` and ``open`` and without the interactive ones."""
    real = dict(vars(builtins))
    for name in REMOVED_BUILTINS:
        real.pop(name, None)
    real_import = builtins.__import__
    real_open = builtins.open
    prefixes = {part for name in allowed for part in _parents(name)}

    def refused(name: str) -> ImportError:
        return ImportError(
            f"The module '{name[:60]}' is not available in a Code node "
            "(only text, data, date, math and regular-expression modules are)"
        )

    def submodule_exists(full: str) -> bool:
        try:
            return importlib.util.find_spec(full) is not None
        except (ImportError, ValueError, AttributeError):
            return False

    def guarded_import(
        name: str,
        globals: Any = None,
        locals: Any = None,
        fromlist: Any = (),
        level: int = 0,
    ) -> Any:
        if level != 0:
            raise ImportError("A relative import is not available in a Code node")
        if name not in allowed and not (fromlist and name in prefixes):
            raise refused(name)
        partial = (
            name not in allowed
        )  # ``from xml.etree import ElementTree``: only the names below that are listed
        for item in fromlist or ():
            if item == "*":
                if partial:
                    raise refused(f"{name}.*")
                continue
            full = f"{name}.{item}"
            if full not in allowed and submodule_exists(full):
                raise refused(full)  # a submodule that the list does not name
        return real_import(name, globals, locals, fromlist, level)

    def guarded_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if isinstance(file, int) or not isinstance(file, str | bytes | os.PathLike):
            raise PermissionError(
                "A Code node's script opens files by path, in its working directory"
            )
        real = os.path.realpath(os.fsdecode(os.fspath(file)))
        if not _inside(real, work):
            raise PermissionError(
                "A Code node's script may only use files in its working directory"
            )
        return real_open(file, mode, *args, **kwargs)

    real["__import__"] = guarded_import
    real["open"] = guarded_open
    return real


def _parents(name: str) -> list[str]:
    parts = name.split(".")
    return [".".join(parts[:i]) for i in range(1, len(parts))]


def _line_of(error: BaseException, filename: str) -> int | None:
    """The line of the script where the exception passed through, the deepest one."""
    line = None
    tb = error.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == filename:
            line = tb.tb_lineno
        tb = tb.tb_next
    if line is None and isinstance(error, SyntaxError):
        return error.lineno
    return line


def _error_record(error: BaseException, filename: str) -> dict[str, Any]:
    message = error.msg if isinstance(error, SyntaxError) else str(error)
    return {
        "type": type(error).__name__,
        "message": message[:MAX_MESSAGE_CHARS],
        "line": _line_of(error, filename),
    }


def _show(error: BaseException, filename: str, source: str) -> None:
    """The script's own lines of the exception on stderr (which the container shows as output), nothing of this host or the library."""
    lines = source.splitlines()
    sys.stderr.write("Traceback (the lines of the script only):\n")
    tb = error.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == filename:
            number = tb.tb_lineno
            text = lines[number - 1].strip() if 0 < number <= len(lines) else ""
            sys.stderr.write(f"  line {number}, in {tb.tb_frame.f_code.co_name}: {text}\n")
        tb = tb.tb_next
    record = _error_record(error, filename)
    sys.stderr.write(f"{record['type']}: {record['message']}\n")


def _write(fd: int, envelope: dict[str, Any]) -> None:
    """The envelope as one line of UTF-8 into the result file; a value that is no JSON or no text becomes an error envelope."""
    try:
        data = json.dumps(envelope, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as problem:
        text = "The result is not plain JSON text (" + type(problem).__name__ + ")"
        data = json.dumps(
            {"ok": False, "error": {"type": "ResultError", "message": text, "line": None}}
        ).encode("utf-8")
    while data:
        data = data[os.write(fd, data) :]


def collect_work_files(work: str) -> dict[str, Any]:
    """The regular files below ``work`` as ``{"files": [{"path", "content"}], "problems": [text]}``, in the order of their paths.

    Nothing is read that is not a regular file inside ``work``: a link (to a file or a folder) is a problem and is not followed, a pipe, a
    socket or a device is a problem and is never opened (``O_NONBLOCK`` and a check of the opened file as well, so that a pipe swapped in
    after the look cannot hold the host). A file's size is known before it is read, and no more than the limit is read. The walk stops at the
    first exceeded limit (number of files, total size, entries seen) and at :data:`MAX_COLLECT_PROBLEMS`. Paths are relative to ``work``
    with ``/``; whether a name is allowed is the application's decision."""
    files: list[dict[str, str]] = []
    problems: list[str] = []
    total = 0
    seen = 0

    def problem(text: str) -> bool:
        """Note a problem; ``True``: enough, stop."""
        problems.append(text)
        return len(problems) >= MAX_COLLECT_PROBLEMS

    def shown(name: str) -> str:
        return os.fsdecode(name).encode("utf-8", "backslashreplace").decode("utf-8")[:80]

    pending: list[tuple[str, tuple[str, ...]]] = [(work, ())]
    while pending:
        folder, parts = pending.pop()
        try:
            with os.scandir(folder) as entries:
                names = sorted(entry.name for entry in entries)
        except OSError:
            if problem(f"The folder '{'/'.join(parts)[:80]}' cannot be listed"):
                break
            continue
        subfolders: list[tuple[str, tuple[str, ...]]] = []
        for name in names:
            seen += 1
            if seen > MAX_COLLECT_ENTRIES:
                problem(f"The working directory has more than {MAX_COLLECT_ENTRIES} entries")
                return {"files": files, "problems": problems}
            full = os.path.join(folder, name)
            relative = (*parts, name)
            label = shown("/".join(relative))
            try:
                info = os.lstat(full)
            except OSError:
                if problem(f"'{label}' cannot be looked at"):
                    return {"files": files, "problems": problems}
                continue
            mode = info.st_mode
            if stat.S_ISLNK(mode):
                if problem(f"'{label}' is a link: links are not followed, write a file"):
                    return {"files": files, "problems": problems}
            elif stat.S_ISDIR(mode):
                if len(relative) >= MAX_COLLECT_DEPTH:
                    if problem(f"'{label}' is nested deeper than {MAX_COLLECT_DEPTH} folders"):
                        return {"files": files, "problems": problems}
                else:
                    subfolders.append((full, relative))
            elif not stat.S_ISREG(mode):
                if problem(f"'{label}' is no regular file (a pipe, socket or device)"):
                    return {"files": files, "problems": problems}
            elif len(files) >= MAX_COLLECT_FILES:
                problem(f"More than {MAX_COLLECT_FILES} files are in the working directory")
                return {"files": files, "problems": problems}
            elif info.st_size > MAX_COLLECT_FILE_BYTES:
                if problem(
                    f"The file '{label}' is {info.st_size} bytes, more than the "
                    f"{MAX_COLLECT_FILE_BYTES // 1024} KiB a file may have"
                ):
                    return {"files": files, "problems": problems}
            elif total + info.st_size > MAX_COLLECT_TOTAL_BYTES:
                problem(
                    f"The files together are more than the {MAX_COLLECT_TOTAL_BYTES // (1024 * 1024)} MiB a result may have"
                )
                return {"files": files, "problems": problems}
            else:
                content = _read_text(full, label, problems)
                if content is not None:
                    total += len(content.encode("utf-8"))
                    try:
                        path = "/".join(relative).encode("utf-8").decode("utf-8")
                    except UnicodeEncodeError:
                        problems.append(f"The name of '{label}' is not valid text")
                    else:
                        files.append({"path": path, "content": content})
                if len(problems) >= MAX_COLLECT_PROBLEMS:
                    return {"files": files, "problems": problems}
        pending.extend(reversed(subfolders))
    files.sort(key=lambda item: item["path"])
    return {"files": files, "problems": problems}


def _read_text(full: str, label: str, problems: list[str]) -> str | None:
    """The text of the regular file at ``full``, or ``None`` with the reason added to ``problems``; never more than the limit is read."""
    try:
        fd = os.open(full, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
    except OSError:
        problems.append(f"'{label}' cannot be opened (a link or not readable)")
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            problems.append(f"'{label}' is no regular file (a pipe, socket or device)")
            return None
        if info.st_size > MAX_COLLECT_FILE_BYTES:
            problems.append(
                f"The file '{label}' is {info.st_size} bytes, more than a file may have"
            )
            return None
        chunks: list[bytes] = []
        left = MAX_COLLECT_FILE_BYTES + 1
        while left > 0:
            chunk = os.read(fd, min(left, 1024 * 1024))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        raw = b"".join(chunks)
    except OSError:
        problems.append(f"'{label}' cannot be read")
        return None
    finally:
        os.close(fd)
    if len(raw) > MAX_COLLECT_FILE_BYTES:
        problems.append(
            f"The file '{label}' grew beyond the {MAX_COLLECT_FILE_BYTES // 1024} KiB a file may have"
        )
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        problems.append(f"The file '{label}' is not UTF-8 text: version 1 takes text files only")
        return None


def main(argv: list[str]) -> int:
    script_path, context_path, result_path = argv[1:4]
    sys.dont_write_bytecode = True
    with open(script_path, encoding="utf-8") as file:
        source = file.read()
    try:
        with open(context_path, encoding="utf-8") as file:
            context = json.load(file)
    except FileNotFoundError:
        context = {}
    # opened before the hook: the hook refuses the script every file outside the working directory, this one included
    fd = os.open(result_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    work = os.path.realpath(os.getcwd())
    stdlib = {os.path.realpath(sysconfig.get_path(name)) for name in ("stdlib", "platstdlib")}
    # the standard library to read, not the installed packages: the application's own code and its dependencies are none of the script's business
    read_roots = tuple(sorted(stdlib))
    listable = tuple(os.path.realpath(entry) for entry in sys.path if entry) + read_roots
    namespace: dict[str, Any] = {
        "__name__": "__script__",
        "__builtins__": make_builtins(work, ALLOWED_MODULES),
        "context": context,
    }
    filename = "<script>"
    try:
        code = compile(source, filename, "exec")
    except SyntaxError as problem:
        _show(problem, filename, source)
        _write(fd, {"ok": False, "error": _error_record(problem, filename)})
        return 1
    sys.modules.pop(
        "gc", None
    )  # one more step for whoever got round the import guard: no gc.get_objects to find the hook with
    sys.addaudithook(make_audit_hook(work, read_roots, listable))
    code_returned = 0
    try:
        exec(code, namespace)  # running the script is the job
    except SystemExit as stop:
        if stop.code not in (None, 0):
            record = {
                "type": "SystemExit",
                "message": f"The script ended with exit code {stop.code!s}"[:MAX_MESSAGE_CHARS],
                "line": _line_of(stop, filename),
            }
            _write(fd, {"ok": False, "error": record})
            return 1
    except BaseException as error:  # every way the script ends is reported, none leaks
        _show(error, filename, source)
        _write(fd, {"ok": False, "error": _error_record(error, filename)})
        return 1
    sys.stdout.flush()
    result = namespace.get("result")
    envelope: dict[str, Any] = {"ok": True, "result": result}
    if result is None or (isinstance(result, dict) and "files" not in result):
        # the script did not say which files: what it left in its working directory is the answer (a ``files`` key, even empty, ends this)
        try:
            envelope["work_files"] = collect_work_files(work)
        except Exception:  # the walk's own failure is a reported problem, not a lost result
            envelope["work_files"] = {
                "files": [],
                "problems": ["The files of the working directory could not be collected"],
            }
    _write(fd, envelope)
    return code_returned


if __name__ == "__main__":
    try:
        code = main(sys.argv)
        sys.stdout.flush()
        sys.stderr.flush()
    except (
        BaseException
    ):  # the host's own failure: no traceback, it would show the host's internals
        sys.stderr.write("The script host failed\n")
        code = HOST_FAILED
    os._exit(code)
