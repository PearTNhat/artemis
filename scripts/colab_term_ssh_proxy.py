#!/usr/bin/env python3
"""OpenSSH ProxyCommand bridge over Colab Jupyter Terminal WebSocket.

Used as a fallback when Google Colab's `/colab/ssh` endpoint returns HTTP 403
(e.g. Free-tier runtime-proxy tokens) while Jupyter `/api/terminals` remains
accessible. Bridges stdin/stdout to `127.0.0.1:2222` inside the Colab VM using
ASCII base64 framing over a raw PTY so OpenSSH binary traffic is never mangled.
"""

from __future__ import annotations

import base64
import json
import os
import select
import subprocess
import sys
import threading
from urllib.parse import urlparse

import requests
import websocket
from colab_cli.client import COLAB_CLIENT_AGENT_HEADER
from colab_cli.commands.ssh import _resolve_pubkey
from colab_cli.common import state

_REMOTE_BRIDGE_CODE = """
import base64, os, select, socket, termios, threading, tty

tty.setraw(0)
a = termios.tcgetattr(1)
a[1] &= ~termios.OPOST
termios.tcsetattr(1, termios.TCSANOW, a)

def write_all(fd, data):
    view = memoryview(data)
    while view:
        try:
            n = os.write(fd, view)
            view = view[n:]
        except BlockingIOError:
            select.select([], [fd], [], 1.0)

sock = socket.create_connection(("127.0.0.1", 2222), timeout=10)
sock.settimeout(None)
write_all(1, b"\\n@@BRIDGE_READY@@\\n")

def stdin_to_sock():
    buf = bytearray()
    try:
        while True:
            try:
                chunk = os.read(0, 65536)
            except BlockingIOError:
                select.select([0], [], [], 1.0)
                continue
            if not chunk:
                break
            buf.extend(chunk)
            while True:
                idx = buf.find(b"\\n")
                if idx < 0:
                    break
                line = bytes(buf[:idx]).strip(b"\\r")
                del buf[:idx + 1]
                if line == b"!":
                    return
                if line.startswith(b">"):
                    sock.sendall(base64.b64decode(line[1:]))
    except Exception:
        pass
    finally:
        try:
            sock.close()
        except Exception:
            pass
        os._exit(0)

threading.Thread(target=stdin_to_sock, daemon=True).start()

try:
    while True:
        data = sock.recv(16384)
        if not data:
            break
        write_all(1, b">" + base64.b64encode(data) + b"\\n")
except Exception:
    pass
finally:
    try:
        sock.close()
    except Exception:
        pass
    os._exit(0)
""".strip()

_READY_MARKER = "@@BRIDGE_READY@@\n"


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        try:
            n = os.write(fd, view)
            view = view[n:]
        except BlockingIOError:
            select.select([], [fd], [], 1.0)


def _read_some(fd: int, size: int) -> bytes:
    while True:
        try:
            return os.read(fd, size)
        except BlockingIOError:
            select.select([fd], [], [], 1.0)


def _delete_terminal(base_url: str, token: str, term_name: str, headers: dict[str, str]) -> None:
    try:
        requests.delete(
            f"{base_url}/api/terminals/{term_name}",
            params={"colab-runtime-proxy-token": token},
            headers=headers,
            timeout=3,
        )
    except Exception:
        pass


def _setup_remote_auth(session_name: str) -> int:
    """Ensure the local SSH public key is authorized for root inside the Colab VM."""
    pubkey = _resolve_pubkey(None)
    remote_script = (
        "import os, pathlib\n"
        "ssh_dir = pathlib.Path('/root/.ssh')\n"
        "ssh_dir.mkdir(mode=0o700, exist_ok=True)\n"
        "ak = ssh_dir / 'authorized_keys'\n"
        f"pub = {pubkey!r}\n"
        "existing = ak.read_text() if ak.exists() else ''\n"
        "if pub not in existing:\n"
        "    with open(ak, 'a') as f:\n"
        "        if existing and not existing.endswith('\\n'):\n"
        "            f.write('\\n')\n"
        "        f.write(pub + '\\n')\n"
        "os.chmod(ak, 0o600)\n"
    )
    res = subprocess.run(
        ["colab", "exec", "-s", session_name],
        input=remote_script,
        text=True,
        stdout=subprocess.DEVNULL,
    )
    return res.returncode


def _run_proxy(session_name: str) -> int:
    s = state.get_session(session_name)
    base_url = s.url.rstrip("/")
    headers = {COLAB_CLIENT_AGENT_HEADER["key"]: COLAB_CLIENT_AGENT_HEADER["value"]}

    resp = requests.post(
        f"{base_url}/api/terminals",
        params={"colab-runtime-proxy-token": s.token},
        headers=headers,
        timeout=15,
    )
    if not resp.ok:
        print(
            f"[colab-proxy] Failed to open Jupyter terminal ({resp.status_code}): {resp.text[:200]}",
            file=sys.stderr,
        )
        return 1

    term_name = resp.json()["name"]
    parsed = urlparse(base_url)
    ws_scheme = "wss" if parsed.scheme == "https" else "ws"
    ws_url = (
        f"{ws_scheme}://{parsed.netloc}/terminals/websocket/{term_name}"
        f"?colab-runtime-proxy-token={s.token}"
    )

    ws = websocket.WebSocket()
    try:
        ws.connect(
            ws_url,
            header=[f"{COLAB_CLIENT_AGENT_HEADER['key']}: {COLAB_CLIENT_AGENT_HEADER['value']}"],
        )

        encoded_code = base64.b64encode(_REMOTE_BRIDGE_CODE.encode("utf-8")).decode("ascii")
        launch_cmd = f"python3 -c \"import base64;exec(base64.b64decode('{encoded_code}'))\"; exit\r"
        ws.send(json.dumps(["stdin", launch_cmd]))

        buf = ""
        ready = False
        while not ready:
            raw_msg = ws.recv()
            if not raw_msg:
                return 1
            msg = json.loads(raw_msg)
            if not isinstance(msg, list) or len(msg) < 2 or msg[0] != "stdout":
                continue
            buf += msg[1].replace("\r\n", "\n")
            idx = buf.find(_READY_MARKER)
            if idx >= 0:
                buf = buf[idx + len(_READY_MARKER) :]
                ready = True

        def stdin_to_ws() -> None:
            try:
                while True:
                    data = _read_some(0, 4096)
                    if not data:
                        ws.send(json.dumps(["stdin", "!\n"]))
                        break
                    frame = ">" + base64.b64encode(data).decode("ascii") + "\n"
                    ws.send(json.dumps(["stdin", frame]))
            except Exception:
                pass
            finally:
                try:
                    ws.close()
                except Exception:
                    pass

        threading.Thread(target=stdin_to_ws, daemon=True).start()

        while True:
            while True:
                nl = buf.find("\n")
                if nl < 0:
                    break
                line = buf[:nl].strip("\r")
                buf = buf[nl + 1 :]
                if line.startswith(">"):
                    _write_all(1, base64.b64decode(line[1:]))

            raw_msg = ws.recv()
            if not raw_msg:
                break
            msg = json.loads(raw_msg)
            if not isinstance(msg, list) or len(msg) < 2:
                continue
            if msg[0] == "disconnect":
                break
            if msg[0] == "stdout":
                buf += msg[1]
    except (websocket.WebSocketException, OSError):
        pass
    finally:
        try:
            ws.close()
        except Exception:
            pass
        _delete_terminal(base_url, s.token, term_name, headers)
    return 0


def _cleanup_orphans() -> int:
    """Unassign server-side Colab assignments that have no matching local session."""
    local_sessions, assignments = state.sync_sessions()
    known_endpoints = {s.endpoint for s in local_sessions.values()}
    removed = 0
    for assignment in assignments:
        if assignment.endpoint not in known_endpoints:
            print(f"   🧹 Đang tắt VM mồ côi trên Colab: {assignment.endpoint}...")
            state.client.unassign(assignment.endpoint)
            removed += 1
    if removed == 0:
        print("   ℹ️  Không thấy VM mồ côi nào trong danh sách server.")
    return 0


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--setup-auth":
        return _setup_remote_auth(sys.argv[2])
    if len(sys.argv) == 2 and sys.argv[1] == "--cleanup-orphans":
        return _cleanup_orphans()
    if len(sys.argv) == 2 and not sys.argv[1].startswith("-"):
        return _run_proxy(sys.argv[1])
    print("Usage: colab_term_ssh_proxy.py [--setup-auth <session> | --cleanup-orphans | <session>]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
