"""Runs the code in answers: SQL in an in-memory SQLite, Python in the macOS sandbox.

The code is written by an AI that read text from outside, or by the user in practice, so it is not trusted. Each run is a new
process with an empty temporary folder, no inherited environment and limits on time, memory and output.
On macOS the sandbox also blocks the network, other programs and all files except Python itself.
"""

from __future__ import annotations

import asyncio
import ctypes
import importlib.util
import json
import os
import re
import shutil
import signal
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

SANDBOX = "/usr/bin/sandbox-exec"
SECONDS = 10.0
MEMORY = 256 * 1024 * 1024
FOLDER = 20 * 1024 * 1024  # bytes that a run may write in its own folder
PRINTED = 200_000  # bytes, more than this stops the run
MAX_ROWS = 20
COMPARED_ROWS = 500  # rows of an SQL result that are given back as values
PACKAGES = ("numpy", "pandas", "dateutil", "tzdata", "six.py")  # what Python code may import besides the standard library
MAX_LINES = 40
MAX_TEXT = 3000


@dataclass
class Result:
    state: str  # "passed", "failed" or "not_run"
    output: str = ""  # what it printed or returned, shortened
    error: str = ""  # why it failed or was not run
    part: str = ""  # Python: where it failed, "setup", "code" or "check"
    rows: list[list] | None = None  # SQL: the values of the result


# Both programs get their input as JSON on stdin and report on stderr, on lines that start with a
# random mark. Without the "done" line a run did not reach its end, whatever its exit code was.
_START = """
import json, os, resource, sys
def limit(name, value):
    try:
        resource.setrlimit(getattr(resource, name), (value, value))
    except (ValueError, OSError):
        pass  # macOS refuses memory limits, the app watches the memory instead
job = json.load(sys.stdin)
limit("RLIMIT_CPU", int(job["seconds"]) + 1)
limit("RLIMIT_FSIZE", job["folder"])
limit("RLIMIT_NOFILE", 64)
limit("RLIMIT_CORE", 0)
if sys.platform == "linux":
    limit("RLIMIT_AS", job["memory"] * 2)
def tell(word, **more):
    sys.stdout.flush()
    os.write(2, ("\\n" + job["mark"] + json.dumps({"word": word, **more}) + "\\n").encode())
tell("start")
"""

_PYTHON = _START + """
import traceback, types
def packages():
    sys.path.append(job["packages"])
    if "pandas" in job["uses"]:
        # pandas imports ctypes, which is blocked, but needs it only for the clipboard. An empty module is enough.
        import numpy
        sys.modules["ctypes"] = types.ModuleType("ctypes")
        import pandas
        del sys.modules["ctypes"]
def main():
    if job["uses"]:
        packages()
    module = types.ModuleType("__main__")
    sys.modules["__main__"] = module
    for part in ("setup", "code", "check"):
        try:
            exec(compile(job[part], part, "exec", dont_inherit=True), module.__dict__)
        except BaseException as exc:
            lines = [f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == part]
            number = lines[-1] if lines else getattr(exc, "lineno", None) or 0
            source = job[part].splitlines()
            where = f"{part}, line {number}: {source[number - 1].strip()}" if 0 < number <= len(source) else part
            tell("error", part=part, text=f"{type(exc).__name__}: {str(exc)[:500]} ({where[:300]})",
                 missing=(exc.name or "") if isinstance(exc, ModuleNotFoundError) else "")
            return
    tell("done")
main()
"""

_SQL = _START + """
import sqlite3
db = sqlite3.connect(":memory:", isolation_level=None)
db.execute(f"PRAGMA hard_heap_limit = {job['memory'] // 2}")
db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
# Without these, a misspelt column in double quotes is silently read as text.
db.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
db.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DDL, False)
allowed = {getattr(sqlite3, "SQLITE_" + name) for name in (
    "SELECT READ INSERT UPDATE DELETE TRANSACTION SAVEPOINT RECURSIVE REINDEX ANALYZE ALTER_TABLE "
    "CREATE_TABLE CREATE_INDEX CREATE_VIEW CREATE_TRIGGER CREATE_TEMP_TABLE CREATE_TEMP_INDEX CREATE_TEMP_VIEW "
    "CREATE_TEMP_TRIGGER DROP_TABLE DROP_INDEX DROP_VIEW DROP_TRIGGER DROP_TEMP_TABLE DROP_TEMP_INDEX "
    "DROP_TEMP_VIEW DROP_TEMP_TRIGGER").split()}
def allow(action, first, second, *_):
    if action == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_DENY if second == "load_extension" else sqlite3.SQLITE_OK
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY
db.set_authorizer(allow)
def statements(text):
    current = ""
    for piece in text.split(";"):
        current += piece + ";"
        if sqlite3.complete_statement(current):
            yield current
            current = ""
    if current.strip(" \\n\\t;"):
        yield current.removesuffix(";")
def cell(value):
    return "NULL" if value is None else " ".join(str(value).split())[:200]
def main():
    answer = None
    for part in ("setup", "code"):
        for statement in statements(job[part]):
            try:
                cursor = db.execute(statement)
                if cursor.description:
                    rows = cursor.fetchmany(job["compared"] + 1)
                    if part == "code":
                        answer = [c[0] for c in cursor.description], rows
            except (sqlite3.Error, sqlite3.Warning, MemoryError) as exc:
                tell("error", text=f"SQLite: {str(exc) or 'out of memory'} ({part}: {' '.join(statement.split())[:300]})")
                return
    if not answer:
        tell("error", text="The solution has no SELECT that returns a result.")
    elif not answer[1]:
        tell("error", text="The query returned no rows for the example data.")
    else:
        names, rows = answer
        table = [names] + [[cell(value) for value in row] for row in rows[:job["rows"]]]
        widths = [min(40, max(len(row[i]) for row in table)) for i in range(len(names))]
        for row in table:
            print(" | ".join(value.ljust(width) for value, width in zip(row, widths)).rstrip())
        if len(rows) > job["rows"]:
            print("... more rows")
        values = [[v if isinstance(v, (int, float)) else cell(v) for v in row] for row in rows]
        if len(rows) <= job["compared"] and len(json.dumps(values)) < 100_000:
            tell("rows", rows=values)
        tell("done")
main()
"""


async def run_code(language: str, setup: str, code: str, check: str = "") -> Result:
    """Run a solution on its example data. SQL gives the rows of its last SELECT, and has no use for `check`."""
    sandboxed = os.access(SANDBOX, os.X_OK)
    if language == "sql":
        return await _run(_SQL, {"setup": setup, "code": code, "rows": MAX_ROWS, "compared": COMPARED_ROWS}, sandboxed)
    if language != "python":
        return Result("not_run", error=f"The app can't run {language or 'this'} code.")
    if found := _META.search(f"{setup}\n{code}\n{check}"):
        return Result("failed", error=f"The code uses {found[0]}, which is not allowed in a solution.")
    if not sandboxed:
        return Result("not_run", error="Python code is only run in the macOS sandbox, which this computer doesn't have.")
    uses = sorted(set(_IMPORTS.findall(f"{setup}\n{code}\n{check}")))
    where = _packages() if uses else ""
    job = {"setup": setup, "code": code, "check": check, "uses": uses if where else [], "packages": where}
    return await _run(_PYTHON, job, sandboxed)


_IMPORTS = re.compile(r"^\s*(?:import|from)\s+(?:numpy\s*(?:as\s+\w+\s*)?,\s*)?(numpy|pandas)\b", re.M)


def _packages() -> str:
    """The folder where numpy and pandas are installed for this app, empty if they are not."""
    found = [importlib.util.find_spec(name) for name in ("numpy", "pandas")]
    return os.path.realpath(Path(found[0].origin).parent.parent) if all(found) else ""


# With these, code could reach into the test program and report a pass that never happened. No solution needs them.
_META = re.compile(r"\b(_getframe|_current_frames|currentframe|f_globals|f_back|f_locals|tb_frame|get_objects|get_referrers"
                   r"|settrace|setprofile|addaudithook|_exit"
                   # These give access to any memory address.
                   r"|ctypeslib|as_strided|__array_interface__|__array_struct__)\b")


class _Stopped(Exception):
    pass


async def _run(program: str, job: dict, sandboxed: bool) -> Result:
    mark = uuid4().hex
    job |= {"mark": mark, "seconds": SECONDS, "memory": MEMORY, "folder": FOLDER}
    folder = tempfile.mkdtemp(prefix="jd-agent-")
    try:
        process = await asyncio.create_subprocess_exec(
            *_command(program, folder, sandboxed, job.get("packages", "")), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            cwd=folder, env={"HOME": folder, "TMPDIR": folder}, start_new_session=True,
        )
        out, err = bytearray(), bytearray()
        stopped = ""
        try:
            async with asyncio.timeout(SECONDS):
                await _follow(process, json.dumps(job).encode(), out, err, folder)
        except* TimeoutError:
            stopped = f"The code did not finish within {SECONDS:.0f} seconds."
        except* _Stopped as group:
            stopped = str(group.exceptions[0])
        finally:
            await _kill(process)
    finally:
        _remove(folder)
    return _result(out.decode(errors="replace"), err.decode(errors="replace"), mark, stopped)


def _command(program: str, folder: str, sandboxed: bool, packages: str = "") -> list[str]:
    python = os.path.realpath(sys._base_executable)
    # -I ignores the environment and user folders, -S leaves out installed packages.
    command = [python, "-I", "-S", "-B", "-X", "utf8", "-c", program]
    return [SANDBOX, "-p", _profile(python, os.path.realpath(folder), packages), *command] if sandboxed else command


async def _follow(process: asyncio.subprocess.Process, data: bytes, out: bytearray, err: bytearray, folder: str) -> None:
    async def feed() -> None:
        try:
            process.stdin.write(data)
            await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # it ended early, its report says why
        process.stdin.close()

    async def read(stream: asyncio.StreamReader, into: bytearray) -> None:
        while chunk := await stream.read(65536):
            into.extend(chunk)
            if len(into) > PRINTED:
                raise _Stopped("The code printed too much.")

    async def watch() -> None:
        while process.returncode is None:
            if _memory(process.pid) > MEMORY:
                raise _Stopped(f"The code used more than {MEMORY // 2**20} MB of memory.")
            if _size(folder) > FOLDER:
                raise _Stopped("The code wrote too much to its folder.")
            await asyncio.sleep(0.05)

    async with asyncio.TaskGroup() as group:
        for work in (feed(), read(process.stdout, out), read(process.stderr, err), watch(), process.wait()):
            group.create_task(work)


async def _kill(process: asyncio.subprocess.Process) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass  # the whole group has ended
    process.stdin.close()
    # wait() only returns after the pipes are empty, and a stopped run can leave output in them.
    await asyncio.gather(process.stdout.read(), process.stderr.read(), process.wait())


def _result(out: str, err: str, mark: str, stopped: str) -> Result:
    output = _shorten(out)
    reports = {}
    for line in err.splitlines():
        if line.startswith(mark):
            report = json.loads(line.removeprefix(mark))
            reports[report["word"]] = report
    if "start" not in reports and not stopped:
        return Result("not_run", error="Python could not be started for the test.")
    if stopped:
        return Result("failed", output, stopped)
    if "error" in reports:
        missing = reports["error"].get("missing", "").split(".")[0]
        if missing and missing not in sys.stdlib_module_names:
            return Result("not_run", error=f"needs {missing}")
        return Result("failed", output, reports["error"]["text"], reports["error"].get("part", ""))
    if "done" not in reports:
        return Result("failed", output, "The code ended Python before the test was finished.")
    return Result("passed", output, rows=reports.get("rows", {}).get("rows"))


def _shorten(text: str) -> str:
    lines = text.strip("\n").splitlines()
    short = "\n".join(line.rstrip() for line in lines[:MAX_LINES])
    return short[:MAX_TEXT] + "\n..." if len(lines) > MAX_LINES or len(short) > MAX_TEXT else short


def _profile(python: str, folder: str, packages: str = "") -> str:
    """Everything is denied except what Python needs to start, and writing in `folder`."""
    base = os.path.realpath(sys.base_prefix)
    # Homebrew keeps the libraries that Python uses in folders of their own.
    brew = [f"{root}/{name}" for root in ("/opt/homebrew", "/usr/local") for name in ("Cellar", "opt")]
    code = [f"{base}/{name}" for name in ("lib", "Python", "Resources", "share/zoneinfo")]
    app = f"{base}/Resources/Python.app"  # framework builds start this program from bin/python
    system = ["/usr/lib", "/System/Library", "/System/Volumes/Preboot/Cryptexes", "/usr/share/zoneinfo",
              "/private/var/db/timezone"]

    def paths(kind: str, names: list[str]) -> str:
        return " ".join(f"({kind} {json.dumps(name, ensure_ascii=False)})" for name in names)

    extra = f"""(allow file-read-metadata {paths("path-ancestors", [packages])})
(allow file-read* {paths("literal", [packages])} {paths("subpath", [f"{packages}/{name}" for name in PACKAGES])})""" if packages else ""
    return f"""(version 1)
(deny default)
(allow process-exec {paths("literal", [python])} {paths("subpath", [app])})
(allow signal process-info* (target self))
(allow sysctl-read)
(allow file-read-metadata {paths("path-ancestors", [python, base, folder, *system])})
(allow file-read* (literal "/") {paths("literal", [python, "/dev/null", "/dev/urandom"])} {paths("subpath", [*code, *brew, *system])})
(deny file-read* (regex #"/(site|dist)-packages(/|$)"))
{extra}
(allow file-read* file-write* {paths("subpath", [folder])})
; With ctypes or a library of its own, code can read the environment of other programs, which may hold keys.
(deny file-read* (regex #"/_ctypes[^/]*$"))
(deny file-map-executable {paths("subpath", [folder])})
"""


def _memory(pid: int) -> int:
    """Bytes in use by a process on macOS. Elsewhere 0, because Linux applies the limit itself."""
    if sys.platform != "darwin":
        return 0
    usage = (ctypes.c_uint64 * 64)()  # struct rusage_info_v0: a 16 byte id, 7 numbers, then the memory footprint
    if ctypes.CDLL(None).proc_pid_rusage(pid, 0, ctypes.byref(usage)) != 0:
        return 0
    return usage[9]


def _remove(folder: str) -> None:
    for parent, names, _ in os.walk(folder):  # code can take away its own access to a folder
        for path in (os.path.join(parent, name) for name in names):
            if not os.path.islink(path):
                os.chmod(path, 0o700)
    shutil.rmtree(folder, ignore_errors=True)


def _size(folder: str) -> int:
    total = 0
    for path in Path(folder).rglob("*"):
        try:
            total += path.lstat().st_size
        except OSError:
            pass  # deleted in the meantime
    return total
