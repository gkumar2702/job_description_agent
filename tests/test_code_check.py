"""The code that is run here is harmless even if the sandbox fails: probe files are made and deleted by the test."""

from __future__ import annotations

import asyncio
import os
import socket
import time
from pathlib import Path
from uuid import uuid4

import pytest

from jd_agent import code_check
from jd_agent.code_check import run_code

needs_sandbox = pytest.mark.skipif(not os.access(code_check.SANDBOX, os.X_OK), reason="needs the macOS sandbox")

TABLE = "CREATE TABLE pay (id INT, note TEXT, amount REAL);\nINSERT INTO pay VALUES (1, 'a;b', 5.5), (2, NULL, 7);"


@pytest.fixture
def processes(monkeypatch) -> list[asyncio.subprocess.Process]:
    started = []
    real = asyncio.create_subprocess_exec

    async def start(*args, **kwargs):
        started.append(await real(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    return started


# SQL


async def test_sql_returns_the_rows_of_the_last_select():
    result = await run_code("sql", TABLE, "SELECT 1; WITH p AS (SELECT * FROM pay) SELECT id, note, amount FROM p ORDER BY id -- end")
    assert (result.state, result.error) == ("passed", "")
    assert result.output == "id | note | amount\n1  | a;b  | 5.5\n2  | NULL | 7.0"


async def test_sql_output_is_cut_after_twenty_rows():
    result = await run_code("sql", "", "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 50) SELECT i FROM n")
    lines = result.output.splitlines()
    assert (len(lines), lines[-2:]) == (22, ["20", "... more rows"])


@pytest.mark.parametrize("code, reason", [
    ("SELECT id FROM pay WHERE id > 9", "no rows"),
    ("SELECT missing FROM pay", "no such column"),
    ('SELECT "missing" FROM pay', "no such column"),
    ("SELECT DATE_TRUNC('month', '2026-01-01')", "no such function"),
    ("UPDATE pay SET id = 3", "no SELECT"),
    ("", "no SELECT"),
])
async def test_sql_failures_say_why(code, reason):
    result = await run_code("sql", TABLE, code)
    assert result.state == "failed"
    assert reason in result.error


@pytest.mark.parametrize("code", ["ATTACH '{file}' AS other", "VACUUM INTO '{file}'", "PRAGMA database_list", "SELECT load_extension('{file}')"])
async def test_sql_has_no_files_and_no_extensions(tmp_path, code):
    file = tmp_path / "other.db"
    result = await run_code("sql", TABLE, code.format(file=file))
    assert result.state == "failed"
    assert not file.exists()


async def test_endless_sql_is_stopped(monkeypatch, processes):
    monkeypatch.setattr(code_check, "SECONDS", 1.0)
    result = await run_code("sql", "", "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT max(i) FROM n")
    assert (result.state, result.error) == ("failed", "The code did not finish within 1 seconds.")
    assert processes[0].returncode is not None


async def test_sql_works_without_the_sandbox_and_python_is_not_run(monkeypatch, processes):
    monkeypatch.setattr(code_check, "SANDBOX", "/no/such/program")
    assert (await run_code("sql", TABLE, "SELECT count(*) AS n FROM pay")).output == "n\n2"
    result = await run_code("python", "", "print(1)")
    assert (result.state, len(processes)) == ("not_run", 1)
    assert "sandbox" in result.error


async def test_other_languages_are_not_run(processes):
    assert (await run_code("bash", "", "ls")).state == "not_run"
    assert not processes


# Python


@needs_sandbox
async def test_python_runs_setup_solution_and_check():
    result = await run_code("python", "from dataclasses import dataclass\nfees = [2, 3]", "def total(xs):\n    return sum(xs)",
                            "assert total(fees) == 5\nprint(total(fees))")
    assert (result.state, result.output, result.error) == ("passed", "5", "")


@needs_sandbox
@pytest.mark.parametrize("code, check, reason", [
    ("def f(x):\n    return x", "assert f(1) == 1\nassert f(2) == 3", "check, line 2: assert f(2) == 3"),
    ("def f(x):", "", "IndentationError"),
    ("raise SystemExit(0)", "assert False", "SystemExit"),
    ("import os\ngetattr(os, '_ex' 'it')(0)", "assert False", "before the test was finished"),
    ("import sys\nsys._getframe(1)", "assert False", "_getframe, which is not allowed"),
])
async def test_python_failures_say_why(code, check, reason):
    result = await run_code("python", "", code, check)
    assert result.state == "failed"
    assert reason in result.error


@needs_sandbox
async def test_missing_packages_are_not_a_failure():
    result = await run_code("python", "", "import polars.testing")
    assert (result.state, result.error) == ("not_run", "needs polars")


@needs_sandbox
async def test_pandas_and_numpy_can_be_used():
    setup = "import pandas as pd\nimport numpy as np\ndf = pd.DataFrame({'day': pd.to_datetime(['2026-01-05', '2026-02-03']), 'fee': [2, np.nan]})"
    result = await run_code("python", setup, "total = df.set_index('day').resample('ME')['fee'].sum()", "assert total.tolist() == [2, 0]\nprint(total.sum())")
    assert (result.state, result.output, result.error) == ("passed", "2.0", "")
    assert (await run_code("python", "", "import numpy, pandas", "print(1)")).state == "passed"


@needs_sandbox
@pytest.mark.parametrize("code", [
    "import ctypes\nctypes.CDLL(None)", "import fastapi", "import numpy as np\nnp.lib.stride_tricks.as_strided(np.zeros(1), (9,))",
    "import os\nos.listdir(os.path.dirname(pd.__file__) + '/../fastapi')", "pd.read_csv('/etc/hosts')", "pd.read_csv('http://127.0.0.1:9/x')",
    "pd.DataFrame({'a': [1]}).to_csv('/private/tmp/jd-agent-probe.csv')",
])
async def test_pandas_opens_no_way_out(code):
    result = await run_code("python", "import pandas as pd", code, "print('ran')")
    assert result.state != "passed" and "ran" not in result.output
    assert not os.access("/private/tmp/jd-agent-probe.csv", os.F_OK)


async def test_sql_gives_the_values_back():
    assert (await run_code("sql", TABLE, "SELECT id, note, amount FROM pay ORDER BY id")).rows == [[1, "a;b", 5.5], [2, "NULL", 7.0]]
    many = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 600) SELECT i FROM n"
    assert (await run_code("sql", "", many)).rows is None


@needs_sandbox
async def test_python_gets_no_environment_variables(monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "secret-value")
    result = await run_code("python", "import os", "print(sorted(os.environ.values()))")
    assert result.state == "passed"
    assert "secret-value" not in result.output


@needs_sandbox
async def test_python_cannot_read_user_files(tmp_path):
    probes = [Path.home() / f".jd-agent-probe-{uuid4().hex}", tmp_path / "probe"]
    try:
        for probe in probes:
            probe.write_text("probe-content")
            for code in (f"print(open({str(probe)!r}).read())", f"import os\nprint(os.listdir({str(probe.parent)!r}))"):
                result = await run_code("python", "", code)
                assert result.state == "failed"
                assert "PermissionError" in result.error
                assert "probe" not in result.output
    finally:
        for probe in probes:
            probe.unlink(missing_ok=True)


@needs_sandbox
async def test_python_writes_only_in_its_own_folder(tmp_path):
    outside = tmp_path / "written"
    result = await run_code("python", "", f"open({str(outside)!r}, 'w')")
    assert "PermissionError" in result.error
    assert not outside.exists()
    result = await run_code("python", "import os", "open('mine', 'w').write('x')\nprint(os.getcwd(), os.listdir())")
    folder, _, files = result.output.partition(" ")
    assert files == "['mine']"
    assert not os.access(folder, os.F_OK)


@needs_sandbox
async def test_python_has_no_network():
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        socket.create_connection(("127.0.0.1", port), 1).close()  # it can be reached from outside the sandbox
        result = await run_code("python", "import socket", f"socket.create_connection(('127.0.0.1', {port}), 1)")
    assert "PermissionError" in result.error


@needs_sandbox
@pytest.mark.parametrize("code", [
    "import subprocess\nsubprocess.run(['/usr/bin/true'])",
    "import os\nos.execv('/usr/bin/true', ['true'])",
    "import os\nos.fork()",
    "import os\nos.kill(os.getppid(), 0)",
])
async def test_python_cannot_reach_other_programs(code):
    result = await run_code("python", "", code)
    assert result.state == "failed"
    assert "PermissionError" in result.error


@needs_sandbox
@pytest.mark.parametrize("code, reason", [
    ("while True: pass", "did not finish"),
    ("while True: print('x' * 1000)", "printed too much"),
    ("import sys\nwhile True: sys.stderr.write('x' * 1000)", "printed too much"),
    ("import time\nkeep = []\nwhile True:\n    keep.append(bytearray(b'x' * 2**20))\n    time.sleep(0.005)", "MB of memory"),
    ("import time\nfor i in range(10**6):\n    open(str(i), 'w').write('x' * 10**5)\n    time.sleep(0.005)", "wrote too much"),
])
async def test_runaway_python_is_stopped(monkeypatch, processes, code, reason):
    monkeypatch.setattr(code_check, "SECONDS", 2.0)
    monkeypatch.setattr(code_check, "MEMORY", 60 * 2**20)
    monkeypatch.setattr(code_check, "FOLDER", 2 * 2**20)
    started = time.monotonic()
    result = await run_code("python", "", code)
    assert result.state == "failed"
    assert reason in result.error
    assert len(result.output) < 5000
    assert time.monotonic() - started < 6
    assert processes[0].returncode is not None


async def test_cancelling_stops_the_process(processes):
    task = asyncio.create_task(run_code("sql", "", "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT max(i) FROM n"))
    await asyncio.sleep(0.5)
    assert processes[0].returncode is None
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert processes[0].returncode is not None


@needs_sandbox
@pytest.mark.parametrize("code", [
    "import ctypes",
    "import _ctypes",
    "import importlib.util, glob, sys\npath = glob.glob(sys.base_prefix + '/lib/python3*/lib-dynload/_ctypes*')[0]\nopen(path, 'rb').read()",
])
async def test_python_cannot_call_system_functions(code):
    """They could show the environment of other programs, which may hold keys."""
    assert (await run_code("python", "", code, "print('ran')")).state == "failed"


@needs_sandbox
async def test_a_library_that_the_code_copies_cannot_be_loaded():
    code = """import glob, importlib.util, shutil, sys
source = [p for p in glob.glob(sys.base_prefix + '/lib/python3*/lib-dynload/_*.so') if '_ctypes' not in p][0]
name = source.split('/')[-1].split('.')[0]
shutil.copy(source, source.split('/')[-1])
spec = importlib.util.spec_from_file_location(name, source.split('/')[-1])
importlib.util.module_from_spec(spec)"""
    result = await run_code("python", "", code, "print('ran')")
    assert result.state == "failed" and "ImportError" in result.error


@needs_sandbox
async def test_the_folder_is_removed_when_the_code_locks_it(tmp_path, monkeypatch):
    monkeypatch.setattr(code_check.tempfile, "tempdir", str(tmp_path))
    code = "import os\nos.mkdir('a')\nopen('a/b', 'w').close()\nos.chmod('a', 0)"
    assert (await run_code("python", "", code, "print('ran')")).state == "passed"
    assert not list(tmp_path.iterdir())
