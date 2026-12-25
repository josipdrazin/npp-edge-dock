# -*- coding: utf-8 -*-

'''
/*  Visit my other projects on github  */
/* https://github.com/josipdrazin/html-slideshow-builder */
/* https://github.com/josipdrazin/npp-edge-dock */
/* https://github.com/josipdrazin/jn-npp-ui */
/* https://github.com/josipdrazin/npui-json-inspector */
/* https://github.com/josipdrazin/npui-outliner-ext */
'''

import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

try:
    from urllib.request import urlopen
except ImportError:
    from urllib2 import urlopen

PY3 = sys.version_info[0] >= 3


try:
    import winreg
except ImportError:
    import _winreg as winreg

def _get_windows_default_browser():
    if os.name != "nt":
        return None
    try:
        key_path = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
            prog_id, _ = winreg.QueryValueEx(k, "ProgId")
        prog_id = (prog_id or "").lower()
        if "opera" in prog_id:
            return "opera"
        if "chrome" in prog_id:
            return "chrome"
        if "edge" in prog_id:
            return "edge"
        if "brave" in prog_id:
            return "brave"
    except Exception:
        pass
    return None


def _normalize_browser_key(name):
    n = (name or "").lower()
    if "opera" in n:
        return "opera"
    if "edge" in n or "msedge" in n:
        return "edge"
    if "chrome" in n:
        return "chrome"
    if "brave" in n:
        return "brave"
    return None


BROWSER_EXTRA_ARGS = {
    "edge": [
        "--remote-allow-origins=*",
        "--disable-features=msEdgeSidebarV2,msHubApps,msEdgeStartupBoost",
    ],
    "chrome": [
        "--remote-allow-origins=*",
    ],
    "opera": [
        "--remote-allow-origins=*",
    ],
    "brave": [
        "--remote-allow-origins=*",
    ],
}

def _find_browser_exe(preferred_b="msedge.exe"):
    default_browser = _get_windows_default_browser()
    pref_key = _normalize_browser_key(preferred_b)

    browser_map = {
        "opera": [
            r"Programs\Opera\opera.exe",
            r"Programs\Opera GX\opera.exe",
            r"Opera\opera.exe",
            r"Opera GX\opera.exe",
        ],
        "edge": [
            r"Microsoft\Edge\Application\msedge.exe",
        ],
        "chrome": [
            r"Google\Chrome\Application\chrome.exe",
        ],
        "brave": [
            r"BraveSoftware\Brave-Browser\Application\brave.exe",
        ],
    }

    # Priority: 1) preferred_b (if explicitly passed), 2) OS default browser, 3) remaining browsers
    order = ["edge", "chrome", "opera", "brave"]
    if default_browser in order:
        order.remove(default_browser)
        order.insert(0, default_browser)
    if pref_key in order:
        order.remove(pref_key)
        order.insert(0, pref_key)

    candidates = []
    if os.name == "nt":
        prog_files = [
            os.environ.get("LOCALAPPDATA", ""),
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
        ]
        for key in order:
            for rel in browser_map[key]:
                for base in prog_files:
                    if base:
                        candidates.append((key, os.path.join(base, rel)))

    for name in ("msedge", "microsoft-edge", "google-chrome", "chrome", "opera", "chromium"):
        found = shutil.which(name) if hasattr(shutil, "which") else None
        if found:
            candidates.append((_normalize_browser_key(name), found))

    for key, path in candidates:
        if path and os.path.isfile(path):
            return path, list(BROWSER_EXTRA_ARGS.get(key, ["--remote-allow-origins=*"]))
    return None, []

def _pick_free_port(preferred_port=9222):
    if preferred_port:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", int(preferred_port)))
            s.close()
            return int(preferred_port)
        except Exception:
            try:
                s.close()
            except Exception:
                pass

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _SimpleWebSocket(object):
    """Minimal RFC 6455 WebSocket client supporting Python 2.7 and Python 3.x."""

    def __init__(self, ws_url, timeout=10.0):
        without_scheme = ws_url.split("://", 1)[1]
        host_port, path = without_scheme.split("/", 1)
        path = "/" + path
        host, port_str = host_port.split(":", 1)
        port = int(port_str)

        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(None)
        self._send_lock = threading.Lock()
        self._closed = False

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            "GET {path} HTTP/1.1\r\n"
            "Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).format(path=path, host=host, port=port, key=key)
        self._sock.sendall(req.encode("ascii"))

        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self._sock.recv(1024)
            if not chunk:
                raise RuntimeError("WebSocket handshake closed prematurely")
            buf += chunk

        header_block = buf.split(b"\r\n\r\n", 1)[0].decode("latin-1")
        if "101" not in header_block.splitlines()[0]:
            raise RuntimeError("WebSocket upgrade failed: " + header_block.splitlines()[0])

        magic = (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")
        expected_accept = base64.b64encode(hashlib.sha1(magic).digest()).decode("ascii")
        if expected_accept not in header_block:
            raise RuntimeError("Invalid Sec-WebSocket-Accept header")

    def send_text(self, text):
        if self._closed:
            return
        payload = text.encode("utf-8") if not isinstance(text, bytes) else text
        length = len(payload)
        mask_key = os.urandom(4)

        header = bytearray([0x81])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack(">H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack(">Q", length))
        header.extend(mask_key)

        if PY3:
            masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        else:
            mk = [ord(c) for c in mask_key]
            masked = "".join(chr(ord(b) ^ mk[i & 3]) for i, b in enumerate(payload))

        with self._send_lock:
            if not self._closed:
                self._sock.sendall(bytes(header) + masked)

    def _recv_exact(self, n):
        chunks = []
        remaining = n
        while remaining > 0:
            data = self._sock.recv(remaining)
            if not data:
                return None
            chunks.append(data)
            remaining -= len(data)
        return b"".join(chunks)

    def recv_text(self):
        while not self._closed:
            hdr = self._recv_exact(2)
            if not hdr:
                return None
            b0 = hdr[0] if PY3 else ord(hdr[0])
            b1 = hdr[1] if PY3 else ord(hdr[1])
            opcode = b0 & 0x0F
            masked = (b1 & 0x80) != 0
            length = b1 & 0x7F

            if length == 126:
                ext = self._recv_exact(2)
                if not ext:
                    return None
                length = struct.unpack(">H", ext)[0]
            elif length == 127:
                ext = self._recv_exact(8)
                if not ext:
                    return None
                length = struct.unpack(">Q", ext)[0]

            mask_key = self._recv_exact(4) if masked else None
            payload = self._recv_exact(length) if length > 0 else b""
            if payload is None:
                return None

            if masked and mask_key:
                if PY3:
                    payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
                else:
                    mk = [ord(c) for c in mask_key]
                    payload = "".join(chr(ord(b) ^ mk[i & 3]) for i, b in enumerate(payload))

            if opcode == 0x8:
                self.close()
                return None
            if opcode == 0x9:
                with self._send_lock:
                    if not self._closed:
                        self._sock.sendall(b"\x8A\x80" + os.urandom(4))
                continue
            if opcode == 0x1:
                return payload.decode("utf-8", "replace")
        return None

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            self._sock.close()
        except Exception:
            pass


class HeadlessBrowserSession(object):
    """Launches headless Edge/Chrome/Opera and manages a thread-safe CDP WebSocket session."""

    def __init__(self, width=800, height=600, exe_path=None, preferred_b="msedge.exe"):
        if exe_path:
            self.exe_path = exe_path
            key = _normalize_browser_key(os.path.basename(exe_path))
            extra_args = list(BROWSER_EXTRA_ARGS.get(key, ["--remote-allow-origins=*"]))
        else:
            self.exe_path, extra_args = _find_browser_exe(preferred_b=preferred_b)

        if not self.exe_path:
            raise RuntimeError("No supported Chromium browser (Edge, Chrome, Opera, Brave) was found.")

        self.port = _pick_free_port()
        self.user_data_dir = tempfile.mkdtemp(prefix="npp_edge_cdp_")
        self._proc = None
        self._ws = None
        self._msg_id = 0
        self._id_lock = threading.Lock()
        self._pending = {}
        self._handlers = {}
        self._closed = False

        args = [
            self.exe_path,
            "--headless=new",
            "--allow-file-access-from-files",
            "--autoplay-policy=no-user-gesture-required",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-extensions",
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port={0}".format(self.port),
            "--user-data-dir={0}".format(self.user_data_dir),
            "--window-size={0},{1}".format(int(width), int(height)),
        ] + extra_args + ["about:blank"]

        creationflags = 0x08000000 if os.name == "nt" else 0
        self._proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )

        ws_url = self._wait_for_target_ws()
        self._ws = _SimpleWebSocket(ws_url)

        self._reader_thread = threading.Thread(target=self._read_loop)
        self._reader_thread.daemon = True
        self._reader_thread.start()

    def _wait_for_target_ws(self, timeout=10.0):
        deadline = time.time() + timeout
        url = "http://127.0.0.1:{0}/json/list".format(self.port)
        while time.time() < deadline:
            if self._proc and self._proc.poll() is not None:
                raise RuntimeError("Headless browser exited unexpectedly.")
            try:
                resp = urlopen(url, timeout=1.0)
                raw = resp.read().decode("utf-8", "replace")
                targets = json.loads(raw)
                for t in targets:
                    if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                        return t["webSocketDebuggerUrl"]
            except Exception:
                time.sleep(0.08)
        raise RuntimeError("Timed out waiting for CDP WebSocket target on port {0}".format(self.port))

    def on(self, event_name, callback):
        self._handlers.setdefault(event_name, []).append(callback)

    def send(self, method, params=None, wait=True, timeout=5.0):
        if self._closed or not self._ws:
            return None

        with self._id_lock:
            self._msg_id += 1
            cid = self._msg_id

        payload = {"id": cid, "method": method}
        if params is not None:
            payload["params"] = params

        if not wait:
            try:
                self._ws.send_text(json.dumps(payload))
            except Exception:
                pass
            return None

        ev = threading.Event()
        slot = {"event": ev, "response": None}
        self._pending[cid] = slot

        try:
            self._ws.send_text(json.dumps(payload))
            ev.wait(timeout)
        except Exception:
            pass
        finally:
            self._pending.pop(cid, None)

        return slot["response"]

    def _read_loop(self):
        while not self._closed and self._ws:
            try:
                raw = self._ws.recv_text()
            except Exception:
                break
            if raw is None:
                break
            try:
                msg = json.loads(raw)
            except Exception:
                continue

            if "id" in msg:
                slot = self._pending.get(msg["id"])
                if slot:
                    slot["response"] = msg
                    slot["event"].set()
            elif "method" in msg:
                method = msg["method"]
                params = msg.get("params", {})
                for cb in list(self._handlers.get(method, [])):
                    try:
                        cb(params)
                    except Exception:
                        pass

    def close(self):
        if self._closed:
            return
        self._closed = True

        for slot in list(self._pending.values()):
            slot["event"].set()
        self._pending.clear()

        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None

        if self._proc:
            try:
                self._proc.terminate()
                self._proc.wait()
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

        if self.user_data_dir and os.path.isdir(self.user_data_dir):
            shutil.rmtree(self.user_data_dir, ignore_errors=True)
