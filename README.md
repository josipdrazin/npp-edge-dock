# npp-edge-viewer

A native dockable Chromium workspace inside **Notepad++** powered by PythonScript, `wxPython`, and the Chrome DevTools Protocol (CDP)—combining **Live Browser Preview**, an **Offline HTML Documentation Viewer**, and a **Live Slideshow Builder** in a single panel.

![Preview Screenshot](preview.png)

## Features

### 1. Live Browser Preview
* **Real-Time Rendering:** Live-on-type preview for HTML, SVG, Markdown, and source files.
* **Theme Toggle:** One-click switch between Light and Dark themes.
* **Interactive Viewport:** Full mouse scrolling, scrollbar dragging, text selection, keyboard input, and native local `<audio>` / `<video>` playback.
* **PDF Export:** Save any previewed page directly to a clean PDF via headless Chromium.

### 2. Offline HTML Documentation Viewer
* **Fast Local Search:** `O(1)` virtual list (`wx.LC_VIRTUAL`) and background indexer capable of filtering 40,000+ local HTML reference pages (such as MDN Web Docs) with zero UI lag.
* **In-Doc Navigation:** Click relative documentation links with full Back/Forward history and collapsible search results.
* **Offline Sandboxing:** Blocks external `http://` / `https://` requests while permitting local `file:///` stylesheets, fonts, and assets.

### 3. Live Slideshow Deck Builder
* **Save-to-Build Workflow:** Edit `slides.json` in Notepad++ and press `Ctrl+S` to automatically compile and reload `presentation.html` (via [`html-slideshow-builder`](https://github.com)).
* **Animations & Media:** Supports CSS keyframe animations, step-by-step bullet reveals, filmstrip galleries, ambient particle effects, and Web Audio synthesis.
* **Handout Export:** One-click landscape PDF export for presentations.
* **More info on [html-slideshow-builder](https://github.com/josipdrazin/html-slideshow-builder)

### Workspace Controls
* **Multi-Session (`+ Session`):** Spawn multiple independent browser tabs/panels side by side.
* **Theater Mode (`[ ]`):** Hide all toolbars for distraction-free viewing (`Esc` to exit).
* **Multi-Browser Engine Support:** Automatically detects and drives Microsoft Edge, Google Chrome, Opera, or Brave with isolated temporary profiles.

---

## Requirements

* **Notepad++** (64-bit recommended)
* **PythonScript** plugin for Notepad++ (with `wxPython` bundled/installed)
* Any Chromium-based browser installed on Windows (**Microsoft Edge**, **Google Chrome**, **Opera**, or **Brave**)
* *(Optional)* [`html-slideshow-builder`](https://github.com) for **Slideshow Deck** compilation

---

## Installation & Usage

1. Copy the `npp_edge_dock` folder into your Notepad++ PythonScript scripts directory:
   ```text
   <Notepad++>\plugins\Config\PythonScript\scripts\npp_edge_dock\
   ```
2. *(Optional)* Place offline HTML documentation folders (e.g., extracted MDN docs) inside:
   ```text
   <Notepad++>\plugins\Config\PythonScript\docs\
   ```
3. Create a small launcher script in `<Notepad++>\plugins\Config\PythonScript\scripts\` (or add to `startup.py`) calling any of the entry points:
   ```python
   import npp_edge_dock

   # Open directly into your preferred mode:
   npp_edge_dock._open_in_mode("")      # run in default 'Live Preview' mode
   # npp_edge_dock.show_live_preview()  # Live HTML / Markdown Preview
   # npp_edge_dock.show_docs_viewer()   # Offline HTML Documentation Viewer
   # npp_edge_dock.show_slide_preview() # Live Slideshow Deck Builder
   ```
4. Run your launcher script from **Plugins → PythonScript → Scripts** (or assign it to a toolbar button / keyboard shortcut in **Plugins → PythonScript → Configuration**).

---

## Architecture

| Module | Responsibility |
| :--- | :--- |
| `win32_dock.py` | Native Win32 dockable window registration (`NPPM_DMMREGASDCKDLG`), main-thread dispatcher, and declarative `UI_REGISTRY` |
| `cdp_client.py` | Zero-dependency WebSocket client and headless Chromium launcher over CDP |
| `edge_browser.py` | Frame-dropping JPEG screencast buffer and 1:1 mouse/keyboard event forwarding |
| `unified_viewer.py` | Unified 3-mode UI (`Live Preview`, `Offline Docs`, `Slideshow Deck`), background doc indexer, and PDF exporter |

## License

MIT
