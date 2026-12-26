# -*- coding: utf-8 -*-
import argparse
import ctypes
from ctypes import wintypes
import json
import os
import socket
import sys
import threading

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import wx

_HERE = os.path.dirname(os.path.abspath(__file__))          # ...\npp_edge_dock\sublime
_REPO_DIR = os.path.dirname(_HERE)                          # ...\npp_edge_dock
_CORE_DIR = os.path.join(_REPO_DIR, "core")                 # ...\npp_edge_dock\core
_SCRIPTS_DIR = os.path.dirname(_REPO_DIR)                   # ...\scripts

for _p in (_SCRIPTS_DIR, _REPO_DIR, _CORE_DIR):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

_ST_STATE = {
    "file_path": u"",
    "text": u"",
    "is_dirty": False,
}

import helpers
helpers.notepad.getCurrentFilename = lambda: _ST_STATE["file_path"]
helpers.notepad.getPluginConfigDir = lambda: os.path.dirname(_SCRIPTS_DIR)
helpers.notepad.messageBox = lambda msg, title="Info", flags=0: wx.MessageBox(
    str(msg), str(title), wx.OK | wx.ICON_INFORMATION
)
helpers.editor.getText = lambda: _ST_STATE["text"]
helpers.editor.getLength = lambda: len(_ST_STATE["text"])
helpers.editor.getModify = lambda: _ST_STATE["is_dirty"]

from unified_viewer import UnifiedEdgeDockPanel
from edge_browser import shutdown_all_browser_sessions
from win32_dock import _on_npp_shutdown


_user32 = ctypes.WinDLL("user32", use_last_error=True)
LONG_PTR = ctypes.c_ssize_t
GWLP_HWNDPARENT = -8

_user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, LONG_PTR]
_user32.SetWindowLongPtrW.restype = LONG_PTR
_user32.IsWindow.argtypes = [wintypes.HWND]
_user32.IsWindow.restype = wintypes.BOOL

def _cleanup_and_exit():
    try:
        shutdown_all_browser_sessions()
        _on_npp_shutdown()
    except Exception:
        pass
    os._exit(0)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hwnd", type=int, default=0)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    sock = socket.create_connection(("127.0.0.1", args.port), timeout=5.0)
    sock.settimeout(None)

    app = wx.App(False)
    app.SetExitOnFrameDelete(False)
    UnifiedEdgeDockPanel.show_or_focus()

    def _on_msg(inst, msg):
        cmd = msg.get("cmd")
        if cmd == "quit":
            _cleanup_and_exit()
            return
        if cmd == "raise":
            if inst.IsIconized():
                inst.Restore()
            inst.Raise()
            return
        if cmd == "update_view":
            _ST_STATE["file_path"] = msg.get("file_path", u"")
            _ST_STATE["text"] = msg.get("text", u"")
            _ST_STATE["is_dirty"] = bool(msg.get("is_dirty", False))

            ev = msg.get("event", "sync")
            if ev == "init":
                inst.set_mode(u"Live Preview")
            elif ev == "modified":
                if getattr(inst, "chkLive", None) and inst.chkLive.GetValue():
                    inst._schedule_live_refresh()
            elif ev == "saved":
                inst.run_active_mode()
            elif ev == "activated":
                if getattr(inst, "chkLive", None) and inst.chkLive.GetValue():
                    inst.run_active_mode()

    def _wire():
        inst = UnifiedEdgeDockPanel.get_instance()
        if not inst:
            wx.CallLater(25, _wire)
            return

        # Clean resizable tool window owned by Sublime (minimizes with Sublime, stays above it, never covers other apps)
        if args.hwnd and _user32.IsWindow(args.hwnd):
            _user32.SetWindowLongPtrW(inst.GetHandle(), GWLP_HWNDPARENT, args.hwnd)
        inst.SetSize((860, 680))
        inst.Centre()
        inst.Show()

        def _on_close(event):
            try:
                sock.sendall(b'{"event":"closed"}\n')
                sock.close()
            except Exception:
                pass
            _cleanup_and_exit()

        inst.Bind(wx.EVT_CLOSE, _on_close)

        def _reader():
            buf = b""
            while True:
                try:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        msg = json.loads(line.decode("utf-8", "replace"))
                        wx.CallAfter(_on_msg, inst, msg)
                except Exception:
                    break
            wx.CallAfter(_cleanup_and_exit)

        threading.Thread(target=_reader, daemon=True).start()

    wx.CallLater(25, _wire)
    app.MainLoop()

if __name__ == "__main__":
    main()
