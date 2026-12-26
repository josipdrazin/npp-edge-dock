# -*- coding: utf-8 -*-
import ctypes
from ctypes import wintypes
import inspect
import threading
import wx
from helpers import to_unicode

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_UINT_PTR = ctypes.c_size_t
_TIMERPROC = ctypes.WINFUNCTYPE(None, wintypes.HWND, wintypes.UINT, _UINT_PTR, wintypes.DWORD)
_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

_user32.SetTimer.argtypes = [wintypes.HWND, _UINT_PTR, wintypes.UINT, _TIMERPROC]
_user32.SetTimer.restype = _UINT_PTR
_user32.KillTimer.argtypes = [wintypes.HWND, _UINT_PTR]
_user32.KillTimer.restype = wintypes.BOOL
_user32.IsWindow.argtypes = [wintypes.HWND]
_user32.IsWindow.restype = wintypes.BOOL
_user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetClassNameW.restype = ctypes.c_int
_user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.SendMessageW.restype = ctypes.c_ssize_t
_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.DestroyWindow.restype = wintypes.BOOL

_kernel32.GetCurrentProcessId.argtypes = []
_kernel32.GetCurrentProcessId.restype = wintypes.DWORD


# SECTION: TOOLTIP BEGIN

_TTM_ADDTOOLW = 0x0400 + 50
_TTF_IDISHWND = 0x0001
_TTF_SUBCLASS = 0x0010
_TTS_ALWAYSTIP = 0x01
_TTS_NOPREFIX = 0x02

class _TOOLINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("hwnd", wintypes.HWND),
        ("uId", ctypes.c_size_t),
        ("rect", wintypes.RECT),
        ("hinst", wintypes.HINSTANCE),
        ("lpszText", wintypes.LPCWSTR),
        ("lparam", ctypes.c_ssize_t),
        ("lpReserved", ctypes.c_void_p),
    ]

_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.SendMessageW.restype = ctypes.c_ssize_t

_win32_tip_hwnd = None

def set_tooltip(widget, text):
    """Attaches a reliable Win32 tooltips_class32 tip to any wx widget inside Notepad++."""
    global _win32_tip_hwnd
    if not widget or not text:
        return
    tip_u = to_unicode(text)

    if not _win32_tip_hwnd or not _user32.IsWindow(_win32_tip_hwnd):
        _win32_tip_hwnd = _user32.CreateWindowExW(
            0x00000008,  # WS_EX_TOPMOST
            u"tooltips_class32",
            None,
            0x80000000 | _TTS_ALWAYSTIP | _TTS_NOPREFIX,  # WS_POPUP | ...
            0, 0, 0, 0,
            None, None, None, None,
        )

    ctrl_hwnd = widget.GetHandle()
    ti = _TOOLINFOW()
    ti.cbSize = ctypes.sizeof(_TOOLINFOW)
    ti.uFlags = _TTF_IDISHWND | _TTF_SUBCLASS
    ti.hwnd = ctrl_hwnd
    ti.uId = ctrl_hwnd
    ti.lpszText = tip_u

    # Keep references alive so Python's GC does not free the buffer while Win32 reads it
    widget._win32_tip_ref = (ti, tip_u)
    lparam = ctypes.cast(ctypes.byref(ti), ctypes.c_void_p).value
    _user32.SendMessageW(_win32_tip_hwnd, _TTM_ADDTOOLW, 0, lparam)

# SECTION: TOOLTIP END

_timers = {}
_pump_started = False
_cached_npp_hwnd = None
_PUMP_TIMER_ID = 59101


def find_npp_hwnd():
    """Finds the Notepad++ main window belonging to the current process."""
    global _cached_npp_hwnd
    if _cached_npp_hwnd and _user32.IsWindow(_cached_npp_hwnd):
        return _cached_npp_hwnd

    target_pid = _kernel32.GetCurrentProcessId()
    found = []

    def _enum_cb(hwnd, lparam):
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == target_pid:
            buf = ctypes.create_unicode_buffer(64)
            _user32.GetClassNameW(hwnd, buf, 64)
            if buf.value == u"Notepad++":
                found.append(hwnd)
                return False
        return True

    _user32.EnumWindows(_WNDENUMPROC(_enum_cb), 0)
    if found:
        _cached_npp_hwnd = found[0]
    return _cached_npp_hwnd


def start_wx_idle_pump(npp_hwnd=None):
    """Pumps wx.App pending/idle events safely on Notepad++'s main thread."""
    global _pump_started
    if _pump_started:
        return
    hwnd = npp_hwnd or find_npp_hwnd()
    if not hwnd:
        return
    _pump_started = True

    def _pump_cb(h, msg, timer_id, dw_time):
        app = wx.GetApp()
        if app:
            app.ProcessPendingEvents()

    cb = _TIMERPROC(_pump_cb)
    _timers[_PUMP_TIMER_ID] = cb
    _user32.SetTimer(hwnd, _PUMP_TIMER_ID, 40, cb)


def stop_wx_idle_pump(npp_hwnd=None):
    """Stops the Win32 idle pump and clears active timer callbacks on shutdown."""
    global _pump_started, _win32_tip_hwnd
    hwnd = npp_hwnd or find_npp_hwnd()
    if hwnd:
        for tid in list(_timers.keys()):
            try:
                _user32.KillTimer(hwnd, tid)
            except Exception:
                pass
    _timers.clear()
    _pump_started = False

    if _win32_tip_hwnd and _user32.IsWindow(_win32_tip_hwnd):
        try:
            _user32.DestroyWindow(_win32_tip_hwnd)
        except Exception:
            pass
    _win32_tip_hwnd = None

def run_on_npp_main_thread(func, delay_ms=10):
    """Schedules func() to execute on Notepad++'s true Win32 main GUI thread."""
    npp_hwnd = find_npp_hwnd()
    if not npp_hwnd:
        func()
        return

    def _timer_cb(hwnd, msg, timer_id, dw_time):
        _user32.KillTimer(hwnd, timer_id)
        _timers.pop(timer_id, None)
        func()

    cb = _TIMERPROC(_timer_cb)
    tid = (id(cb) & 0x7FFF) + 0x4100
    while tid in _timers:
        tid += 1
    _timers[tid] = cb
    _user32.SetTimer(npp_hwnd, tid, max(10, int(delay_ms)), cb)


def ensure_wx_app(on_ready=None, delay_ms=10):
    """Creates/reuses wx.App on Notepad++'s main thread, then calls on_ready()."""
    def _init():
        app = wx.GetApp()
        if app is None:
            app = wx.App(False)
            app.SetExitOnFrameDelete(False)
            wx._npp_wx_app = app
        start_wx_idle_pump()
        if on_ready:
            on_ready()

    if wx.GetApp() is not None and wx.IsMainThread():
        _init()
    else:
        run_on_npp_main_thread(_init, delay_ms=delay_ms)


def safe_call(fn, *args, **kwargs):
    """Run any wx UI function safely on Notepad++'s wx GUI thread from any thread."""
    if wx.GetApp() is not None:
        if wx.IsMainThread():
            return fn(*args, **kwargs)
        wx.CallAfter(fn, *args, **kwargs)
        return
    ensure_wx_app(lambda: fn(*args, **kwargs))


def safe_start_timer(timer, milliseconds, oneShot=False):
    """Start a wx.Timer safely from any thread."""
    if timer:
        safe_call(timer.Start, milliseconds, oneShot=oneShot)


def safe_stop_timer(timer):
    """Stop a wx.Timer safely from any thread."""
    if not timer:
        return
    def _stop():
        try:
            if timer and timer.IsRunning():
                timer.Stop()
        except RuntimeError:
            pass
    safe_call(_stop)


def run_delayed(delay_sec, ui_callback, *args, **kwargs):
    """Background delay that marshals the final UI action onto wx's main thread."""
    def _worker():
        safe_call(ui_callback, *args, **kwargs)
    t = threading.Timer(delay_sec, _worker)
    t.daemon = True
    t.start()
    return t


# --- Out-GridView Inspector ---
class VirtualGridList(wx.ListCtrl):
    def __init__(self, parent, columns):
        super(VirtualGridList, self).__init__(
            parent,
            style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.BORDER_SIMPLE
        )
        self.rows = []
        for idx, col_name in enumerate(columns):
            width = 200 if idx == 0 else (120 if idx == 1 else 320)
            self.InsertColumn(idx, col_name, width=width)

    def set_rows(self, rows):
        self.rows = rows
        self.SetItemCount(len(rows))
        if len(rows) > 0:
            self.RefreshItems(0, min(len(rows) - 1, 50))
        else:
            self.Refresh()

    def OnGetItemText(self, item, col):
        if 0 <= item < len(self.rows):
            return str(self.rows[item][col])
        return ""


class OutGridViewDialog(wx.Frame):
    def __init__(self, rows, columns, title="Out-GridView"):
        super(OutGridViewDialog, self).__init__(None, title=title, size=(680, 440))
        self.all_rows = rows
        self.sort_col = 0
        self.sort_asc = True
        self._right_clicked_row = None

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        self.search_ctrl = wx.TextCtrl(panel)
        self.search_ctrl.SetHint("Filter items (space-separated words)...")
        vbox.Add(self.search_ctrl, 0, wx.ALL | wx.EXPAND, 6)
        self.list_ctrl = VirtualGridList(panel, columns)
        vbox.Add(self.list_ctrl, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 6)
        panel.SetSizer(vbox)

        self.search_ctrl.Bind(wx.EVT_TEXT, self._on_filter)
        self.list_ctrl.Bind(wx.EVT_LIST_COL_CLICK, self._on_col_click)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self._on_right_click)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)

        self.list_ctrl.set_rows(self.all_rows)
        self.Centre()
        self.Show()
        self.search_ctrl.SetFocus()

    def _copy_to_clipboard(self, text):
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(str(text)))
            wx.TheClipboard.Close()

    def _on_right_click(self, event):
        idx = event.GetIndex()
        if idx < 0 or idx >= len(self.list_ctrl.rows):
            return
        self._right_clicked_row = self.list_ctrl.rows[idx]

        menu = wx.Menu()
        item1 = menu.Append(wx.ID_ANY, "Copy all cells in row")
        item2 = menu.Append(wx.ID_ANY, "Copy name")
        item3 = menu.Append(wx.ID_ANY, "Copy value")

        self.Bind(wx.EVT_MENU, self._copy_all, item1)
        self.Bind(wx.EVT_MENU, self._copy_name, item2)
        self.Bind(wx.EVT_MENU, self._copy_value, item3)

        self.PopupMenu(menu)
        menu.Destroy()

    def _copy_all(self, event):
        row = self._right_clicked_row
        self._copy_to_clipboard("\t".join(str(row[i]) for i in range(len(row) - 1)))

    def _copy_name(self, event):
        self._copy_to_clipboard(self._right_clicked_row[0])

    def _copy_value(self, event):
        self._copy_to_clipboard(self._right_clicked_row[2])

    def _on_key(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.Close()
        else:
            event.Skip()

    def _on_filter(self, event):
        q = self.search_ctrl.GetValue().strip().lower()
        if not q:
            self.list_ctrl.set_rows(self.all_rows)
            return
        words = q.split()
        filtered = [row for row in self.all_rows if all(w in row[3] for w in words)]
        self.list_ctrl.set_rows(filtered)

    def _on_col_click(self, event):
        col = event.GetColumn()
        if self.sort_col == col:
            self.sort_asc = not self.sort_asc
        else:
            self.sort_col = col
            self.sort_asc = True

        def sort_key(row):
            val = row[col]
            try:
                return (0, float(val))
            except Exception:
                return (1, str(val).lower())

        self.all_rows.sort(key=sort_key, reverse=not self.sort_asc)
        self._on_filter(None)


def out_grid_view(data, title=None):
    rows = []
    columns = ["Name", "Type", "Value"]

    if isinstance(data, dict):
        columns = ["Key", "Type", "Value"]
        for k, v in data.items():
            s_k, s_t, s_v = str(k), type(v).__name__, repr(v)[:200]
            rows.append((s_k, s_t, s_v, "{} {} {}".format(s_k, s_t, s_v).lower()))
    elif isinstance(data, (list, tuple, set)):
        columns = ["Index", "Type", "Value"]
        for i, item in enumerate(data):
            s_i, s_t, s_v = str(i), type(item).__name__, str(item)[:200]
            rows.append((s_i, s_t, s_v, "{} {} {}".format(s_i, s_t, s_v).lower()))
    else:
        for name in dir(data):
            try:
                val = getattr(data, name)
                t_name = type(val).__name__
                preview = repr(val)[:200] if not inspect.isclass(val) and not inspect.isfunction(val) else str(val)
            except Exception as ex:
                t_name = "Error"
                preview = str(ex)
            rows.append((name, t_name, preview, "{} {} {}".format(name, t_name, preview).lower()))
        dlg_title = title or "Out-GridView ({} items)".format(len(rows))
        ensure_wx_app(lambda: OutGridViewDialog(rows, columns, dlg_title))