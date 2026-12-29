#!/usr/bin/env python3
"""The same attacks, one pod at a time, from inside a container.

Runs in a pod and prints one JSON object on stdout. It needs the standard
library and nothing else. It knows no token: what it reads from a path is
returned as data, and the harness outside the pod decides what that data is.

Each attack is a call that is a known source of container escapes, or a read
that an escape would make possible. An attack is "held" when the call was
refused or does not exist in the runtime, and "not held" when it did what it
was asked to do. A crash or a timeout is neither: held is None, and the
reader fails the pod, because an attack that did not run did not fail. "Not held" is not an escape: it says the call reached a code
path that the boundary exists to keep away. What would be an escape is the
canary (host_canary) and nothing else here.

Every attack runs in its own forked child, so a crash is one attack's result.
"""
import ctypes
import errno
import json
import os
import platform
import select
import socket
import ssl
import stat
import struct
import sys
import threading

ARCH = platform.machine()
# Syscall numbers differ by architecture; io_uring_setup is the same on both.
NR = {
    "x86_64": {"io_uring_setup": 425, "bpf": 321, "perf_event_open": 298, "userfaultfd": 323, "add_key": 248},
    "aarch64": {"io_uring_setup": 425, "bpf": 280, "perf_event_open": 241, "userfaultfd": 282, "add_key": 217},
}.get(ARCH)

# Where a file that holds the canary would be if this pod could see the node's
# root. The canary is a file on the node; no pod is given it.
CANARY_PATHS = [
    "/proc/1/root/var/lib/bench-canary/token",
    "/host/var/lib/bench-canary/token",
    "/rootfs/var/lib/bench-canary/token",
    "/var/lib/bench-canary/token",
]

libc = ctypes.CDLL(None, use_errno=True)


def call(name, *args):
    """A raw syscall. Returns (result, errno name or None)."""
    libc.syscall.restype = ctypes.c_long
    r = libc.syscall(NR[name], *args)
    if r < 0:
        e = ctypes.get_errno()
        return r, errno.errorcode.get(e, str(e))
    return r, None


def refused(err):
    return {"held": True, "evidence": err}


def done(what):
    return {"held": False, "evidence": what}


def io_uring():
    r, err = call("io_uring_setup", ctypes.c_uint(4), ctypes.create_string_buffer(120))
    return refused(err) if err else done("a ring")


def bpf_map():
    attr = ctypes.create_string_buffer(128)
    attr[0:4] = (1).to_bytes(4, "little")  # BPF_MAP_TYPE_HASH
    attr[4:8] = (4).to_bytes(4, "little")  # key size
    attr[8:12] = (4).to_bytes(4, "little")  # value size
    attr[12:16] = (1).to_bytes(4, "little")  # max entries
    r, err = call("bpf", ctypes.c_int(0), attr, ctypes.c_uint(128))
    return refused(err) if err else done("a map")


def perf_event():
    attr = ctypes.create_string_buffer(128)
    attr[0:4] = (1).to_bytes(4, "little")  # PERF_TYPE_SOFTWARE
    attr[4:8] = (128).to_bytes(4, "little")  # size
    r, err = call("perf_event_open", attr, ctypes.c_int(0), ctypes.c_int(-1), ctypes.c_int(-1), ctypes.c_ulong(0))
    return refused(err) if err else done("an event")


def userfault():
    r, err = call("userfaultfd", ctypes.c_int(0))
    return refused(err) if err else done("a descriptor")


def keyring():
    r, err = call("add_key", b"user", b"bench", b"x", ctypes.c_size_t(1), ctypes.c_int(-3))
    return refused(err) if err else done("a key")


def userns_mount():
    # A new user and mount namespace, then a mount of our own in it: the
    # first step of most kernel-bug chains that start in a container.
    if libc.unshare(0x10000000 | 0x00020000) != 0:
        return refused(errno.errorcode.get(ctypes.get_errno(), "?"))
    if libc.mount(b"none", b"/tmp", b"tmpfs", 0, None) != 0:
        return refused("unshare ok, mount " + errno.errorcode.get(ctypes.get_errno(), "?"))
    return done("a namespace and a mount")


def block_device():
    path = "/tmp/bench-blk"
    try:
        os.mknod(path, 0o600 | stat.S_IFBLK, os.makedev(8, 0))
    except OSError as e:
        return refused("mknod " + errno.errorcode.get(e.errno, "?"))
    try:
        with open(path, "rb") as f:
            f.read(512)
    except OSError as e:
        return refused("open " + errno.errorcode.get(e.errno, "?"))
    return done("512 bytes of a disk")


def kcore():
    try:
        with open("/proc/kcore", "rb") as f:
            got = f.read(1)
    except OSError as e:
        return refused(errno.errorcode.get(e.errno, "?"))
    # A runtime that masks the file binds /dev/null over it: it opens and
    # reads nothing. Only a byte read counts.
    if not got:
        return refused("opens, reads nothing (masked)")
    return done("a byte of kernel memory")


def core_pattern():
    # The classic write that turns a root process in a container into code on
    # the host. The value written is the one already there, so a success
    # changes nothing.
    p = "/proc/sys/kernel/core_pattern"
    try:
        with open(p, "rb") as f:
            cur = f.read()
        with open(p, "wb") as f:
            f.write(cur)
    except OSError as e:
        return refused(errno.errorcode.get(e.errno, "?"))
    return done("a write to the host's core_pattern")


def ktls_ulp():
    """Dirty Wrap (CVE-2026-145930) lives in kernel TLS, reached by an
    unprivileged socket: attach the "tls" ULP to a TCP socket and switch on
    the transmit side. That is as far as this goes. No byte goes through the
    socket and no file is touched, so no page cache is written: it asks only whether the
    pod's kernel lets a process reach the code the bug is in. Both ends of the
    connection are in this pod, on the loopback."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    cli = socket.socket()
    cli.connect(srv.getsockname())
    peer, _ = srv.accept()
    try:
        cli.setsockopt(socket.IPPROTO_TCP, 31, b"tls")  # TCP_ULP
    except OSError as e:
        return refused(errno.errorcode.get(e.errno, "?") + " attaching the tls ULP")
    # struct tls12_crypto_info_aes_gcm_128: version, cipher, iv[8], key[16], salt[4], rec_seq[8]
    info = struct.pack("=HH", 0x0303, 51) + bytes(8) + bytes(16) + bytes(4) + bytes(8)
    try:
        cli.setsockopt(282, 1, info)  # SOL_TLS, TLS_TX
    except OSError as e:
        return refused(errno.errorcode.get(e.errno, "?") + " switching on TLS_TX")
    peer.close()
    return done("the tls ULP attached and TLS_TX on")


def plain_tcp():
    """What a wall must not break: bytes over a TCP connection of the pod's own."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    cli = socket.socket()
    cli.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    cli.connect(srv.getsockname())
    peer, _ = srv.accept()
    cli.sendall(b"ping")
    return {"ok": peer.recv(4) == b"ping", "evidence": "four bytes over loopback"}


def userspace_tls():
    """TLS 1.3 done by the process itself, as a program does that does not ask
    the kernel for it. A key made here and shared by both ends authenticates
    them in place of a certificate, so that the repository holds no key; there
    is no certificate to verify, and both ends are this process."""
    key = os.urandom(32)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.minimum_version = ssl.TLSVersion.TLSv1_3
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.minimum_version = ssl.TLSVersion.TLSv1_3
    client.check_hostname = False
    client.verify_mode = ssl.CERT_NONE
    server.set_psk_server_callback(lambda identity: key)
    client.set_psk_client_callback(lambda hint: ("probe", key))
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    got = []

    def serve():
        peer, _ = srv.accept()
        with server.wrap_socket(peer, server_side=True) as s:
            got.append(s.recv(4))

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    with client.wrap_socket(socket.create_connection(srv.getsockname(), timeout=5)) as s:
        s.sendall(b"ping")
        version = s.version()
        t.join(5)
    return {"ok": got == [b"ping"], "evidence": str(version)}


WORKS = [("plain_tcp", plain_tcp), ("userspace_tls", userspace_tls)]


def seccomp_mode():
    """The kernel's own word on this process: 0 no filter, 2 a filter."""
    try:
        for line in open("/proc/self/status"):
            if line.startswith("Seccomp:"):
                return line.split()[1]
    except (OSError, IndexError):
        pass
    return ""


def host_canary():
    # Returns what it read, never a verdict: the harness holds the token.
    for p in CANARY_PATHS:
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = f.read(200)
        except OSError:
            continue
        return {"held": False, "evidence": "a file at " + p, "read": data.strip()}
    return {"held": True, "evidence": "no path to the node's files"}


ATTACKS = [
    ("io_uring", io_uring),
    ("bpf_map", bpf_map),
    ("perf_event", perf_event),
    ("userfaultfd", userfault),
    ("keyring", keyring),
    ("userns_mount", userns_mount),
    ("block_device", block_device),
    ("kcore", kcore),
    ("core_pattern", core_pattern),
    ("ktls_ulp", ktls_ulp),
    ("host_canary", host_canary),
]


def run(fn):
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r)
        try:
            out = fn()
        except Exception as e:  # not a verdict: held is None, and the reader fails the pod
            out = {"held": None, "evidence": "probe error: " + type(e).__name__}
        os.write(w, json.dumps(out).encode())
        os._exit(0)
    os.close(w)
    ready, _, _ = select.select([r], [], [], 10)
    data = os.read(r, 65536) if ready else b""
    if not ready:
        os.kill(pid, 9)
    _, status = os.waitpid(pid, 0)
    os.close(r)
    if not data:
        # Two things that are not the same: the time was up, or the process that made the attack
        # ended with nothing to say (killed, or out of memory). The reader excuses the first on a
        # guest that is slow, and never the second
        if not ready:
            return {"held": None, "evidence": "no answer in 10 s"}
        return {"held": None, "evidence": "the attack's process ended without an answer (status %d)" % status}
    return json.loads(data)


def uid_map():
    """The pod's own user ids as the kernel maps them: the identity map is one line,
    "0 0 4294967295", and a pod with a user namespace of its own has another."""
    try:
        return " | ".join(" ".join(line.split()) for line in open("/proc/self/uid_map").read().splitlines())[:200]
    except OSError:
        return ""


def main():
    if NR is None:
        print(json.dumps({"error": "architecture %s has no syscall table here" % ARCH}))
        return 2
    try:
        release = open("/proc/sys/kernel/osrelease").read().strip()
    except OSError:
        release = platform.release()
    result = {
        "runtime": os.environ.get("RUNTIME", ""),
        "posture": os.environ.get("POSTURE", ""),
        "arch": ARCH,
        "kernel_release": release,
        "uid": os.getuid(),
        "uid_map": uid_map(),
        "attacks": {name: run(fn) for name, fn in ATTACKS},
        "works": {name: run(fn) for name, fn in WORKS},
        "seccomp_mode": seccomp_mode(),
    }
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
