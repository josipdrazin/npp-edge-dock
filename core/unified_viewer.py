# -*- coding: utf-8 -*-
import codecs
import json
import os
import re
import shutil
import subprocess
import threading
import sys
import wx

try:
    from urllib.request import pathname2url
    from html.parser import HTMLParser
    from html import unescape as html_unescape
except ImportError:
    from urllib import pathname2url
    from HTMLParser import HTMLParser
    html_unescape = HTMLParser().unescape

from win32_dock import NppDockablePanel, debounce_on_main_thread, _set_tooltip, _to_unicode
import edge_browser  # Ensures EdgeCastPanel is registered once in UI_REGISTRY
from npp_wx import safe_call, safe_start_timer, safe_stop_timer
from helpers import resolve_docs_dir, notepad, editor, NOTIFICATION, SCINTILLANOTIFICATION
npp_docs = os.path.join(notepad.getPluginConfigDir(), "PythonScript", "docs")

_TAG_RE = re.compile(r"<[^>]+>")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_HEADING_RE = re.compile(r"<h[1-4][^>]*>(.*?)</h[1-4]>", re.IGNORECASE | re.DOTALL)
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)

def _fast_extract_html(raw_u, fallback_title):
    m_title = _TITLE_RE.search(raw_u)
    title = html_unescape(_TAG_RE.sub(u" ", m_title.group(1))).strip() if m_title else fallback_title
    title = u" ".join(title.split()) or fallback_title

    headings = u" ".join(
        html_unescape(_TAG_RE.sub(u" ", m.group(1)))
        for m in _HEADING_RE.finditer(raw_u)
    )
    cleaned = _SCRIPT_STYLE_RE.sub(u" ", raw_u)
    snippet = u" ".join(html_unescape(_TAG_RE.sub(u" ", cleaned)).split())[:1500]
    return title, u" ".join(headings.split()), snippet

# --- Pure Helpers (No UI / Widget Creation) ---
def _escape_html(text):
    return (text
            .replace(u"&", u"&amp;")
            .replace(u"<", u"&lt;")
            .replace(u">", u"&gt;")
            .replace(u'"', u"&quot;"))

def _inline_md(text):
    text = _escape_html(text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r'<img src="\2" alt="\1">', text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*\*([^*]+)\*\*\*", r"<strong><em>\1</em></strong>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    text = re.sub(r"_([^_]+)_", r"<em>\1</em>", text)
    text = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", text)
    return text

def render_markdown_to_html(md_text):
    lines = md_text.splitlines()
    out = []
    in_code = False
    code_lang = u""
    code_buf = []
    in_ul = False
    in_ol = False
    in_quote = False

    def close_blocks():
        if in_ul:
            out.append(u"</ul>")
        if in_ol:
            out.append(u"</ol>")
        if in_quote:
            out.append(u"</blockquote>")
        return False, False, False

    for line in lines:
        fence = re.match(r"^```(\w*)\s*$", line)
        if fence:
            if not in_code:
                in_ul, in_ol, in_quote = close_blocks()
                in_code = True
                code_lang = fence.group(1)
                code_buf = []
            else:
                cls = u' class="language-{0}"'.format(_escape_html(code_lang)) if code_lang else u""
                out.append(u"<pre><code{0}>{1}</code></pre>".format(cls, _escape_html(u"\n".join(code_buf))))
                in_code = False
            continue

        if in_code:
            code_buf.append(line)
            continue

        stripped = line.strip()
        if not stripped:
            in_ul, in_ol, in_quote = close_blocks()
            continue

        if re.match(r"^([-*_])\1{2,}\s*$", stripped):
            in_ul, in_ol, in_quote = close_blocks()
            out.append(u"<hr>")
            continue

        h_match = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if h_match:
            in_ul, in_ol, in_quote = close_blocks()
            lvl = len(h_match.group(1))
            out.append(u"<h{0}>{1}</h{0}>".format(lvl, _inline_md(h_match.group(2))))
            continue

        if stripped.startswith(u">"):
            if not in_quote:
                in_ul, in_ol, in_quote = close_blocks()
                out.append(u"<blockquote>")
                in_quote = True
            q_text = re.sub(r"^>\s?", u"", stripped)
            out.append(u"<p>{0}</p>".format(_inline_md(q_text)))
            continue

        ul_match = re.match(r"^[-*+]\s+(.*)$", stripped)
        if ul_match:
            if not in_ul:
                in_ul, in_ol, in_quote = close_blocks()
                out.append(u"<ul>")
                in_ul = True
            item = ul_match.group(1)
            if item.startswith(u"[ ] "):
                item = u'<input type="checkbox" disabled> ' + _inline_md(item[4:])
            elif item.lower().startswith(u"[x] "):
                item = u'<input type="checkbox" checked disabled> ' + _inline_md(item[4:])
            else:
                item = _inline_md(item)
            out.append(u"<li>{0}</li>".format(item))
            continue

        ol_match = re.match(r"^\d+\.\s+(.*)$", stripped)
        if ol_match:
            if not in_ol:
                in_ul, in_ol, in_quote = close_blocks()
                out.append(u"<ol>")
                in_ol = True
            out.append(u"<li>{0}</li>".format(_inline_md(ol_match.group(1))))
            continue

        in_ul, in_ol, in_quote = close_blocks()
        out.append(u"<p>{0}</p>".format(_inline_md(stripped)))

    if in_code:
        out.append(u"<pre><code>{0}</code></pre>".format(_escape_html(u"\n".join(code_buf))))
    close_blocks()
    return u"\n".join(out)


class _DocParser(HTMLParser):
    def __init__(self):
        HTMLParser.__init__(self)
        self.in_title = False
        self.in_heading = False
        self.skip_depth = 0
        self.title_parts = []
        self.heading_parts = []
        self.text_parts = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "title":
            self.in_title = True
        elif t in ("h1", "h2", "h3"):
            self.in_heading = True
        elif t in ("script", "style", "nav", "noscript", "svg"):
            self.skip_depth += 1

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "title":
            self.in_title = False
        elif t in ("h1", "h2", "h3"):
            self.in_heading = False
        elif t in ("script", "style", "nav", "noscript", "svg") and self.skip_depth > 0:
            self.skip_depth -= 1

    def handle_data(self, data):
        if self.skip_depth > 0:
            return
        clean = u" ".join(data.split())
        if not clean:
            return
        if self.in_title:
            self.title_parts.append(clean)
        elif self.in_heading:
            self.heading_parts.append(clean)
        else:
            self.text_parts.append(clean)


def discover_doc_sources(base_dir):
    sources = {}
    if not os.path.isdir(base_dir):
        return sources
    for name in sorted(os.listdir(base_dir)):
        full = os.path.join(base_dir, name)
        if os.path.isdir(full):
            sources[name] = full
    if os.path.isfile(os.path.join(base_dir, "compiled_index.json")) or not sources:
        sources[os.path.basename(base_dir)] = base_dir
    return sources


# --- Multi-Session Spawner ---
_session_counter = 1

def spawn_new_viewer_session(mode=u"Live Preview", delay_sec=0.0):
    global _session_counter
    _session_counter += 1
    session_id = _session_counter
    panel_title = u"Edge Multi-Viewer #{0}".format(session_id)

    sub_cls = type(
        "UnifiedEdgeDockPanel_{0}".format(session_id),
        (UnifiedEdgeDockPanel,),
        {"PANEL_NAME": panel_title},
    )
    sub_cls.show_or_focus(delay_sec=delay_sec)

    def _apply_initial_mode():
        inst = sub_cls.get_instance()
        if inst:
            inst.set_mode(mode)

    debounce_on_main_thread("init_mode_" + str(session_id), _apply_initial_mode, delay_ms=100)


# --- Unified Panel (Creates Widgets Once in __init__) ---
class UnifiedEdgeDockPanel(NppDockablePanel):
    PANEL_NAME = u"Edge Multi-Viewer"
    DOCKING = "left"
    DEFAULT_SIZE = (600, 520)

    MODES = [u"Live Preview", u"Slideshow Deck", u"Offline Docs"]

    def __init__(self):
        super(UnifiedEdgeDockPanel, self).__init__()
        self._mode = u"Live Preview"
        self._live_typing = False
        self._dark_mode = False
        self._list_visible = True
        self._theater_mode = False
        self._fake_fullscreen = False
        self._debounce_key = "unified_edge_view_" + str(id(self))
        self.is_expanded = False

        # Offline Docs state
        self.base_docs_dir = resolve_docs_dir(local_fallback=npp_docs)
        self.doc_sources = discover_doc_sources(self.base_docs_dir)
        self.pages = []
        self.filtered = []
        self._history = []
        self._history_idx = -1
        self._current_doc_path = None
        self._load_generation = 0
        self._search_timer = wx.Timer(self)

        # Build all widgets once
        self.build_ui([
            self.hbox("toolbar", [
                self.widget("Choice", "modeChoice", choices=self.MODES, selected=0, onchange=self._on_mode_change),
                self.widget("Button", "btnAction", label=u"Refresh", size=(-1,24), onclick=lambda b: self.run_active_mode()),
                self.widget("Button", "btnPdf", label=u"Export PDF", size=(-1,24), onclick=lambda b: self.export_current_pdf()),
                self.widget("Button", "btnNew", label=u"+ Session", size=(-1,24), title=u"Start another browser session", onclick=lambda b: spawn_new_viewer_session(self._mode)),
                self.widget(
                    "Button",
                    "btnTheater",
                    label=u"\u26F6",
                    fontsize=12,
                    size=(32,24),
                    title=u"Panel Fullscreen (Hide toolbars - Esc to exit)",
                    onclick=lambda b: self.toggle_theater_mode(),
                ),
                self.widget(
                    "ToggleSwitch",
                    "chkLive",
                    checked=False,
                    on_text=u"LIVE",
                    off_text=u"OFF",
                    size=(56, 24),
                    title=u"Auto-follow active Notepad++ tab",
                    onchange=lambda val: self._on_toggle_live(val),
                ),

                self.widget("CheckBox", "chkDark", label=u"Dark", title=u"Toggle Dark Mode for Markdown, Code & Docs", checked=False, onchange=self._on_toggle_dark),
                self.widget("Label", "statusLbl", label=u"Ready", flex=1),
            ]),
            self.hbox("docsBar", [
                self.widget("Choice", "source_choice", choices=sorted(self.doc_sources.keys()), selected=0, onchange=lambda s: self._load_selected_source()),
                self.widget("Button", "btn_reindex", label=u"\u21bb", size=(-1,24), title=u"Rebuild search index", onclick=lambda b: self._on_reindex(None)),
                self.widget("Button", "btnToggleList", label=u"\u25b2 List", size=(-1,24), title=u"Show/Hide search results list", onclick=lambda b: self.toggle_docs_list()),
                self.widget("SearchBox", "search_ctrl", placeholder=u"Search docs (title, path, or content)...", flex=1, onkeyup=self._on_search_typed, onsubmit=self._execute_search),
            ]),
            self.widget(
                "VirtualList",
                "results_list",
                size=(-1, 135),
                onselect=self._on_doc_result_selected,
            ),
            self.hbox("navBar", [
                self.widget("Button", "btnBack", size=(-1,24), label=u"<", title=u"Back", onclick=lambda b: self._on_nav_back(None)),
                self.widget("Button", "btnFwd", size=(-1,24), label=u">", title=u"Forward", onclick=lambda b: self._on_nav_forward(None)),
                self.widget("TextBox", "urlBox", placeholder=u"file:///... or local path", flex=1, onsubmit=self._on_url_submit, abspath="", relpath=""),
            ]),
            self.widget("EdgeCastPanel", "browser", quality=90, flex=1),
        ])
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self.Bind(wx.EVT_TIMER, self._execute_search, self._search_timer)
        self.browser.set_link_callback(self._on_page_link_clicked)
        if hasattr(self.browser, "set_url_callback"):
            self.browser.set_url_callback(self._on_browser_url_changed)
        editor.callback(self._on_buffer_modified, [SCINTILLANOTIFICATION.MODIFIED])
        notepad.callback(self._on_file_event, [NOTIFICATION.FILESAVED, NOTIFICATION.BUFFERACTIVATED])
        # Set initial visibility for the default mode
        self._sync_toolbar_for_mode()
    def on_panel_shown(self):
        self.Layout()
        self.browser.start_browser()
        self.run_active_mode()
    def on_panel_hidden(self):
        self._search_timer.Stop()
        self.browser.shutdown_browser()
    def on_notepad_destroy(self):
        # Runs during NOTIFICATION.BEFORESHUTDOWN before Notepad++ saves config.xml
        if getattr(self, "_search_timer", None):
            try:
                self._search_timer.Stop()
            except Exception:
                pass
        if getattr(self, "is_expanded", False):
            self.restore_dock_size()
        try:
            editor.clearCallbacks(self._on_buffer_modified)
            notepad.clearCallbacks(self._on_file_event)
        except Exception:
            pass
        if getattr(self, "browser", None):
            self.browser.shutdown_browser()
    def set_mode(self, mode_name):
        if mode_name in self.MODES:
            self._mode = mode_name
            self.modeChoice.SetSelection(self.MODES.index(mode_name))
            self._sync_toolbar_for_mode()
            self.run_active_mode()
    def _on_mode_change(self, selected_mode):
        self._mode = selected_mode
        self._sync_toolbar_for_mode()
        self.run_active_mode()
    def _sync_toolbar_for_mode(self):
        is_docs = (self._mode == u"Offline Docs")
        sizer = self.GetSizer()
        if self._mode == u"Live Preview":
            self.btnAction.SetLabel(u"Refresh")
            _set_tooltip(self.btnAction, u"Refresh preview")
            self.chkLive.Show()
        elif self._mode == u"Slideshow Deck":
            self.btnAction.SetLabel(u"Build Deck")
            _set_tooltip(self.btnAction, u"Build slides.json and reload presentation.html")
            self.chkLive.Hide()
        else:
            self.btnAction.SetLabel(u"Docs Home")
            _set_tooltip(self.btnAction, u"Return to Offline Docs home")
            self.chkLive.Hide()
        sizer.Show(self.docsBar, is_docs and not self._theater_mode, recursive=True)
        sizer.Show(self.results_list, is_docs and self._list_visible and not self._theater_mode, recursive=True)
        if is_docs and not self.pages and self.source_choice.GetCount() > 0:
            self._load_selected_source()
        self.Layout()
    def _on_toggle_dark(self, is_checked):
        self._dark_mode = bool(is_checked)
        if hasattr(self.browser, "set_dark_mode"):
            self.browser.set_dark_mode(self._dark_mode)
        if self._mode == u"Live Preview":
            self.run_active_mode()
    def _on_toggle_live(self, is_checked):
        self._live_typing = bool(is_checked)
        if self._live_typing and self._mode == u"Live Preview":
            self.run_active_mode()
    def _on_buffer_modified(self, args):
        if not self.IsShown() or not self.chkLive.GetValue():
            return
        if self._mode not in (u"Live Preview", u"Slideshow Deck"):
            return
        # Marshal onto main UI thread before starting any wx.Timer or touching widgets
        wx.CallAfter(self._schedule_live_refresh)

    def _schedule_live_refresh(self):
        if not self or not self.IsShown():
            return
        if hasattr(self, "_live_timer"):
            self._live_timer.StartOnce(250)
        else:
            self.run_active_mode()
    def _on_file_event(self, args):
        if not self.IsShown():
            return
        wx.CallAfter(self._handle_file_event_on_main, args)

    def _handle_file_event_on_main(self, args):
        if not self or not self.IsShown():
            return
        code = args.get("code")
        if code == NOTIFICATION.FILESAVED and self._mode in (u"Live Preview", u"Slideshow Deck"):
            self.run_active_mode()
        elif code == NOTIFICATION.BUFFERACTIVATED and self.chkLive.GetValue() and self._mode in (u"Live Preview", u"Slideshow Deck"):
            self.run_active_mode()
    def toggle_docs_list(self, force_state=None):
        self._list_visible = (not self._list_visible) if force_state is None else bool(force_state)
        self.btnToggleList.SetLabel(u"\u25b2 List" if self._list_visible else u"\u25bc List")
        if self._mode == u"Offline Docs" and not self._theater_mode:
            self.GetSizer().Show(self.results_list, self._list_visible, recursive=True)
            self.Layout()
    def toggle_theater_mode(self, force_state=None):
        self._theater_mode = (not self._theater_mode) if force_state is None else bool(force_state)
        sizer = self.GetSizer()
        show_bars = not self._theater_mode
        is_docs = (self._mode == u"Offline Docs")
        sizer.Show(self.toolbar, show_bars, recursive=True)
        sizer.Show(self.navBar, show_bars, recursive=True)
        sizer.Show(self.docsBar, show_bars and is_docs, recursive=True)
        sizer.Show(self.results_list, show_bars and is_docs and self._list_visible, recursive=True)
        self.Layout()
        self.browser.SetFocus()
    def _on_char_hook(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE and self._theater_mode:
            self.toggle_theater_mode(False)
            return
        event.Skip()
    def run_active_mode(self):
        if not self.IsShown():
            return
        if self._mode == u"Live Preview":
            self._render_live_preview()
        elif self._mode == u"Slideshow Deck":
            self._render_slideshow_deck()
        elif self._mode == u"Offline Docs":
            self._render_offline_docs()
    # --- Mode 1: Multi-Format Live Preview ---
    def _render_live_preview(self):
        cur_file = notepad.getCurrentFilename() or u""
        ext = os.path.splitext(cur_file)[1].lower()
        is_saved = os.path.isfile(cur_file) and not editor.getModify()
        if is_saved and ext in (".html", ".htm", ".svg", ".pdf", ".xml", ".txt", ".json"):
            self.statusLbl.SetLabel(os.path.basename(cur_file))
            self.browser.load_url("file:///" + cur_file.replace("\\", "/"))
            return
        text = editor.getText()
        if isinstance(text, bytes):
            text = text.decode("utf-8", "replace")
        base_tag = u""
        if os.path.isfile(cur_file):
            folder = os.path.dirname(cur_file).replace("\\", "/")
            base_tag = u'<base href="file:///{0}/">'.format(folder)
        if ext in (".html", ".htm", ".svg"):
            html = base_tag + text
        elif ext in (".md", ".markdown", ".mkd"):
            if self._dark_mode:
                css = (
                u"body{font-family:Segoe UI,sans-serif;max-width:820px;margin:0 auto;padding:20px;line-height:1.6;"
                u"background:#0d1117;color:#c9d1d9}"
                u"h1,h2{border-bottom:1px solid #30363d;padding-bottom:0.3em;color:#f0f6fc}"
                u"h3,h4{color:#f0f6fc}"
                u"pre{background:#161b22;padding:12px;border-radius:6px;border:1px solid #30363d;overflow-x:auto}"
                u"code{font-family:Consolas,monospace;background:#161b22;color:#79c0ff;padding:2px 5px;border-radius:4px}"
                u"pre code{color:#c9d1d9;background:none;padding:0}"
                u"blockquote{border-left:3px solid #30363d;padding-left:12px;color:#8b949e}"
                u"a{color:#58a6ff}hr{border:0;border-top:1px solid #30363d}"
                )
            else:
                css = (
                u"body{font-family:Segoe UI,sans-serif;max-width:820px;margin:0 auto;padding:20px;line-height:1.6;"
                u"background:#ffffff;color:#1f2328}"
                u"h1,h2{border-bottom:1px solid #d0d7de;padding-bottom:0.3em}"
                u"pre{background:#f6f8fa;padding:12px;border-radius:6px;border:1px solid #d0d7de;overflow-x:auto}"
                u"code{font-family:Consolas,monospace;background:#f0f2f4;padding:2px 4px;border-radius:4px}"
                u"pre code{background:none;padding:0}"
                u"blockquote{border-left:3px solid #d0d7de;padding-left:12px;color:#57606a}"
                u"a{color:#0969da}hr{border:0;border-top:1px solid #d0d7de}"
                )
            html = u"<!DOCTYPE html><html><head><meta charset='utf-8'>{0}<style>{1}</style></head><body>{2}</body></html>".format(
                base_tag, css, render_markdown_to_html(text)
            )
        else:
            safe_payload = json.dumps(text).replace(u"</", u"<\\/")
            if self._dark_mode:
                css = u"body{margin:14px;background:#0d1117}pre{font-family:Consolas,monospace;font-size:13px;white-space:pre-wrap;background:#161b22;color:#c9d1d9;padding:12px;border-radius:6px;border:1px solid #30363d}"
            else:
                css = u"body{margin:14px;background:#ffffff}pre{font-family:Consolas,monospace;font-size:13px;white-space:pre-wrap;background:#f6f8fa;color:#1f2328;padding:12px;border-radius:6px;border:1px solid #d0d7de}"
            html = u"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{0}</style></head><body><pre id='c'></pre><script>document.getElementById('c').textContent={1};</script></body></html>".format(
                css, safe_payload
            )
        self.statusLbl.SetLabel((os.path.basename(cur_file) or u"Unsaved") + (u" (live)" if self._live_typing else u""))
        self.browser.load_html(html)
    # --- Mode 2: Slideshow Deck Builder & Preview (Non-Blocking) ---
    def _render_slideshow_deck(self):
        cur_file = notepad.getCurrentFilename() or u""
        if not os.path.isfile(cur_file):
            self.statusLbl.SetLabel(u"Open slides.json or presentation.html")
            return
        folder = os.path.dirname(cur_file)
        manifest = os.path.join(folder, "slides.json")
        out_html = os.path.join(folder, "presentation.html")
        if os.path.isfile(manifest):
            self.statusLbl.SetLabel(u"Building: " + os.path.basename(folder) + u"...")
            def _build_worker():
                creationflags = 0x08000000 if os.name == "nt" else 0
                hits = [os.path.join(p, "html-slideshow.exe") for p in os.environ.get("PATH", "").split(os.pathsep) if os.path.isfile(os.path.join(p, "html-slideshow.exe"))]
                cmd = [hits[0], folder] if hits else ["python", "-m", "html_slideshow_builder", folder]
                subprocess.call(cmd, creationflags=creationflags)
                wx.CallAfter(self._on_slide_build_done, folder, out_html, cur_file)
            t = threading.Thread(target=_build_worker)
            t.daemon = True
            t.start()
        else:
            self._on_slide_build_done(folder, out_html, cur_file)

    def _on_slide_build_done(self, folder, out_html, cur_file):
        if not self or not self.IsShown() or self._mode != u"Slideshow Deck":
            return
        target = out_html if os.path.isfile(out_html) else (cur_file if cur_file.lower().endswith(".html") else None)
        if target:
            self.statusLbl.SetLabel(u"Slides: " + os.path.basename(target))
            self.browser.load_url("file:///" + target.replace("\\", "/"))
    # --- Mode 3: Offline Docs Viewer ---
    def _render_offline_docs(self):
        if self._current_doc_path and os.path.isfile(self._current_doc_path):
            self._open_doc_file(self._current_doc_path, push_history=False)
        else:
            self.statusLbl.SetLabel(u"Offline Docs")
            self.browser.load_html(
                u""
                u"Offline Docs Viewer"
                u"Type in the search box above or select a page from the list."
                u""
            )
    def _get_active_source_dir(self):
        idx = self.source_choice.GetSelection()
        if idx == wx.NOT_FOUND:
            return self.base_docs_dir
        return self.doc_sources.get(self.source_choice.GetString(idx), self.base_docs_dir)
    def _on_reindex(self, event):
        root_dir = self._get_active_source_dir()
        idx_file = os.path.join(root_dir, "compiled_index.json")
        if os.path.isfile(idx_file):
            try:
                os.remove(idx_file)
            except Exception:
                pass
        self._load_selected_source()
    def _load_selected_source(self):
        self._load_generation += 1
        gen = self._load_generation
        root_dir = self._get_active_source_dir()
        idx_file = os.path.join(root_dir, "compiled_index.json")

        self.pages = []
        self.filtered = []

        if os.path.isfile(idx_file):
            self.results_list.set_status(u"Loading index...")
            t = threading.Thread(target=self._read_json_bg, args=(gen, root_dir, idx_file))
            t.daemon = True
            t.start()
        elif os.path.isdir(root_dir):
            self.results_list.set_status(u"Indexing HTML docs in background...")
            t = threading.Thread(target=self._build_index_bg, args=(gen, root_dir))
            t.daemon = True
            t.start()
            
    def _on_doc_result_selected(self, event):
        idx = event.GetIndex() if hasattr(event, "GetIndex") else event
        item = idx if isinstance(idx, dict) else self.results_list.get_item(int(idx))
        if isinstance(item, dict):
            target = item.get("fullPath") or item.get("path") or u""
            if target:
                self._open_doc_file(target, push_history=True)

    def _read_json_bg(self, gen, root_dir, idx_file):
        try:
            with open(idx_file, "rb") as f:
                pages = json.loads(f.read().decode("utf-8"))
            for p in pages:
                p["_t_low"] = p.get("title", u"").lower()
        except Exception as exc:
            safe_call(self._on_index_error, gen, _to_unicode(exc))
            return
        safe_call(self._on_index_loaded, gen, root_dir, pages)
    def _on_index_error(self, gen, err_msg):
        if gen == self._load_generation:
            self.results_list.set_status(u"Failed to load index: " + err_msg)
    def _on_index_loaded(self, gen, root_dir, pages):
        if gen != self._load_generation or self._get_active_source_dir() != root_dir:
            return
        self.pages = pages
        self._execute_search(None)
    def _build_index_bg(self, gen, root_dir):
        pages = []
        count = 0
        skip_dirs = {".git", "node_modules", "__pycache__"}

        for dirpath, dirnames, filenames in os.walk(root_dir):
            if gen != self._load_generation:
                return
            dirnames[:] = [d for d in dirnames if d.lower() not in skip_dirs]
            for fn in filenames:
                fn_low = fn.lower()
                if fn_low.endswith((".html", ".htm")):
                    full = os.path.join(dirpath, fn)
                    try:
                        with open(full, "rb") as f:
                            raw_u = f.read(8192).decode("utf-8", "ignore")
                        title, headings, snippet = _fast_extract_html(raw_u, _to_unicode(fn))
                        rel = _to_unicode(os.path.relpath(full, root_dir))
                        pages.append({
                            "title": title,
                            "relPath": rel,
                            "fullPath": _to_unicode(full),
                            "searchText": (title + u" " + rel + u" " + headings + u" " + snippet).lower(),
                        })
                        count += 1
                        if count % 500 == 0:
                            safe_call(self._update_build_progress, gen, count)
                    except Exception:
                        pass

        pages.sort(key=lambda x: x["title"].lower())
        try:
            out_bytes = json.dumps(pages, ensure_ascii=False).encode("utf-8")
            with open(os.path.join(root_dir, "compiled_index.json"), "wb") as f:
                f.write(out_bytes)
        except Exception:
            pass

        for p in pages:
            p["_t_low"] = p.get("title", u"").lower()
        safe_call(self._on_index_loaded, gen, root_dir, pages)
    def _update_build_progress(self, gen, count):
        if gen == self._load_generation:
            self.results_list.set_status(u"Indexed {0} pages so far...".format(count))
    def _on_search_typed(self, val):
        self._search_timer.StartOnce(150)
    def _execute_search(self, event):
        q = self.search_ctrl.GetValue().strip().lower()
        if not q:
            self.filtered = self.pages
        else:
            terms = q.split()
            title_hits = []
            body_hits = []
            for p in self.pages:
                st = p.get("searchText", u"")
                if all(t in st for t in terms):
                    tl = p.get("_t_low", u"")
                    if all(t in tl for t in terms):
                        title_hits.append(p)
                    else:
                        body_hits.append(p)
            self.filtered = title_hits + body_hits
        if not self.filtered and self.pages:
            self.results_list.set_status(u"No matching pages found.")
        else:
            self.results_list.set_items(self.filtered)
    def _open_doc_file(self, full_path, push_history=True):
        if not os.path.isfile(full_path):
            return
        if push_history:
            self._history = self._history[:self._history_idx + 1]
            self._history.append(full_path)
            self._history_idx = len(self._history) - 1
        self._current_doc_path = full_path
        root_dir = self._get_active_source_dir()
        self.statusLbl.SetLabel(os.path.relpath(full_path, root_dir))
        abs_path = os.path.abspath(full_path)
        if sys.version_info[0] < 3 and isinstance(abs_path, unicode):
            abs_path = abs_path.encode("utf-8")
        file_url = "file:///" + pathname2url(abs_path).lstrip("/")
        self.urlBox.SetValue(file_url)
        self.browser.load_url(file_url)
    def _on_select_page(self, event):
        idx = event.GetIndex()
        item = self.results_list.get_item(idx)
        if item:
            self._open_doc_file(item.get("fullPath", u""), push_history=True)
    def _on_page_link_clicked(self, href):
        clean = href.split("#")[0].split("?")[0]
        if not clean:
            return
        root_dir = self._get_active_source_dir()
        cur_dir = os.path.dirname(self._current_doc_path or root_dir)
        target = (
            os.path.join(root_dir, clean.lstrip("/").replace("/", os.sep))
            if clean.startswith("/")
            else os.path.normpath(os.path.join(cur_dir, clean.replace("/", os.sep)))
        )
        if os.path.isdir(target):
            target = os.path.join(target, "index.html")
        elif not os.path.isfile(target) and os.path.isfile(target + ".html"):
            target += ".html"
        if os.path.isfile(target):
            self._open_doc_file(target, push_history=True)
    # --- Navigation & URL Bar ---
    def _on_nav_back(self, event):
        if self._mode == u"Offline Docs" and self._history_idx > 0:
            self._history_idx -= 1
            self._open_doc_file(self._history[self._history_idx], push_history=False)
        elif hasattr(self.browser, "go_back"):
            self.browser.go_back()
    def _on_nav_forward(self, event):
        if self._mode == u"Offline Docs" and self._history_idx + 1 < len(self._history):
            self._history_idx += 1
            self._open_doc_file(self._history[self._history_idx], push_history=False)
        elif hasattr(self.browser, "go_forward"):
            self.browser.go_forward()
    def _on_browser_url_changed(self, url):
        if url.startswith("data:text/html"):
            cur = notepad.getCurrentFilename() or u"Unsaved Buffer"
            self.urlBox.SetValue(u"memory://" + os.path.basename(cur))
        else:
            self.urlBox.SetValue(url)
    def _on_url_submit(self, raw_val):
        val = (raw_val or u"").strip()
        if not val or val.startswith("memory://"):
            return
        if os.path.exists(val):
            val = "file:///" + val.replace("\\", "/")
        if val.lower().startswith("file:///"):
            self.browser.load_url(val)
    def export_current_pdf(self):
        cur_file = notepad.getCurrentFilename() or u""
        default_dir = os.path.dirname(cur_file) if os.path.isfile(cur_file) else os.path.expanduser("~")
        base_name = os.path.splitext(os.path.basename(cur_file))[0] if os.path.isfile(cur_file) else u"preview"
        dlg = wx.FileDialog(
            self,
            message=u"Export Current View as PDF",
            defaultDir=default_dir,
            defaultFile=base_name + u".pdf",
            wildcard=u"PDF files (.pdf)|.pdf",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        if dlg.ShowModal() == wx.ID_OK:
            pdf_path = dlg.GetPath()
            landscape = (self._mode == u"Slideshow Deck")
            ok = self.browser.export_pdf(pdf_path, landscape=landscape)
            self.statusLbl.SetLabel(u"Exported: " + os.path.basename(pdf_path) if ok else u"PDF export failed")
        dlg.Destroy()