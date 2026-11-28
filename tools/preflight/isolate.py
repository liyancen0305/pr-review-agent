"""Linux-only development launcher: Landlock filesystem + seccomp network denial.

This is a P01 local fixture runner, NOT the protected container runner required by P04.
Fails closed if either kernel mechanism is unavailable. No credentials are inherited.
"""

import ctypes
import errno
import os
import resource
import runpy
import sys
from pathlib import Path


def restrict(work, python_prefix, snapshot=None):
    libc = ctypes.CDLL(None, use_errno=True)
    # Landlock syscall numbers on supported Linux x86_64/aarch64 platforms.
    if os.uname().machine not in {"x86_64", "aarch64"}:
        raise RuntimeError("unsupported isolation platform")
    abi = libc.syscall(444, 0, 0, 1)
    if abi < 3:
        raise RuntimeError("Landlock ABI >= 3 required")
    access = (1 << 15) - 1
    attr = ctypes.c_uint64(access)
    fd = libc.syscall(444, ctypes.byref(attr), ctypes.sizeof(attr), 0)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "create Landlock ruleset")

    class Beneath(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]

    readonly = (1 << 0) | (1 << 2) | (1 << 3)
    paths = [
        ("/usr", readonly),
        ("/lib", readonly),
        ("/lib64", readonly),
        (python_prefix, readonly),
        (work, access),
        ("/dev/null", (1 << 1) | (1 << 2)),
        ("/dev/urandom", 1 << 2),
        ("/etc/ld.so.cache", 1 << 2),
    ]
    if snapshot is not None:
        paths.append((snapshot, readonly))
    for path, rights in paths:
        if not Path(path).exists():
            continue
        pfd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        rule = Beneath(rights, pfd)
        try:
            if libc.syscall(445, fd, 1, ctypes.byref(rule), 0) != 0:
                raise OSError(ctypes.get_errno(), "add Landlock rule")
        finally:
            os.close(pfd)
    if libc.prctl(38, 1, 0, 0, 0) != 0 or libc.syscall(446, fd, 0) != 0:
        raise OSError(ctypes.get_errno(), "enforce Landlock")
    os.close(fd)
    sec = ctypes.CDLL("libseccomp.so.2")
    sec.seccomp_init.argtypes = [ctypes.c_uint32]
    sec.seccomp_init.restype = ctypes.c_void_p
    sec.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    sec.seccomp_load.argtypes = [ctypes.c_void_p]
    sec.seccomp_release.argtypes = [ctypes.c_void_p]
    sec.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    ctx = sec.seccomp_init(0x7FFF0000)
    if not ctx:
        raise RuntimeError("seccomp initialization failed")
    try:
        for name in (
            "socket",
            "socketpair",
            "connect",
            "ptrace",
            "process_vm_readv",
            "process_vm_writev",
            "mount",
            "unshare",
            "setns",
            "bpf",
            "keyctl",
            "io_uring_setup",
            "open_by_handle_at",
        ):
            number = sec.seccomp_syscall_resolve_name(name.encode())
            if number >= 0 and sec.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, number, 0):
                raise RuntimeError("seccomp rule failed")
        if sec.seccomp_load(ctx):
            raise RuntimeError("seccomp load failed")
    finally:
        sec.seccomp_release(ctx)
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    resource.setrlimit(resource.RLIMIT_FSIZE, (2 * 1024**2, 2 * 1024**2))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    resource.setrlimit(resource.RLIMIT_NPROC, (32, 32))


if __name__ == "__main__":
    work = str(Path(sys.argv[1]).resolve())
    target = sys.argv[2:]
    os.chdir(work)
    os.environ.clear()
    os.environ.update(
        PATH="/usr/bin:/bin",
        HOME=work,
        TMPDIR=work,
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    snapshot = None
    if target[0] == "--readonly":
        snapshot = str(Path(sys.argv[3]).resolve())
        target = sys.argv[4:]
    restrict(work, sys.prefix, snapshot)
    sys.dont_write_bytecode = True
    if snapshot is not None:
        sys.path.insert(0, snapshot)
    sys.path.insert(0, work)
    if target[0] == "--probe":
        import socket

        for label, operation in [
            ("network", lambda: socket.socket()),
            ("host_file", lambda: open(target[1]).read()),
        ]:
            try:
                operation()
            except PermissionError:
                print(label + ":denied")
            else:
                raise RuntimeError(label + " isolation failed")
        print("credentials:empty")
    else:
        sys.argv = ["pytest", "-p", "no:cacheprovider", "-q", *target]
        runpy.run_module("pytest", run_name="__main__")
