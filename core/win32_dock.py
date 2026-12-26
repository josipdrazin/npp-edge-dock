# -*- coding: utf-8 -*-
import ctypes
from ctypes import wintypes
import os
import sys
import wx

_CORE_DIR = os.path.dirname(os.path.abspath(__file__))
if _CORE_DIR not in sys.path:
    sys.path.append(_CORE_DIR)

from helpers import PY3, text_type, to_unicode as _to_unicode, notepad, NOTIFICATION, HAS_NPP

from npp_wx import (
    find_npp_hwnd,
    ensure_wx_app,
    run_on_npp_main_thread,
    stop_wx_idle_pump,
    set_tooltip as _set_tooltip,
)

_STYLE_MAP = {
    "exactfit": wx.BU_EXACTFIT,
    "left": wx.ALIGN_LEFT,
    "center": wx.ALIGN_CENTER,
    "right": wx.ALIGN_RIGHT,
    "readonly": wx.TE_READONLY,
    "multiline": wx.TE_MULTILINE,
    "password": wx.TE_PASSWORD,
    "no_border": wx.BORDER_NONE,
    "simple_border": wx.BORDER_SIMPLE,
}

def _resolve_style(raw_style, base=0):
    style = int(base)
    if not raw_style:
        return style
    if isinstance(raw_style, (int, long) if not PY3 else int):
        return style | int(raw_style)
    for token in str(raw_style).replace("|", ",").split(","):
        key = token.strip().lower()
        if key in _STYLE_MAP:
            style |= _STYLE_MAP[key]
    return style

# --- Shared VirtualList Widget (Defined Once) ---
class VirtualResultsList(wx.ListCtrl):
    """O(1) virtual ListCtrl capable of displaying 100,000+ pages with zero UI lag."""
    def __init__(self, parent, size=(-1, 135)):
        super(VirtualResultsList, self).__init__(
            parent,
            size=size,
            style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL | wx.LC_NO_HEADER | wx.BORDER_SIMPLE,
        )
        self.InsertColumn(0, u"Title")
        self._items = []
        self._status_msg = None
        self.Bind(wx.EVT_SIZE, self._on_resize)

    def _on_resize(self, event):
        w = self.GetClientSize().width
        if w > 20:
            self.SetColumnWidth(0, w - 4)
        event.Skip()

    def set_status(self, msg):
        self._status_msg = msg
        self._items = []
        self.SetItemCount(1 if msg else 0)
        self.Refresh()

    def set_items(self, items):
        self._status_msg = None
        self._items = items or []
        self.SetItemCount(len(self._items))
        if self._items:
            self.EnsureVisible(0)
        self.Refresh()

    def get_item(self, idx):
        if self._status_msg is None and 0 <= idx < len(self._items):
            return self._items[idx]
        return None

    def OnGetItemText(self, item, col):
        if self._status_msg is not None:
            return self._status_msg if item == 0 else u""
        if 0 <= item < len(self._items):
            return self._items[item].get("title", u"")
        return u""


# --- Single Declarative UI Registry ---
UI_REGISTRY = {}

class PillToggleSwitch(wx.Panel):
    """Anti-aliased ON/OFF pill toggle switch compatible with wx.CheckBox API."""
    def __init__(self, parent, checked=False, on_text=u"ON", off_text=u"OFF", size=(52, 22)):
        super(PillToggleSwitch, self).__init__(parent, size=size, style=wx.BORDER_NONE)
        self._checked = bool(checked)
        self._on_text = _to_unicode(on_text)
        self._off_text = _to_unicode(off_text)
        self._onchange = None

        self.SetMinSize(size)
        self.SetMaxSize(size)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))

        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_click)
        self.Bind(wx.EVT_LEFT_DCLICK, self._on_click)

    def GetValue(self):
        return self._checked

    def IsChecked(self):
        return self._checked

    def SetValue(self, state):
        new_state = bool(state)
        if self._checked != new_state:
            self._checked = new_state
            self.Refresh()

    def _on_click(self, event):
        self._checked = not self._checked
        self.Refresh()
        if self._onchange:
            self._onchange(self._checked)

    def _on_paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        bg = self.GetParent().GetBackgroundColour()
        dc.SetBackground(wx.Brush(bg))
        dc.Clear()

        w, h = self.GetClientSize()
        if w <= 2 or h <= 2:
            return

        gc = wx.GraphicsContext.Create(dc)
        if not gc:
            return

        radius = h / 2.0
        pad = 2.5
        knob_d = h - (pad * 2.0)

        # Pill track fill (Green for ON, Coral-Red for OFF)
        track_color = wx.Colour(76, 187, 79) if self._checked else wx.Colour(210, 92, 92)
        gc.SetBrush(wx.Brush(track_color))
        gc.SetPen(wx.TRANSPARENT_PEN)
        gc.DrawRoundedRectangle(0, 0, w, h, radius)

        # Label text ("ON" on left, "OFF" on right)
        font = self.GetFont()
        font.SetPointSize(max(7, int(h * 0.36)))
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        gc.SetFont(font, wx.Colour(245, 250, 245))

        label = self._on_text if self._checked else self._off_text
        tw, th = gc.GetTextExtent(label)
        ty = (h - th) / 2.0
        if self._checked:
            tx = max(radius * 0.45, (w - knob_d - pad - tw) / 2.0)
        else:
            tx = knob_d + pad + max(2.0, (w - knob_d - pad - tw) / 2.0 - 2.0)
        gc.DrawText(label, tx, ty)

        # Circular thumb knob
        knob_x = (w - knob_d - pad) if self._checked else pad
        knob_color = wx.Colour(236, 248, 236) if self._checked else wx.Colour(235, 235, 235)
        gc.SetBrush(wx.Brush(knob_color))
        gc.DrawEllipse(knob_x, pad, knob_d, knob_d)

class _WidgetData(dict):
    def __init__(self, **kwargs):
        super(_WidgetData, self).__init__(abspath=u"", relpath=u"", **kwargs)

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name)

    def __setattr__(self, name, value):
        self[name] = value

def register_widget(name, factory):
    UI_REGISTRY[name] = factory
    
def _make_virtual_list(parent, cfg):
    lst = VirtualResultsList(parent, size=cfg.get("size", (-1, 135)))
    if cfg.get("onselect"):
        lst.Bind(
            wx.EVT_LIST_ITEM_SELECTED,
            lambda e: cfg["onselect"](lst.get_item(e.GetIndex())),
        )
    lst._flex = cfg.get("flex", 0)
    return lst

def _make_button(parent, cfg):
    style = int(cfg.get("style", 0))
    if cfg.get("exactfit") or cfg.get("width") or cfg.get("size"):
        style |= wx.BU_EXACTFIT
    btn = wx.Button(parent, label=_to_unicode(cfg.get("label", u"")), style=style)
    _set_tooltip(btn, cfg.get("title") or cfg.get("hint"))
    if cfg.get("onclick"):
        btn.Bind(wx.EVT_BUTTON, lambda e: cfg["onclick"](btn))
    btn.InvalidateBestSize()
    btn._flex = cfg.get("flex", 0)
    return btn
    
def _make_toggle_button(parent, cfg):
    style = _resolve_style(cfg.get("style"))
    if cfg.get("exactfit") or cfg.get("width") or cfg.get("size"):
        style |= wx.BU_EXACTFIT

    on_label = _to_unicode(cfg.get("on_label") or cfg.get("label", u""))
    off_label = _to_unicode(cfg.get("off_label") or cfg.get("label", u""))
    checked = bool(cfg.get("checked", False))

    btn = wx.ToggleButton(parent, label=(on_label if checked else off_label), style=style)
    btn.SetValue(checked)
    _set_tooltip(btn, cfg.get("title") or cfg.get("hint"))

    def _on_toggle(e):
        state = btn.GetValue()
        btn.SetLabel(on_label if state else off_label)
        if cfg.get("onchange"):
            cfg["onchange"](state)

    btn.Bind(wx.EVT_TOGGLEBUTTON, _on_toggle)
    btn.InvalidateBestSize()
    btn._flex = cfg.get("flex", 0)
    return btn

def _make_label(parent, cfg):
    style = int(cfg.get("style", 0))
    lbl = wx.StaticText(parent, label=_to_unicode(cfg.get("label", u"")), style=style)
    lbl._flex = cfg.get("flex", 1)
    return lbl

def _make_checkbox(parent, cfg):
    chk = wx.CheckBox(parent, label=_to_unicode(cfg.get("label", u"")))
    chk.SetValue(bool(cfg.get("checked", False)))
    if cfg.get("onchange"):
        chk.Bind(wx.EVT_CHECKBOX, lambda e: cfg["onchange"](chk.IsChecked()))
    chk.InvalidateBestSize()
    chk._flex = cfg.get("flex", 0)
    return chk

def _make_choice(parent, cfg):
    choices = [_to_unicode(c) for c in cfg.get("choices", [])]
    ch = wx.Choice(parent, choices=choices)
    if choices:
        ch.SetSelection(int(cfg.get("selected", 0)))
    if cfg.get("onchange"):
        ch.Bind(wx.EVT_CHOICE, lambda e: cfg["onchange"](ch.GetStringSelection()))
    ch.InvalidateBestSize()
    ch._flex = cfg.get("flex", 0)
    return ch


def _make_textbox(parent, cfg):
    style = 0
    if cfg.get("readonly"):
        style |= wx.TE_READONLY
    if cfg.get("onsubmit"):
        style |= wx.TE_PROCESS_ENTER

    txt = wx.TextCtrl(parent, value=_to_unicode(cfg.get("value", u"")), style=style)
    if cfg.get("placeholder") and hasattr(txt, "SetHint"):
        txt.SetHint(_to_unicode(cfg["placeholder"]))
    if cfg.get("onkeyup"):
        txt.Bind(wx.EVT_TEXT, lambda e: cfg["onkeyup"](txt.GetValue()))
    if cfg.get("onsubmit"):
        txt.Bind(wx.EVT_TEXT_ENTER, lambda e: cfg["onsubmit"](txt.GetValue()))
    txt._flex = cfg.get("flex", 1)
    return txt

def _make_searchbox(parent, cfg):
    sc = wx.SearchCtrl(parent, style=wx.TE_PROCESS_ENTER)
    if cfg.get("placeholder"):
        sc.SetDescriptiveText(_to_unicode(cfg["placeholder"]))
    if cfg.get("onkeyup"):
        sc.Bind(wx.EVT_TEXT, lambda e: cfg["onkeyup"](sc.GetValue()))
    if cfg.get("onsubmit"):
        sc.Bind(wx.EVT_TEXT_ENTER, lambda e: cfg["onsubmit"](sc.GetValue()))
    sc._flex = cfg.get("flex", 1)
    return sc

def _make_vlist(parent, cfg):
    vl = VirtualResultsList(parent, size=(-1, cfg.get("height", 135)))
    if cfg.get("onselect"):
        vl.Bind(wx.EVT_LIST_ITEM_SELECTED, cfg["onselect"])
    vl._flex = cfg.get("flex", 0)
    return vl

def _make_toggle_switch(parent, cfg):
    sw = PillToggleSwitch(
        parent,
        checked=bool(cfg.get("checked", False)),
        on_text=cfg.get("on_text", u"ON"),
        off_text=cfg.get("off_text", u"OFF"),
        size=cfg.get("size", (52, 22)),
    )
    sw._onchange = cfg.get("onchange")
    _set_tooltip(sw, cfg.get("title") or cfg.get("hint"))
    sw._flex = cfg.get("flex", 0)
    return sw

register_widget("Button", _make_button)
register_widget("ToggleButton", _make_toggle_button)
register_widget("CheckBox", _make_checkbox)
register_widget("Choice", _make_choice)
register_widget("TextBox", _make_textbox)
register_widget("SearchBox", _make_searchbox)
register_widget("VirtualList", _make_vlist)
register_widget("Label", _make_label)
register_widget("ToggleSwitch", _make_toggle_switch)


# Keep only the docking-specific Win32 signatures in _user32:
_user32 = ctypes.WinDLL("user32", use_last_error=True)
LONG_PTR = ctypes.c_ssize_t
UINT_PTR = ctypes.c_size_t
TIMERPROC = ctypes.WINFUNCTYPE(None, wintypes.HWND, wintypes.UINT, UINT_PTR, wintypes.DWORD)

_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongPtrW.restype = LONG_PTR
_user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, LONG_PTR]
_user32.SetWindowLongPtrW.restype = LONG_PTR
_user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
_user32.SetParent.restype = wintypes.HWND
_user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.SendMessageW.restype = LONG_PTR
_user32.IsWindow.argtypes = [wintypes.HWND]
_user32.IsWindow.restype = wintypes.BOOL
_user32.SetTimer.argtypes = [wintypes.HWND, UINT_PTR, wintypes.UINT, TIMERPROC]
_user32.SetTimer.restype = UINT_PTR
_user32.KillTimer.argtypes = [wintypes.HWND, UINT_PTR]
_user32.KillTimer.restype = wintypes.BOOL

WM_USER = 0x0400
NPPMSG = WM_USER + 1000
NPPM_DMMSHOW = NPPMSG + 30
NPPM_DMMHIDE = NPPMSG + 31
NPPM_DMMDOCK = NPPMSG + 34
NPPM_DMMFLOAT = NPPMSG + 35
NPPM_DMMREGASDCKDLG = NPPMSG + 33
NPPM_ALLOCATECMDID = NPPMSG + 75

DOCK_POSITIONS = {
    "left":   0x00000000,
    "right":  0x02000000,
    "top":    0x04000000,
    "bottom": 0x06000000,
}


class tTbData(ctypes.Structure):
    _fields_ = [
        ("hClient", wintypes.HWND),
        ("pszName", wintypes.LPCWSTR),
        ("dlgID", ctypes.c_int),
        ("uMask", wintypes.UINT),
        ("hIconTab", wintypes.HICON),
        ("pszAddInfo", wintypes.LPCWSTR),
        ("rcFloat", wintypes.RECT),
        ("iPrevCont", ctypes.c_int),
        ("pszModuleName", wintypes.LPCWSTR),
    ]

if not hasattr(wx, "_npp_edge_dock_registry"):
    wx._npp_edge_dock_registry = {}

_timers = {}
_debounce_slots = {}
_pump_started = False
_npp_shutdown_hooked = False
_npp_shutting_down = False
_fallback_dlg_id = 56001
_cached_npp_hwnd = None

def allocate_npp_cmd_id(npp_hwnd=None):
    global _fallback_dlg_id
    hwnd = npp_hwnd or find_npp_hwnd()
    if hwnd:
        start_id = ctypes.c_int(0)
        ptr_val = ctypes.cast(ctypes.byref(start_id), ctypes.c_void_p).value
        ok = _user32.SendMessageW(hwnd, NPPM_ALLOCATECMDID, 1, ptr_val)
        if ok and start_id.value > 0:
            return start_id.value
    cid = _fallback_dlg_id
    _fallback_dlg_id += 1
    return cid
def _ensure_shutdown_hook():
    global _npp_shutdown_hooked
    if HAS_NPP and not _npp_shutdown_hooked:
        notepad.callback(_on_npp_shutdown, [NOTIFICATION.BEFORESHUTDOWN, NOTIFICATION.SHUTDOWN])
    _npp_shutdown_hooked = True

def _start_wx_idle_pump(npp_hwnd):
    global _pump_started
    if _pump_started:
        return
    _pump_started = True
    pump_id = 59101

    def _pump_cb(hwnd, msg, timer_id, dw_time):
        if not _npp_shutting_down:
            app = wx.GetApp()
            if app:
                app.ProcessPendingEvents()

    cb = TIMERPROC(_pump_cb)
    _timers[pump_id] = cb
    _user32.SetTimer(npp_hwnd, pump_id, 40, cb)

def run_on_npp_main_thread(func, delay_ms=10):
    if _npp_shutting_down:
        return
    npp_hwnd = find_npp_hwnd()
    if not npp_hwnd:
        return

    def _timer_cb(hwnd, msg, timer_id, dw_time):
        _user32.KillTimer(hwnd, timer_id)
        _timers.pop(timer_id, None)
        if not _npp_shutting_down:
            func()

    cb = TIMERPROC(_timer_cb)
    tid = (id(cb) & 0x7FFF) + 0x4100
    while tid in _timers:
        tid += 1
    _timers[tid] = cb
    _user32.SetTimer(npp_hwnd, tid, max(10, int(delay_ms)), cb)

def debounce_on_main_thread(key, func, delay_ms=180):
    if _npp_shutting_down:
        return
    npp_hwnd = find_npp_hwnd()
    if not npp_hwnd:
        return
    old_tid = _debounce_slots.pop(key, None)
    if old_tid is not None:
        _user32.KillTimer(npp_hwnd, old_tid)
        _timers.pop(old_tid, None)

    def _timer_cb(hwnd, msg, timer_id, dw_time):
        _user32.KillTimer(hwnd, timer_id)
        _timers.pop(timer_id, None)
        if _debounce_slots.get(key) == timer_id:
            _debounce_slots.pop(key, None)
            if not _npp_shutting_down:
                func()

    cb = TIMERPROC(_timer_cb)
    tid = (id(cb) & 0x7FFF) + 0x8100
    while tid in _timers:
        tid += 1
    _timers[tid] = cb
    _debounce_slots[key] = tid
    _user32.SetTimer(npp_hwnd, tid, max(15, int(delay_ms)), cb)

def _on_npp_shutdown(args=None):
    global _npp_shutting_down
    if _npp_shutting_down:
        return
    _npp_shutting_down = True
    try:
        from edge_browser import shutdown_all_browser_sessions
        shutdown_all_browser_sessions()
    except Exception:
        pass
    npp_hwnd = find_npp_hwnd()
    for _, inst in list(getattr(wx, "_npp_edge_dock_registry", {}).items()):
        try:
            if inst:
                inst.on_notepad_destroy()
        except Exception:
            pass
    if npp_hwnd:
        for tid in list(_debounce_slots.values()):
            try:
                _user32.KillTimer(npp_hwnd, tid)
            except Exception:
                pass
    _debounce_slots.clear()
    stop_wx_idle_pump(npp_hwnd)
    for _, inst in list(getattr(wx, "_npp_edge_dock_registry", {}).items()):
        try:
            if inst and _user32.IsWindow(inst.GetHandle()):
                inst.Destroy()
        except Exception:
            pass
    wx._npp_edge_dock_registry.clear()
    app = wx.GetApp()
    if app:
        try:
            app.ProcessPendingEvents()
            app.ExitMainLoop()
        except Exception:
            pass

class NppDockablePanel(wx.Frame):
    PANEL_NAME = u"Edge Dock Panel"
    DOCKING = u"left"
    DEFAULT_SIZE = (420, 640)

    def __init__(self):
        global init_size
        is_docked = bool(find_npp_hwnd())
        frame_style = (
            (wx.FRAME_NO_TASKBAR | wx.BORDER_NONE | wx.CLIP_CHILDREN)
            if is_docked
            else wx.DEFAULT_FRAME_STYLE
        )
        super(NppDockablePanel, self).__init__(
            None,
            title=_to_unicode(self.PANEL_NAME),
            size=self.DEFAULT_SIZE,
            style=frame_style,
        )
        self._tb_data = None
        self._npp_hwnd = None
        self._name_buf = ctypes.create_unicode_buffer(_to_unicode(self.PANEL_NAME))
        self._mod_buf = ctypes.create_unicode_buffer(u"PythonScript.dll")
        self.Bind(wx.EVT_SHOW, self._on_wx_show)
        self.Bind(wx.EVT_CLOSE, self._on_wx_close)


    def widget(self, wtype, name=None, **cfg):
        """Creates a registered widget once, attaches .data from cfg, binds self.<name>, and returns it."""
        obj = UI_REGISTRY[wtype](self, cfg)

        if cfg.get("fontsize") or cfg.get("fontbold"):
            font = obj.GetFont()
            if cfg.get("fontsize"):
                font.SetPointSize(int(cfg["fontsize"]))
            if cfg.get("fontbold"):
                font.SetWeight(wx.FONTWEIGHT_BOLD)
            obj.SetFont(font)
            obj.InvalidateBestSize()
        if cfg.get("size"):
            sz = cfg["size"]
            obj.SetMinSize((int(sz[0]) if sz[0] is not None else -1, int(sz[1]) if sz[1] is not None else -1))
        elif cfg.get("width"):
            obj.SetMinSize((int(cfg["width"]), -1))
        if not hasattr(obj, "data"):
            obj.data = _WidgetData()
        obj.data.update(cfg)
        if name:
            setattr(self, name, obj)
        return obj

    def hbox(self, name, children, pad=4):
        box = wx.BoxSizer(wx.HORIZONTAL)
        setattr(self, name, box)
        box._pad = pad
        for child in children:
            flex = getattr(child, "_flex", 0)
            box.Add(child, flex, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        return box

    def build_ui(self, rows):
        root_sizer = wx.BoxSizer(wx.VERTICAL)
        for row in rows:
            if isinstance(row, wx.Sizer):
                root_sizer.Add(row, 0, wx.EXPAND | wx.ALL, getattr(row, "_pad", 4))
            else:
                root_sizer.Add(row, getattr(row, "_flex", 1), wx.EXPAND)
        self.SetSizer(root_sizer)
        self.Layout()

    def _on_wx_show(self, event):
        if not event.IsShown():
            self.on_panel_hidden()
        event.Skip()

    def _on_wx_close(self, event):
        self.on_panel_hidden()
        if not find_npp_hwnd():
            self.on_notepad_destroy()
            wx._npp_edge_dock_registry.pop(self.PANEL_NAME, None)
            app = wx.GetApp()
            if app and not wx._npp_edge_dock_registry:
                app.ExitMainLoop()
        event.Skip()


    def on_panel_hidden(self):
        pass

    def _dock_to_npp(self, npp_hwnd):
        self._npp_hwnd = npp_hwnd
        hwnd = self.GetHandle()
        GWL_STYLE = -16
        WS_CHILD = 0x40000000
        WS_CLIPCHILDREN = 0x02000000
        WS_CLIPSIBLINGS = 0x04000000
        WS_POPUP = 0x80000000
        style = _user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        new_style = (style & ~WS_POPUP) | WS_CHILD | WS_CLIPCHILDREN | WS_CLIPSIBLINGS
        _user32.SetWindowLongPtrW(hwnd, GWL_STYLE, new_style)
        _user32.SetParent(hwnd, npp_hwnd)
        tb = tTbData()
        tb.hClient = hwnd
        tb.pszName = ctypes.cast(self._name_buf, wintypes.LPCWSTR)
        tb.dlgID = allocate_npp_cmd_id(npp_hwnd)
        tb.uMask = DOCK_POSITIONS.get(self.DOCKING.lower(), DOCK_POSITIONS["right"])
        tb.iPrevCont = -1
        tb.pszModuleName = ctypes.cast(self._mod_buf, wintypes.LPCWSTR)
        self._tb_data = tb
        _user32.SendMessageW(npp_hwnd, NPPM_DMMREGASDCKDLG, 0, ctypes.addressof(tb))
        self.Show()
        self.Layout()
        self.Refresh()

    def reveal(self):
        if self._npp_hwnd and _user32.IsWindow(self._npp_hwnd):
            _user32.SendMessageW(self._npp_hwnd, NPPM_DMMSHOW, 0, self.GetHandle())
        self.Show()
        self.Layout()
        self.Refresh()

    def on_panel_shown(self):
        pass

    def on_notepad_destroy(self):
        pass

    @classmethod
    def get_instance(cls):
        inst = wx._npp_edge_dock_registry.get(cls.PANEL_NAME)
        if inst and _user32.IsWindow(inst.GetHandle()):
            return inst
        return None

    @classmethod
    def show_or_focus(cls, delay_sec=0.0):
        _ensure_shutdown_hook()
        def _create_on_main():
            if _npp_shutting_down:
                return
            npp_hwnd = find_npp_hwnd()
            inst = cls.get_instance()
            if inst is not None:
                inst.reveal()
                inst.on_panel_shown()
                return
            inst = cls()
            wx._npp_edge_dock_registry[cls.PANEL_NAME] = inst
            if npp_hwnd:
                inst._dock_to_npp(npp_hwnd)
            else:
                inst.SetSize(cls.DEFAULT_SIZE)
                inst.Centre()
                inst.Show()
            inst.on_panel_shown()
        ensure_wx_app(_create_on_main, delay_ms=max(10, int(delay_sec * 1000)))
