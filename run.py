#!/usr/bin/env python3
"""Run the tests of a library in temporary open.mp servers that only this computer can reach.

    python3 run.py <folder of the library>
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent))
from players import Client  # noqa: E402
import setup  # noqa: E402

WINDOWS = setup.PLATFORM == "windows"
MODULE = ".dll" if WINDOWS else ".so"


class Failed(Exception):
    pass


def link(file, target):
    if not file.exists():
        raise Failed(f"{file} doesn't exist")
    # Windows only allows symbolic links with special rights.
    (shutil.copy if WINDOWS else os.symlink)(file, target)


class Server:
    """A running server, for the tests with players."""

    def __init__(self, port, log):
        self.port, self.log_file = port, log
        self.client = None

    def join(self, name, **options):
        self.client = self.client or Client(self.port)
        return self.client.join(name, **options)

    def log(self):
        return self.log_file.read_text(encoding="utf-8", errors="replace")

    def close(self):
        if self.client:
            self.client.close()


class Test:
    def __init__(self, library, includes, name, script, defines=None, source=None, filterscripts=(), autoload=True,
                 plugins=("crashdetect", "PawnPlus"), components=(), files=None, flags=(), around=None,
                 expected=(), forbidden=(), players=None, errors=(), errors_allowed=False, max_players=20, timeout=60):
        """script is the gamemode, the name of a .pwn in the library's tests folder.

        defines: {name: value} for the compiler
        source: the code of the gamemode, if it isn't in a file
        filterscripts: scripts to compile too; autoload=False if the gamemode loads them itself
        plugins: "FileManager" and "mysql" are also possible
        components: ("sscanf",) if the script needs sscanf
        files: {path in the server's folder: text}
        flags: more options for the compiler
        around: a context manager for something that the test needs, such as a database. It gives more defines.
        expected: texts that must be in the log exactly once, or (text, how many times)
        forbidden: texts that must not be in the log
        players: a function that gets the Server. It is used instead of a "_RESULT failures=0" line.
        errors: the numbers of the run time errors that must be in the log, in that order
        errors_allowed: the script makes run time errors on purpose
        """
        self.library, self.includes, self.name, self.script = library, includes, name, script
        self.defines, self.source, self.filterscripts, self.autoload = defines or {}, source, filterscripts, autoload
        self.plugins, self.components, self.files, self.flags = plugins, components, files or {}, flags
        self.around = around or contextlib.nullcontext
        self.expected, self.forbidden, self.errors = expected, forbidden, list(errors)
        self.players, self.errors_allowed, self.max_players, self.timeout = players, errors_allowed, max_players, timeout

    def compile(self, source, output, defines):
        folders = [self.library, self.library / "includes", self.library / "tests", *self.includes, setup.SERVER / "deps"]
        build = subprocess.run(
            [
                str(setup.SERVER / f"qawno/pawncc{setup.EXECUTABLE}"), str(source),
                *(f"-i{folder}" for folder in folders if folder.is_dir()),
                *(f"{name}={value}" for name, value in defines.items()),
                "-;+", "-(+", "-d3", "-Z+", *self.flags, f"-o{output}",
            ],
            cwd=setup.SERVER, env={**os.environ, "LD_LIBRARY_PATH": str(setup.SERVER / "qawno")}, capture_output=True, text=True, timeout=120,
        )
        if build.returncode or "warning " in build.stdout + build.stderr:
            raise Failed(f"{build.stdout}{build.stderr}{source.name} failed to compile or produced warnings")

    def prepare(self, folder, defines):
        for name in ("components", "plugins", "gamemodes", "filterscripts", "scriptfiles"):
            (folder / name).mkdir()
        components = setup.SERVER / "components"
        if (components / "LINUX/default").is_dir():
            components = components / "LINUX/default"
        for component in components.glob(f"*{MODULE}"):
            link(component, folder / "components" / component.name)
        for component in self.components:
            link(setup.SERVER / "extra" / f"{component}{MODULE}", folder / "components" / f"{component}{MODULE}")
        for plugin in self.plugins:
            link(setup.SERVER / "plugins" / f"{plugin}{MODULE}", folder / "plugins" / f"{plugin}{MODULE}")
        for path, text in self.files.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_bytes(text.encode())
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        (folder / "config.json").write_text(json.dumps({
            "name": "isolated tests",
            "announce": False,
            "max_players": self.max_players,
            "max_bots": 10,
            "network": {"bind": "127.0.0.1", "port": port},
            "pawn": {
                "legacy_plugins": list(self.plugins),
                "main_scripts": [self.script],
                "side_scripts": [f"filterscripts/{name}" for name in self.filterscripts] if self.autoload else [],
            },
            "rcon": {"enable": False, "password": "isolated-test-only"},
        }, indent=2))

        source = self.library / f"tests/{self.script}.pwn"
        if self.source:
            source = folder / f"{self.script}.pwn"
            source.write_text(self.source, encoding="utf-8")
        self.compile(source, folder / f"gamemodes/{self.script}.amx", {**self.defines, **defines})
        for name in self.filterscripts:
            self.compile(self.library / f"tests/{name}.pwn", folder / f"filterscripts/{name}.amx", {})
        return port

    def wait_for(self, process, log, text, seconds):
        """Return True if the text is in the log, False if the server stopped without it."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            running = process.poll() is None
            if text.encode() in log.read_bytes():
                return True
            if not running:
                return False
            time.sleep(0.1)
        raise Failed(f"The server did not finish within {seconds} seconds")

    def run(self):
        """Run the test. Returns the problem, or None."""
        with tempfile.TemporaryDirectory(prefix="pp_kit_tests-", ignore_cleanup_errors=True) as temporary:
            folder = Path(temporary)
            log = folder / "server-output.txt"
            log.touch()
            try:
                with self.around() as defines:
                    self.serve(folder, log, self.prepare(folder, defines or {}))
            except Exception as error:
                detail = str(error) if isinstance(error, Failed) else traceback.format_exc()
                return f"{log.read_text(encoding='utf-8', errors='replace')}\n{detail}"
        return None

    def serve(self, folder, log, port):
        with log.open("wb") as output:
            process = subprocess.Popen([str(setup.SERVER / f"omp-server{setup.EXECUTABLE}")], cwd=folder, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
        stopped = False
        try:
            if self.players:
                if not self.wait_for(process, log, "Legacy Network started on", self.timeout):
                    raise Failed("The server stopped before it was ready")
                server = Server(port, log)
                try:
                    self.players(server)
                finally:
                    server.close()
                if process.poll() is not None:
                    raise Failed(f"The server stopped with exit code {process.returncode}")
            else:
                self.wait_for(process, log, "_RESULT failures=", self.timeout)
                # open.mp sometimes hangs while it shuts down, so don't wait long for that.
                try:
                    process.wait(5)
                    stopped = True
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()

        text = log.read_text(encoding="utf-8", errors="replace")
        if stopped and process.returncode:
            raise Failed(f"The server stopped with exit code {process.returncode}")
        if not self.players and "_RESULT failures=0" not in text:
            raise Failed("The tests didn't end with \"_RESULT failures=0\"")
        for problem in ("Could not load plugin", "FAIL:", *(() if self.errors_allowed else ("[Error]",)), *self.forbidden):
            if problem in text:
                raise Failed(f"In the log: {problem}")
        errors = [int(number) for number in re.findall(r"Run time error (\d+)", text)]
        if errors != self.errors and not self.errors_allowed:
            raise Failed(f"Run time errors in the log: {errors}, and not {self.errors}")
        for wanted in self.expected:
            wanted, times = (wanted, 1) if isinstance(wanted, str) else wanted
            if text.count(wanted) != times:
                raise Failed(f"{text.count(wanted)} times in the log, and not {times}: {wanted}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("library", type=Path, help="folder of the library, with tests/tests.py")
    parser.add_argument("--only", help="run only the tests with this text in their name")
    parser.add_argument("--include-dir", type=Path, action="append", default=[], help="another folder with includes, before the downloaded ones")
    parser.add_argument("--jobs", type=int, default=2, help="how many tests run at the same time")
    args = parser.parse_args()
    library = args.library.resolve()
    if not setup.is_ready():
        setup.main()

    specification = importlib.util.spec_from_file_location("library_tests", library / "tests/tests.py")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    tests = []
    module.tests(lambda *values, **options: tests.append(Test(library, [folder.resolve() for folder in args.include_dir], *values, **options)))
    tests = [test for test in tests if not args.only or args.only in test.name]
    if not tests:
        raise SystemExit("There are no tests to run")

    failed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        for test, problem in zip(tests, pool.map(Test.run, tests)):
            if problem:
                failed += 1
                print(problem)
            print(f"{'FAILED' if problem else 'PASS'}: {test.name}", flush=True)
    if failed:
        raise SystemExit(f"{failed} of {len(tests)} tests failed")


if __name__ == "__main__":
    main()
