"""Build the player client from RakSAMP's network code, on Linux or Windows."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"

# The parts of RakNet that a client needs.
RAKNET = """
BitStream CheckSum DataBlockEncryptor DataCompressor DS_ByteQueue DS_HuffmanEncodingTree EncodeClassName GetTime
InternalPacketPool LinuxStrings NetworkIDGenerator NetworkTypes PluginInterface RakClient RakNetStatistics
RakNetworkFactory RakPeer rakserver RakSleep Rand ReliabilityLayer rijndael RPCMap SHA1 SimpleMutex SocketLayer
StringCompressor StringTable SystemAddressList SAMP/samp_auth SAMP/samp_netencr SAMP/SAMPRPC
""".split()


def build(raksamp, output, compiler=None, windows=WINDOWS):
    """Compile with the RakSAMP source in the folder raksamp, and write the program to output."""
    compiler = compiler or os.environ.get("CXX") or "g++"
    if not shutil.which(compiler):
        raise SystemExit(f"{compiler} is needed to build the player client")
    raknet = Path(raksamp) / "raknet"
    objects = Path(raksamp) / "build"
    objects.mkdir(exist_ok=True)
    flags = ["-O1", "-w", "-fpermissive", "-fno-strict-aliasing", "-DRAKSAMP_CLIENT", "-DNETCODE_CONNCOOKIELULZ=0x6969",
             f"-I{HERE / 'compat'}", f"-I{raknet}", f"-I{raknet / 'SAMP'}"]
    if not windows:
        flags.append("-D__int8=char")
    if not WINDOWS:
        # Some file names in the source have the wrong case.
        flags.append(f"-I{HERE / 'compat/case'}")

    # All players share this buffer, and each one sends from its own thread.
    for name in ("samp_netencr.h", "samp_netencr.cpp"):
        path = raknet / "SAMP" / name
        text = path.read_text(encoding="latin-1")
        path.write_text(re.sub(r"^(extern )?(unsigned char encrBuffer)", r"\1__thread \2", text, flags=re.MULTILINE), encoding="latin-1")

    def compile_file(source, standard):
        target = objects / f"{source.stem}.o"
        result = subprocess.run([compiler, f"-std={standard}", *flags, "-c", str(source), "-o", str(target)], capture_output=True, text=True)
        if result.returncode:
            raise SystemExit(f"{source.name} failed to compile\n{result.stderr}")
        return str(target)

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        jobs = [pool.submit(compile_file, raknet / f"{name}.cpp", "gnu++98") for name in RAKNET]
        jobs.append(pool.submit(compile_file, HERE / "client.cpp", "gnu++11"))
        files = [job.result() for job in jobs]
    libraries = ["-static", "-lws2_32", "-lwinmm"] if windows else ["-lpthread"]
    result = subprocess.run([compiler, *files, *libraries, "-o", str(output)], capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f"The player client failed to link\n{result.stderr}")
