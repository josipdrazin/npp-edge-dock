# -*- coding: utf-8 -*-
import os
import sys
import wx

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_DIR = os.path.dirname(_HERE)
_CORE_DIR = os.path.join(_REPO_DIR, "core")
for _p in (_REPO_DIR, _CORE_DIR):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

import helpers
from unified_viewer import UnifiedEdgeDockPanel, discover_doc_sources

# Wire standalone file state onto helpers.notepad / helpers.editor
helpers.notepad._active_file = u""
helpers.notepad.getCurrentFilename = lambda: helpers.notepad._active_file
helpers.notepad.getPluginConfigDir = lambda: os.path.dirname(_REPO_DIR)
helpers.notepad.messageBox = lambda msg, title="Info", flags=0: wx.MessageBox(
    str(msg), str(title), wx.OK | wx.ICON_INFORMATION
)

def _standalone_get_text():
    path = getattr(helpers.notepad, "_active_file", u"")
    if path and os.path.isfile(path):
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace")
    return u""

helpers.editor.getText = _standalone_get_text
helpers.editor.getLength = lambda: len(_standalone_get_text())

def _select_docs_folder(inst, folder_path):
    """Populates inst.doc_sources and the source Choice widget from folder_path, then loads it."""
    if not folder_path or not os.path.isdir(folder_path):
        return
    full_dir = os.path.abspath(folder_path)
    folder_name = os.path.basename(full_dir.rstrip("\\/")) or full_dir

    # Switch to Offline Docs mode
    if hasattr(inst, "set_mode"):
        inst.set_mode(u"Offline Docs")
    elif hasattr(inst, "cmbMode"):
        idx = inst.cmbMode.FindString(u"Offline Docs")
        if idx != wx.NOT_FOUND:
            inst.cmbMode.SetSelection(idx)
            inst.run_active_mode()

    # Discover all doc sets inside full_dir (handles both parent 'docs' folder and single doc folder)
    sources = discover_doc_sources(full_dir)
    if not sources:
        sources = {folder_name: full_dir}

    inst.base_docs_dir = full_dir
    inst.doc_sources = sources

    # Find whichever wx.Choice widget holds the doc sources (excluding cmbMode)
    mode_ctrl = getattr(inst, "cmbMode", None)
    src_ctrl = None
    for attr in ("cmbDocSource", "cmbSource", "source_choice", "doc_source_choice"):
        if hasattr(inst, attr):
            src_ctrl = getattr(inst, attr)
            break
    if src_ctrl is None:
        for child in inst.GetChildren():
            if isinstance(child, wx.Choice) and child is not mode_ctrl:
                src_ctrl = child
                break

    if src_ctrl is not None:
        src_ctrl.Clear()
        for name in sources:
            src_ctrl.Append(name)
        if src_ctrl.GetCount() > 0:
            src_ctrl.SetSelection(0)

    if hasattr(inst, "_load_selected_source"):
        inst._load_selected_source()

    inst.SetTitle(u"Offline Docs Viewer — " + folder_name)

class _StandaloneDropTarget(wx.FileDropTarget):
    def __init__(self, on_file_dropped):
        super(_StandaloneDropTarget, self).__init__()
        self._on_file_dropped = on_file_dropped

    def OnDropFiles(self, x, y, filenames):
        if filenames:
            self._on_file_dropped(filenames[0])
            return True
        return False


def _attach_standalone_features(inst, initial_file=u""):
    state = {"path": u"", "mtime": None}

    def load_file(path):
        if not path or not os.path.isfile(path):
            return
        full_path = os.path.abspath(path)
        helpers.notepad._active_file = full_path
        state["path"] = full_path
        try:
            state["mtime"] = os.path.getmtime(full_path)
        except Exception:
            state["mtime"] = None

        inst.SetTitle(u"Edge Multi-Viewer — " + os.path.basename(full_path))
        inst.run_active_mode()

    def open_file_dialog():
        wildcard = (
            "Supported Files (*.html;*.htm;*.svg;*.md;*.pdf;*.png;*.jpg;*.webp;*.json)|"
            "*.html;*.htm;*.svg;*.md;*.pdf;*.png;*.jpg;*.webp;*.json|All Files (*.*)|*.*"
        )
        dlg = wx.FileDialog(
            inst,
            message="Open file for live preview (Ctrl+O)",
            wildcard=wildcard,
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        if dlg.ShowModal() == wx.ID_OK:
            load_file(dlg.GetPath())
        dlg.Destroy()

    # 1. Drag-and-drop onto the standalone frame (and its child panels)
    inst.SetDropTarget(_StandaloneDropTarget(load_file))
    for child in inst.GetChildren():
        try:
            child.SetDropTarget(_StandaloneDropTarget(load_file))
        except Exception:
            pass

    # 2. Ctrl+O shortcut to pick a file anytime
    def _on_key_down(event):
        if event.ControlDown() and event.GetKeyCode() == ord("O"):
            open_file_dialog()
            return
        event.Skip()

    inst.Bind(wx.EVT_CHAR_HOOK, _on_key_down)

    # 3. Poll active file every 300ms for saves from external editors (WordPad, Notepad, etc.)
    poll_timer = wx.Timer(inst)
    def _on_poll(event):
        p = state["path"]
        if not p:
            return
        try:
            m = os.path.getmtime(p)
            if m != state["mtime"]:
                state["mtime"] = m
                inst.run_active_mode()
        except Exception:
            pass

    inst.Bind(wx.EVT_TIMER, _on_poll, poll_timer)
    poll_timer.Start(300)

    # Load initial CLI file if passed, otherwise update title with shortcut hint
    if initial_file and os.path.isfile(initial_file):
        load_file(initial_file)
    else:
        inst.SetTitle(u"Edge Multi-Viewer (Drop a file here or press Ctrl+O)")


def main():
    app = wx.App(False)
    target_arg = sys.argv[1] if len(sys.argv) > 1 else u""

    UnifiedEdgeDockPanel.show_or_focus()

    def _wire():
        inst = UnifiedEdgeDockPanel.get_instance()
        if not inst:
            wx.CallLater(30, _wire)
            return

        if target_arg and os.path.isdir(target_arg):
            _select_docs_folder(inst, target_arg)
        else:
            # Default to Offline Docs mode when launched with no arguments
            if hasattr(inst, "set_mode"):
                inst.set_mode(u"Offline Docs")
            elif hasattr(inst, "cmbMode"):
                idx = inst.cmbMode.FindString(u"Offline Docs")
                if idx != wx.NOT_FOUND:
                    inst.cmbMode.SetSelection(idx)
                    inst.run_active_mode()
            inst.SetTitle(u"Offline Docs Viewer (Drop a docs folder or press Ctrl+O)")
            _attach_standalone_features(inst, target_arg)

    wx.CallLater(30, _wire)
    app.MainLoop()



if __name__ == "__main__":
    main()
