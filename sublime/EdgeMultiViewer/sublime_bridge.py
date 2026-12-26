# -*- coding: utf-8 -*-
import ctypes
import json
import os
import socket
import subprocess
import threading
import sublime
import sublime_plugin
import shutil

def _find_pythonw():
    env_py = os.environ.get("EDGE_DOCK_PYTHONW", "").strip()
    if env_py and os.path.isfile(os.path.expandvars(env_py)):
        return os.path.expandvars(env_py)

    # Check common Windows Python 3.x install paths (newest first)
    for ver in ("314", "313", "312", "311", "310"):
        for base in (
            os.path.expandvars(r"%LOCALAPPDATA%\Python\pythoncore-{}-64".format(ver)),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python{}".format(ver)),
            r"C:\Python{}".format(ver),
        ):
            cand = os.path.join(base, "pythonw.exe")
            if os.path.isfile(cand):
                return cand

    # Fallback to pythonw on PATH
    found = shutil.which("pythonw")
    if found:
        return found
    py = shutil.which("python")
    if py:
        cand = os.path.join(os.path.dirname(py), "pythonw.exe")
        return cand if os.path.isfile(cand) else py
    return "pythonw.exe"

def _find_host_script():
    # 1. Explicit env var override
    env_root = os.environ.get("NPP_EDGE_DOCK_ROOT", "").strip()
    if env_root:
        cand = os.path.join(os.path.expandvars(env_root), "sublime", "sublime_host_314.py")
        if os.path.isfile(cand):
            return cand

    # 2. Bundled next to EdgeMultiViewer if user copied the full sublime/ folder
    here = os.path.dirname(os.path.abspath(__file__))
    sibling = os.path.join(os.path.dirname(here), "sublime_host_314.py")
    if os.path.isfile(sibling):
        return sibling

    # 3. Standard & portable Notepad++ PythonScript locations
    for base in (
        os.path.expandvars(r"%APPDATA%\Notepad++\plugins\Config\PythonScript\scripts\npp_edge_dock"),
        os.path.expandvars(r"%USERPROFILE%\apps\Notepad++\plugins\Config\PythonScript\scripts\npp_edge_dock"),
        r"C:\Program Files\Notepad++\plugins\Config\PythonScript\scripts\npp_edge_dock",
        r"C:\Program Files (x86)\Notepad++\plugins\Config\PythonScript\scripts\npp_edge_dock",
    ):
        cand = os.path.join(base, "sublime", "sublime_host_314.py")
        if os.path.isfile(cand):
            return cand

    return r"C:\Users\KAZAN\apps\Notepad++\plugins\Config\PythonScript\scripts\npp_edge_dock\sublime\sublime_host_314.py"

PYTHON314_EXE = _find_pythonw()
HOST_SCRIPT = _find_host_script()

_sessions = {}       # win_id -> {"proc": Popen, "sock": socket, "job": handle}
_last_sent_sig = {}  # win_id -> (file_path, is_dirty, len(text), hash(text))
_debounce_seq = {}   # win_id -> int

def _bind_to_kill_job(proc):
    if os.name != "nt" or not proc:
        return None
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k32.CreateJobObjectW.restype = ctypes.c_void_p
        k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.SetInformationJobObject.restype = ctypes.c_int
        k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k32.AssignProcessToJobObject.restype = ctypes.c_int

        buf = ctypes.create_string_buffer(144)
        ctypes.c_uint32.from_buffer(buf, 16).value = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        job = k32.CreateJobObjectW(None, None)
        if job:
            k32.SetInformationJobObject(job, 9, buf, 144)
            k32.AssignProcessToJobObject(job, int(proc._handle))
        return job
    except Exception:
        return None

def _close_job(job):
    if job:
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle(job)
        except Exception:
            pass

def _send_msg(win_id, payload):
    sess = _sessions.get(win_id)
    if not sess or not sess.get("sock"):
        return
    try:
        sess["sock"].sendall((json.dumps(payload) + "\n").encode("utf-8"))
    except Exception:
        _close_session(win_id)

def _close_session(win_id):
    _last_sent_sig.pop(win_id, None)
    sess = _sessions.pop(win_id, None)
    if not sess:
        return
    try:
        if sess.get("sock"):
            sess["sock"].sendall(b'{"cmd":"quit"}\n')
            sess["sock"].close()
    except Exception:
        pass
    _close_job(sess.get("job"))
    try:
        if sess.get("proc") and sess["proc"].poll() is None:
            sess["proc"].terminate()
    except Exception:
        pass

def _push_view_state(window, event_type="sync"):
    win_id = window.id() if window else None
    if not win_id or win_id not in _sessions:
        return
    view = window.active_view()
    file_path = (view.file_name() if view else None) or ""
    is_dirty = bool(view.is_dirty()) if view else False
    text = view.substr(sublime.Region(0, view.size())) if view else ""

    sig = (file_path, is_dirty, len(text), hash(text))
    if event_type in ("modified", "activated") and _last_sent_sig.get(win_id) == sig:
        return
    _last_sent_sig[win_id] = sig

    _send_msg(win_id, {
        "cmd": "update_view",
        "event": event_type,
        "file_path": file_path,
        "is_dirty": is_dirty,
        "text": text,
    })

def _debounced_push(window, event_type="modified", delay_ms=180):
    if not window:
        return
    win_id = window.id()
    seq = _debounce_seq.get(win_id, 0) + 1
    _debounce_seq[win_id] = seq

    def _fire():
        if _debounce_seq.get(win_id) == seq and win_id in _sessions:
            _push_view_state(window, event_type)

    sublime.set_timeout(_fire, delay_ms)

class ToggleEdgeMultiViewerCommand(sublime_plugin.WindowCommand):
    def run(self):
        win_id = self.window.id()
        if win_id in _sessions:
            _close_session(win_id)
            return

        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        srv.settimeout(10.0)
        port = srv.getsockname()[1]

        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
            [
                PYTHON314_EXE,
                HOST_SCRIPT,
                "--hwnd", str(self.window.hwnd()),
                "--port", str(port),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        job = _bind_to_kill_job(proc)

        def _accept_worker():
            try:
                conn, _ = srv.accept()
                srv.close()
            except Exception:
                srv.close()
                _close_job(job)
                return

            _sessions[win_id] = {
                "proc": proc,
                "sock": conn,
                "job": job,
            }
            sublime.set_timeout(lambda: _push_view_state(self.window, "init"), 60)

            buf = b""
            while win_id in _sessions:
                try:
                    chunk = conn.recv(1024)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        msg = json.loads(line.decode("utf-8", "replace"))
                        if msg.get("event") == "closed":
                            sublime.set_timeout(lambda: _close_session(win_id), 0)
                            return
                except Exception:
                    break
            sublime.set_timeout(lambda: _close_session(win_id), 0)

        threading.Thread(target=_accept_worker, daemon=True).start()

class EdgeMultiViewerListener(sublime_plugin.EventListener):
    def on_modified_async(self, view):
        w = view.window()
        if w and w.id() in _sessions:
            _debounced_push(w, "modified", delay_ms=180)

    def on_post_save_async(self, view):
        w = view.window()
        if w and w.id() in _sessions:
            _last_sent_sig.pop(w.id(), None)
            sublime.set_timeout(lambda: _push_view_state(w, "saved"), 0)

    def on_activated_async(self, view):
        w = view.window()
        if w and w.id() in _sessions:
            _debounced_push(w, "activated", delay_ms=80)

    def on_pre_close_window(self, window):
        _close_session(window.id())

    def on_exit(self):
        for win_id in list(_sessions.keys()):
            _close_session(win_id)

def plugin_unloaded():
    for win_id in list(_sessions.keys()):
        _close_session(win_id)
