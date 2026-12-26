# -*- coding: utf-8 -*-
import os
import sys

_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.join(_PKG_DIR, "core")
for _p in (_PKG_DIR, _CORE_DIR):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from .core.win32_dock import debounce_on_main_thread
from .core.unified_viewer import UnifiedEdgeDockPanel, spawn_new_viewer_session


def _open_in_mode(mode_name, delay_sec=0.0):
    UnifiedEdgeDockPanel.show_or_focus(delay_sec=delay_sec)

    def _apply():
        inst = UnifiedEdgeDockPanel.get_instance()
        if inst:
            inst.set_mode(mode_name)

    debounce_on_main_thread("npp_edge_dock_mode", _apply, delay_ms=100)

def show_live_preview(delay_sec=0.0):
    _open_in_mode(u"Live Preview", delay_sec=delay_sec)

def show_slide_preview(delay_sec=0.0):
    _open_in_mode(u"Slideshow Deck", delay_sec=delay_sec)

def show_docs_viewer(delay_sec=0.0):
    _open_in_mode(u"Offline Docs", delay_sec=delay_sec)

def new_session(mode_name=u"Live Preview", delay_sec=0.0):
    spawn_new_viewer_session(mode=mode_name, delay_sec=delay_sec)
