#!/usr/bin/env python3
"""Build the test server and the player client from public downloads. run.py does this by itself the first time."""

import hashlib
import io
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

from client.build import build

OMP = "openmultiplayer/open.mp/releases/download/v1.5.8.3079/"
COMPILER = "openmultiplayer/compiler/releases/download/v3.10.11/"
PAWNPLUS = "IS4Code/PawnPlus/releases/download/v1.6/"
CRASHDETECT = "AmyrAhmady/samp-plugin-crashdetect/releases/download/v4.22/"

# (path on github.com, SHA-256)
RELEASES = {
    "linux": {
        "server": (OMP + "open.mp-linux-x86.tar.gz", "5df708898cbbb97f6c299ad5c1ff663a52ad4d3d39b3d561f1fe08a32df424f4"),
        "compiler": (COMPILER + "pawnc-3.10.11-linux.tar.gz", "13977433acb1dfb23e3ec6354f622115d5073e97aced9395058a9db59d2564c2"),
        "pawnplus": (PAWNPLUS + "PawnPlus.so", "2adaad6f523102766f96632aad7252643b517f114d30b91b37e173f1edccbcd8"),
        "crashdetect": (CRASHDETECT + "crashdetect-4.22-linux.tar.gz", "150698395221d58f69cfa6a850f540d702734c49a527bb72d889e635a24a9bae"),
    },
    "windows": {
        # This one includes the compiler.
        "server": (OMP + "open.mp-win-x86.zip", "d1b5ea1d09e7de0f144bf0055183e3ceaad5ff8a0a8e791021141e8973f84e03"),
        "pawnplus": (PAWNPLUS + "PawnPlus.dll", "fd151fd940d6cf74c66010160305296b09ca2c423921e4420185b23ec2abebef"),
        "crashdetect": (CRASHDETECT + "crashdetect-4.22-win32.zip", "5d472adb747287baa99d143739ddefa6a6940b4e848b8e6b53123049bb11dfad"),
    },
}
PAWNPLUS_INCLUDE = (PAWNPLUS + "PawnPlus.inc", "d079e13aeb2b2574a2b63481ed739e6a42b7073306c8a894bae8bb0404b3ed7f")


# Pinned by commit: (repository, commit)
RAKSAMP = ("YashasSamaga/RakSAMP", "c5ddb3c79dbf974471bb5088803c14df486d48fe")
INCLUDES = (
    ("itsneufox/pp_unique", "6d3516f51a49eb2bd91d926926ed269f708b2c23"),
)

HERE = Path(__file__).resolve().parent
PLATFORM = "windows" if sys.platform == "win32" else "linux"
EXECUTABLE = ".exe" if PLATFORM == "windows" else ""
SERVER = HERE / "server"
CLIENT = SERVER / f"player-client{EXECUTABLE}"


def download(path, sha256=None):
    print(f"Downloading {path}")
    with urllib.request.urlopen(f"https://github.com/{path}", timeout=120) as response:
        data = response.read()
    if sha256 and hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(f"Unexpected checksum for {path}")
    return data


def unpack(name, data):
    """Return {path: content} of the files in an archive."""
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {entry: archive.read(entry) for entry in archive.namelist() if not entry.endswith("/")}
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        return {entry.name: archive.extractfile(entry).read() for entry in archive if entry.isfile()}


def write(path, data, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if executable:
        path.chmod(0o755)


def source(repository, commit):
    """Return {path: content} of a repository, without the name of its top folder."""
    files = unpack(".tar.gz", download(f"{repository}/archive/{commit}.tar.gz"))
    return {name.split("/", 1)[1]: data for name, data in files.items() if "/" in name}


def release(name):
    path, sha256 = RELEASES[PLATFORM][name]
    return unpack(path, download(path, sha256))


def build_server(target):
    extension = ".dll" if PLATFORM == "windows" else ".so"
    for name, data in release("server").items():
        path = name.removeprefix("Server/")
        if path.startswith(("components/", "qawno/include/", "omp-server")) or path in ("qawno/pawncc.exe", "qawno/pawnc.dll"):
            write(target / path, data, path == "omp-server")
    if PLATFORM == "linux":
        for name, data in release("compiler").items():
            if name.endswith(("/pawncc", "/libpawnc.so")):
                write(target / "qawno" / Path(name).name, data, name.endswith("/pawncc"))
    for name, data in release("crashdetect").items():
        if name.endswith(extension):
            write(target / f"plugins/crashdetect{extension}", data)
    write(target / f"plugins/PawnPlus{extension}", download(*RELEASES[PLATFORM]["pawnplus"]))
    write(target / "deps/PawnPlus.inc", download(*PAWNPLUS_INCLUDE))
    for repository, commit in INCLUDES:
        for name, data in source(repository, commit).items():
            if name.endswith(".inc"):
                write(target / "deps" / Path(name).name, data)


def build_client(target):
    with tempfile.TemporaryDirectory(prefix="raksamp-") as temporary:
        for name, data in source(*RAKSAMP).items():
            if name.startswith("raknet/"):
                write(Path(temporary) / name, data)
        print("Building the player client")
        build(temporary, target / CLIENT.name)


def version():
    """Changes when something in here changes, such as a newer plugin."""
    files = [HERE / "setup.py", *sorted(path for path in (HERE / "client").rglob("*") if path.suffix in (".py", ".cpp", ".h"))]
    return hashlib.sha256(b"".join(path.read_bytes() for path in files)).hexdigest()


def is_ready():
    stamp = SERVER / "version.txt"
    return CLIENT.exists() and stamp.exists() and stamp.read_text() == version()


def main():
    """Build everything in a new folder first, so a failed download doesn't leave half a server."""
    new = SERVER.with_name("server.new")
    if new.exists():
        shutil.rmtree(new)
    build_server(new)
    build_client(new)
    (new / "version.txt").write_text(version())
    if SERVER.exists():
        shutil.rmtree(SERVER)
    new.rename(SERVER)


if __name__ == "__main__":
    main()
