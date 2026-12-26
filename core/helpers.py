# -*- coding: utf-8 -*-
import os
import re
import sys

try:
    from Npp import notepad, editor, NOTIFICATION, SCINTILLANOTIFICATION
    HAS_NPP = True
except ImportError:
    HAS_NPP = False

    class _DummyNotifier(object):
        def __getattr__(self, name):
            return 0

    class _DummyNotepad(object):
        def getCurrentFilename(self): return u""
        def getPluginConfigDir(self): return os.path.expanduser("~")
        def callback(self, *a, **kw): pass
        def clearCallbacks(self, *a, **kw): pass
        def messageBox(self, msg, title="Info", flags=0): pass
        def open(self, path): os.startfile(path)

    class _DummyEditor(object):
        def getText(self): return u""
        def getLength(self): return 0
        def getModify(self): return False
        def getSelectionStart(self): return 0
        def replaceSel(self, s): pass
        def setSel(self, s, e): pass
        def grabFocus(self): pass
        def callback(self, *a, **kw): pass
        def clearCallbacks(self, *a, **kw): pass

    notepad = _DummyNotepad()
    editor = _DummyEditor()
    NOTIFICATION = _DummyNotifier()
    SCINTILLANOTIFICATION = _DummyNotifier()


PY3 = sys.version_info[0] >= 3
text_type = str if PY3 else unicode


def to_str(val):
    if val is None:
        return ""
    if not PY3 and isinstance(val, unicode):
        return val.encode("utf-8", "replace")
    if isinstance(val, str):
        return val
    return str(val)


def to_unicode(val):
    if val is None:
        return u""
    if isinstance(val, text_type):
        return val
    if isinstance(val, bytes):
        return val.decode("utf-8", "replace")
    return text_type(val)

def _has_doc_entries(path):
    if not path or not os.path.isdir(path):
        return False
    try:
        return len(os.listdir(path)) > 0
    except Exception:
        return False

def resolve_docs_dir(local_fallback=None):
    """Resolve offline docs directory across Notepad++, Sublime Text, and Standalone modes."""
    candidates = []

    env_dir = os.environ.get("EDGE_DOCK_DOCS", "").strip()
    if env_dir:
        candidates.append(os.path.expandvars(os.path.expanduser(env_dir)))

    if local_fallback:
        candidates.append(local_fallback)

    # Repo-relative / sibling PythonScript\docs (covers Sublime & Standalone launched from repo)
    here = os.path.dirname(os.path.abspath(__file__))          # ...\npp_edge_dock\core
    repo_dir = os.path.dirname(here)                          # ...\npp_edge_dock
    scripts_dir = os.path.dirname(repo_dir)                   # ...\PythonScript\scripts
    candidates.append(os.path.join(os.path.dirname(scripts_dir), "docs"))

    # Global user docs & standard/portable Notepad++ docs locations
    candidates.extend([
        os.path.join(os.path.expanduser("~"), "docs"),
        os.path.expandvars(r"%APPDATA%\Notepad++\plugins\Config\PythonScript\docs"),
        os.path.expandvars(r"%USERPROFILE%\apps\Notepad++\plugins\Config\PythonScript\docs"),
        r"C:\Program Files\Notepad++\plugins\Config\PythonScript\docs",
        r"C:\Program Files (x86)\Notepad++\plugins\Config\PythonScript\docs",
    ])

    for path in candidates:
        if _has_doc_entries(path):
            return path

    for path in candidates:
        if path and os.path.isdir(path):
            return path

    return local_fallback or os.path.join(os.path.expanduser("~"), "docs")
