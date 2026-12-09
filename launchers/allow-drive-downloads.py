#!/usr/bin/python3
"""Runs a command with Google Drive downloads allowed.

Jobs started by launchd cannot open a Drive file that is stored online only:
the read fails with error -11 (EDEADLK), because macOS turns off downloading
dataless files for them. Switching it on for this process carries over to the
command it starts. Proven on 2026-11-03 under launchd: the same read failed
without this and worked with it.

Usage: allow-drive-downloads.py /full/path/to/program [arguments...]
"""
import ctypes
import os
import sys

if len(sys.argv) < 2:
    sys.exit(__doc__)

if sys.platform != "darwin":
    sys.exit("Drive download policy is available only on macOS.")

IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES = 3
IOPOL_SCOPE_PROCESS = 0
IOPOL_MATERIALIZE_DATALESS_FILES_ON = 2

libc = ctypes.CDLL(None, use_errno=True)
if libc.setiopolicy_np(
    IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES,
    IOPOL_SCOPE_PROCESS,
    IOPOL_MATERIALIZE_DATALESS_FILES_ON,
) != 0:
    print(f"could not allow Drive downloads (errno {ctypes.get_errno()})", file=sys.stderr, flush=True)
os.execv(sys.argv[1], sys.argv[1:])
