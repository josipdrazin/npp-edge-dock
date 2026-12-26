# -*- coding: utf-8 -*-
import base64
import io
import sys
import threading
import wx
from cdp_client import HeadlessBrowserSession
from helpers import text_type
from win32_dock import register_widget

_unichr = chr if sys.version_info[0] >= 3 else unichr

_ACTIVE_SESSIONS = []


def shutdown_all_browser_sessions():
    for sess in list(_ACTIVE_SESSIONS):
        try:
            sess.close()
        except Exception:
            pass
    del _ACTIVE_SESSIONS[:]


class EdgeCastPanel(wx.Panel):
    """wx.Panel that casts live frames from headless Edge/Chrome and forwards user input."""

    def __init__(self, parent, quality=85):
        super(EdgeCastPanel, self).__init__(
            parent,
            style=wx.BORDER_NONE | wx.WANTS_CHARS | wx.FULL_REPAINT_ON_RESIZE,
        )
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetBackgroundColour(wx.Colour(255, 255, 255))

        self._quality = quality
        self._session = None
        self._bitmap = None
        self._link_callback = None
        self._url_callback = None
        self._pending_url = None
        self._pending_html = None
        self._last_size = (0, 0)
        self._resize_timer = wx.Timer(self)
        self._starting = False
        self._latest_frame_bytes = None
        self._frame_paint_queued = False
        self._left_btn_down = False
        self._resize_paused = False

        self.Bind(wx.EVT_MOUSE_CAPTURE_LOST, self._on_capture_lost)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_SIZE, self._on_size)
        self.Bind(wx.EVT_TIMER, self._apply_resize, self._resize_timer)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_mouse_down)
        self.Bind(wx.EVT_LEFT_UP, self._on_mouse_up)
        self.Bind(wx.EVT_MOTION, self._on_mouse_move)
        self.Bind(wx.EVT_MOUSEWHEEL, self._on_mouse_wheel)
        self.Bind(wx.EVT_CHAR, self._on_char)
        self.Bind(wx.EVT_KEY_DOWN, self._on_key_down)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def start_browser(self):
        if self._session is not None or self._starting:
            return
        self._starting = True

        w, h = self.GetClientSize()
        w, h = max(200, w), max(200, h)
        self._last_size = (w, h)

        def _boot_worker():
            try:
                sess = HeadlessBrowserSession(width=w, height=h)
            except Exception:
                self._starting = False
                return

            if not self:
                try:
                    sess.close()
                except Exception:
                    pass
                return

            self._session = sess
            self._starting = False
            if sess not in _ACTIVE_SESSIONS:
                _ACTIVE_SESSIONS.append(sess)

            sess.on("Page.screencastFrame", self._on_screencast_frame)
            sess.on("Runtime.bindingCalled", self._on_binding_called)
            sess.send("Runtime.addBinding", {"name": "pyNavigateLink"}, wait=False)

            sess.send("Network.enable", wait=False)
            sess.send("Network.setBlockedURLs", {"urls": ["http://*", "https://*"]}, wait=False)

            sess.send("Page.enable", wait=False)
            sess.on("Page.frameNavigated", self._on_frame_navigated)
            sess.send(
                "Page.addScriptToEvaluateOnNewDocument",
                {
                    "source": """
                    document.addEventListener('click', function(e) {
                        var a = e.target && e.target.closest ? e.target.closest('a') : null;
                        if (!a) return;
                        var href = a.getAttribute('href') || '';
                        if (!href || href.charAt(0) === '#') return;
                        if (/^https?:\\/\\//i.test(href) || /^\\/\\//.test(href)) {
                            e.preventDefault();
                            e.stopPropagation();
                            return;
                        }
                        if (window.location.protocol === 'file:' && typeof window.pyNavigateLink === 'function') {
                            e.preventDefault();
                            e.stopPropagation();
                            window.pyNavigateLink(href);
                        }
                    }, true);
                    """
                },
                wait=False,
            )

            self._start_screencast(w, h)
            def _sync_initial_viewport():
                if not (self and self._session):
                    return
                cw, ch = self.GetClientSize()
                cw, ch = max(100, cw), max(100, ch)
                self._last_size = (cw, ch)
                self._session.send("Page.stopScreencast", wait=False)
                self._session.send(
                    "Emulation.setDeviceMetricsOverride",
                    {"width": cw, "height": ch, "deviceScaleFactor": 1, "mobile": False},
                    wait=False,
                )
                self._start_screencast(cw, ch)

            wx.CallAfter(_sync_initial_viewport)

            if self._pending_url:
                url = self._pending_url
                self._pending_url = None
                self.load_url(url)
            elif self._pending_html is not None:
                html_str, base_url = self._pending_html
                self._pending_html = None
                self.load_html(html_str, base_url=base_url)

        t = threading.Thread(target=_boot_worker)
        t.daemon = True
        t.start()

    def _start_screencast(self, w, h):
        if not self._session:
            return
        self._session.send(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": self._quality,
                "maxWidth": max(100, w),
                "maxHeight": max(100, h),
                "everyNthFrame": 1,
            },
            wait=False,
        )

    def set_offline_mode(self, enabled=True):
        if not self._session:
            return
        self._session.send("Network.enable")
        if enabled:
            self._session.send("Network.setBlockedURLs", {"urls": ["http://*", "https://*"]})
        else:
            self._session.send("Network.setBlockedURLs", {"urls": []})

    def set_link_callback(self, fn):
        self._link_callback = fn

    def set_url_callback(self, fn):
        self._url_callback = fn

    def _on_binding_called(self, params):
        if params.get("name") == "pyNavigateLink" and self._link_callback:
            href = params.get("payload", "")
            wx.CallAfter(self._link_callback, href)

    def _on_screencast_frame(self, params):
        b64_data = params.get("data", "")
        session_id = params.get("sessionId")
        if self._session and session_id is not None:
            self._session.send("Page.screencastFrameAck", {"sessionId": session_id}, wait=False)
        if not b64_data:
            return

        try:
            self._latest_frame_bytes = base64.b64decode(b64_data)
            if not self._frame_paint_queued:
                self._frame_paint_queued = True
                wx.CallAfter(self._flush_latest_frame)
        except Exception:
            pass

    def _flush_latest_frame(self):
        self._frame_paint_queued = False
        raw_bytes = self._latest_frame_bytes
        self._latest_frame_bytes = None
        if not (self and raw_bytes):
            return
        img = wx.Image(io.BytesIO(raw_bytes))
        if img.IsOk():
            self._bitmap = wx.Bitmap(img)
            self.Refresh(eraseBackground=False)

    def _update_frame_bitmap(self, raw_bytes):
        if not self:
            return
        img = wx.Image(io.BytesIO(raw_bytes))
        if img.IsOk():
            self._bitmap = wx.Bitmap(img)
            self.Refresh(eraseBackground=False)

    def _on_paint(self, event):
        dc = wx.BufferedPaintDC(self)
        w, h = self.GetClientSize()
        dc.SetBrush(wx.Brush(self.GetBackgroundColour()))
        dc.SetPen(wx.TRANSPARENT_PEN)
        dc.DrawRectangle(0, 0, w, h)
        if self._bitmap and self._bitmap.IsOk():
            dc.DrawBitmap(self._bitmap, 0, 0, False)

    def _on_size(self, event):
        event.Skip()
        if not getattr(self, "_resize_paused", False):
            if wx.IsMainThread():
                self._resize_timer.StartOnce(150)
            else:
                wx.CallAfter(self._resize_timer.StartOnce, 150)

    def _on_frame_navigated(self, params):
        frame = params.get("frame", {})
        if not frame.get("parentId") and self._url_callback:
            url = frame.get("url", "")
            wx.CallAfter(self._url_callback, url)

    def set_dark_mode(self, enabled=True):
        if not self._session:
            return
        scheme = "dark" if enabled else "light"
        self._session.send(
            "Emulation.setEmulatedMedia",
            {"features": [{"name": "prefers-color-scheme", "value": scheme}]},
        )
        self._session.send("Emulation.setAutoDarkModeOverride", {"enabled": bool(enabled)})

    def _apply_resize(self, event):
        if not self._session:
            return
        w, h = self.GetClientSize()
        w, h = max(100, w), max(100, h)
        if (w, h) == self._last_size:
            return
        self._last_size = (w, h)

        self._session.send("Page.stopScreencast", wait=False)
        self._session.send("Emulation.clearDeviceMetricsOverride", wait=False)
        self._session.send("Emulation.setVisibleSize", {"width": w, "height": h}, wait=False)
        self._start_screencast(w, h)

    def _on_mouse_down(self, event):
        self.SetFocus()
        self._left_btn_down = True
        if not self.HasCapture():
            self.CaptureMouse()
        if self._session:
            x, y = event.GetX(), event.GetY()
            self._session.send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mousePressed",
                    "x": x,
                    "y": y,
                    "button": "left",
                    "buttons": 1,
                    "clickCount": 1,
                },
                wait=False,
            )
        event.Skip()

    def _on_mouse_up(self, event):
        self._left_btn_down = False
        if self.HasCapture():
            self.ReleaseMouse()
        if self._session:
            x, y = event.GetX(), event.GetY()
            self._session.send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseReleased",
                    "x": x,
                    "y": y,
                    "button": "left",
                    "buttons": 0,
                    "clickCount": 1,
                },
                wait=False,
            )
        event.Skip()

    def _on_mouse_move(self, event):
        if self._session:
            is_dragging = self._left_btn_down or event.Dragging()
            params = {
                "type": "mouseMoved",
                "x": event.GetX(),
                "y": event.GetY(),
                "buttons": 1 if is_dragging else 0,
            }
            if is_dragging:
                params["button"] = "left"
            self._session.send("Input.dispatchMouseEvent", params, wait=False)
        event.Skip()

    def _on_capture_lost(self, event):
        self._left_btn_down = False

    def _on_mouse_wheel(self, event):
        if self._session:
            delta_y = -event.GetWheelRotation()
            self._session.send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseWheel",
                    "x": event.GetX(),
                    "y": event.GetY(),
                    "deltaX": 0,
                    "deltaY": delta_y,
                },
                wait=False,
            )
        event.Skip()

    def _on_char(self, event):
        if self._session:
            code = event.GetUnicodeKey()
            if code and code >= 32:
                self._session.send("Input.dispatchKeyEvent", {"type": "char", "text": _unichr(code)}, wait=False)
        event.Skip()

    def _on_key_down(self, event):
        kc = event.GetKeyCode()
        if kc == wx.WXK_ESCAPE:
            parent = self.GetParent()
            while parent:
                if getattr(parent, "_theater_mode", False) and hasattr(parent, "toggle_theater_mode"):
                    wx.CallAfter(parent.toggle_theater_mode, False)
                    return
                parent = parent.GetParent()

        if self._session:
            special = {
                wx.WXK_BACK: ("Backspace", 8),
                wx.WXK_RETURN: ("Enter", 13),
                wx.WXK_ESCAPE: ("Escape", 27),
                wx.WXK_PAGEUP: ("PageUp", 33),
                wx.WXK_PAGEDOWN: ("PageDown", 34),
                wx.WXK_LEFT: ("ArrowLeft", 37),
                wx.WXK_UP: ("ArrowUp", 38),
                wx.WXK_RIGHT: ("ArrowRight", 39),
                wx.WXK_DOWN: ("ArrowDown", 40),
            }
            if kc in special:
                key_name, vk = special[kc]
                self._session.send(
                    "Input.dispatchKeyEvent",
                    {"type": "keyDown", "key": key_name, "windowsVirtualKeyCode": vk},
                    wait=False,
                )
                self._session.send(
                    "Input.dispatchKeyEvent",
                    {"type": "keyUp", "key": key_name, "windowsVirtualKeyCode": vk},
                    wait=False,
                )
        event.Skip()

    def load_url(self, url):
        if not self._session:
            self._pending_url = url
            self._pending_html = None
            return
        self._session.send("Page.navigate", {"url": url}, wait=False)

    def load_html(self, html_content, base_url=None):
        if not self._session:
            self._pending_html = (html_content, base_url)
            self._pending_url = None
            return
        raw_bytes = html_content.encode("utf-8") if isinstance(html_content, text_type) else html_content
        data_uri = "data:text/html;charset=utf-8;base64," + base64.b64encode(raw_bytes).decode("ascii")
        self._session.send("Page.navigate", {"url": data_uri}, wait=False)

    def go_back(self):
        if self._session:
            self._session.send("Runtime.evaluate", {"expression": "history.back()"})

    def go_forward(self):
        if self._session:
            self._session.send("Runtime.evaluate", {"expression": "history.forward()"})

    def export_pdf(self, out_path, landscape=False):
        if not self._session:
            return False
        res = self._session.send(
            "Page.printToPDF",
            {
                "landscape": bool(landscape),
                "printBackground": True,
                "preferCSSPageSize": True,
            },
        )
        b64_pdf = (res or {}).get("result", {}).get("data")
        if not b64_pdf:
            return False
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(b64_pdf))
        return True

    def shutdown_browser(self):
        self._resize_timer.Stop()
        self._starting = False
        if self._session:
            sess = self._session
            self._session = None
            if sess in _ACTIVE_SESSIONS:
                _ACTIVE_SESSIONS.remove(sess)
            t = threading.Thread(target=sess.close)
            t.daemon = True
            t.start()

    def _on_destroy(self, event):
        if event.GetEventObject() is self:
            self.shutdown_browser()
        event.Skip()


register_widget("EdgeCastPanel", lambda parent, cfg: EdgeCastPanel(parent, quality=cfg.get("quality", 90)))
