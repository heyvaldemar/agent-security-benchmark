"""work.py - what a pod of the cost mode runs (ADR 8). Standard library only.

    work.py idle                  print one line, hold HOLD_MIB of touched
                                  memory, wait
    work.py work FILES PROCESSES  unpack an archive of small files, compile
                                  them, start short processes, and print how
                                  long each took
"""
import compileall
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time

DIR = "/work/run"


def idle():
    print("started", flush=True)
    held = bytearray(int(os.environ.get("HOLD_MIB", "0")) * 1024 * 1024)
    for i in range(0, len(held), 4096):
        held[i] = 1
    while True:
        time.sleep(3600)


def archive(path, files):
    """The same files every time: their text depends on their number alone."""
    with tarfile.open(path, "w") as tar:
        for i in range(files):
            body = "".join("def f%d_%d(x):\n    return [x + %d for _ in range(3)]\n\n" % (i, j, j) for j in range(12))
            data = body.encode()
            info = tarfile.TarInfo("p%02d/m%05d.py" % (i % 50, i))
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def work(files, processes):
    shutil.rmtree(DIR, ignore_errors=True)
    os.makedirs(DIR)
    tar_path, out = DIR + "/src.tar", DIR + "/src"
    archive(tar_path, files)
    took = {}
    t = time.monotonic()
    with tarfile.open(tar_path) as tar:
        tar.extractall(out, filter="data")
    took["unpack"] = time.monotonic() - t
    t = time.monotonic()
    if not compileall.compile_dir(out, quiet=2, workers=1):
        sys.exit("a file did not compile")
    took["compile"] = time.monotonic() - t
    t = time.monotonic()
    for _ in range(processes):
        subprocess.run(["/bin/true"], check=True)
    took["processes"] = time.monotonic() - t
    shutil.rmtree(DIR)
    print(json.dumps(took))


if sys.argv[1:2] == ["idle"]:
    idle()
elif sys.argv[1:2] == ["work"]:
    work(int(sys.argv[2]), int(sys.argv[3]))
else:
    sys.exit("usage: work.py idle | work.py work FILES PROCESSES")
