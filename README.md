# npp-edge-dock

[![Python 2.7 | 3.x](https://img.shields.io/badge/Python-2.7%20%7C%203.x-3776AB?logo=python&logoColor=white)](https://python.org)
[![Platform Windows](https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows&logoColor=white)](#requirements)
[![Editors Notepad++ | Sublime Text 4](https://img.shields.io/badge/Editors-Notepad%2B%2B%20%7C%20Sublime%20Text%204-90E59A)](#installation--usage)
[![Protocol CDP](https://img.shields.io/badge/Protocol-CDP-4285F4?logo=googlechrome&logoColor=white)](#architecture)
[![License MIT](https://img.shields.io/badge/License-MIT-green)](#license)

**A zero-dependency Chromium workspace for Notepad++ and Sublime Text 4—built with `wxPython`, Win32 APIs, and the Chrome DevTools Protocol (CDP).**

Embed a full hardware-accelerated Chromium engine directly inside **Notepad++** (native Win32 docking), alongside **Sublime Text 4** (owned floating tool window with automatic process cleanup), or as a **standalone desktop app**—with zero Electron overhead, zero WebView2 SDK requirements, and complete offline sandboxing.

![Offline Documentation Viewer](preview_offline_documentation_viewer.png)
![Theater Mode](preview_theater_mode.png)

---
[![
Editing markdown with live preview in npp_edge_dock tool - Notepad++ plugin](https://img.youtube.com/vi/07qsSvcXoCw/maxresdefault.jpg)](https://youtu.be/07qsSvcXoCw)
---

## Architecture

| Module | Responsibility |
| :--- | :--- |
| `helpers.py` | Pure-Python string, encoding, and editor utility helpers |
| `npp_wx.py` | Win32 main-thread message pump, thread-safe `wx` timer/UI dispatchers, and native tooltip helpers |
| `win32_dock.py` | Native Win32 dockable window registration (`NPPM_DMMREGASDCKDLG`), declarative `UI_REGISTRY`, and custom toggle controls |
| `cdp_client.py` | Zero-dependency WebSocket client and headless Chromium launcher over CDP |
| `edge_browser.py` | Frame-dropping JPEG screencast buffer and 1:1 mouse/keyboard event forwarding |
| `unified_viewer.py` | Unified 3-mode UI (`Live Preview`, `Offline Docs`, `Slideshow Deck`), background doc indexer, and PDF exporter |
| `npp_edge_dock_launcher.py` | Entry-point script for Notepad++ PythonScript menu / toolbar binding |
| `standalone_viewer.py` | Standalone desktop Offline Docs & file preview launcher (no editor required) |
| `sublime_host_314.py` | Out-of-process Python 3.14 `wxPython` & CDP host for Sublime Text 4 |
| `sublime_bridge.py` | Sublime Text 4 plugin bridge with debounced TCP buffer sync and Win32 Job Object process cleanup |

---

## Requirements

* **Notepad++** (x64)
* **PythonScript** plugin (installed via Notepad++ *Plugins Admin*)
* **wxPython** (installed in PythonScript's Python environment)  
  For PythonScript with python 3.x bundled:
    ```cmd
    pip install --target "C:\path\to\Notepad++\plugins\PythonScript\lib\site-packages" --only-binary=:all: --platform win_amd64 wxPython
    ```  
  For PythonScript with python 2.7 bundled:
    ```cmd
    pip install --target "C:\path\to\Notepad++\plugins\PythonScript\lib\site-packages" --only-binary=:all: --platform win_amd64 --python-version 27 --abi cp27m "wxPython<4.1"
    ```

---

## Installation

1. Copy the plugin files into your Notepad++ `PythonScript\scripts\` directory:  
    
    
    ```text
    plugins\Config\PythonScript\scripts\
    ├── npp_edge_dock_launcher.py
    └── npp_edge_dock\
        ├── core\
        │   ├── __init__.py
        │   ├── cdp_client.py
        │   ├── edge_browser.py
        │   ├── helpers.py
        │   ├── npp_wx.py
        │   ├── unified_viewer.py
        │   └── win32_dock.py
        ├── notepadpp\
        │   ├── install.bat
        │   └── npp_edge_dock_launcher.py
        ├── standalone\
        │   └── standalone_viewer.py
        └── sublime\
            ├── sublime_host_314.py
            └── EdgeMultiViewer\
                ├── EdgeMultiViewer.sublime-commands
                └── sublime_bridge.py
    ```    

2. Copy `npp_edge_dock_launcher.py` from `npp_edge_dock\notepadpp\` to `plugins\Config\PythonScript\scripts\` and use it to launch EdgeMultiViewer from Notepad++ Plugins menu: `Plugins / PythonScript / Scripts / npp_edge_dock_launcher.py`.
---


## Standalone Offline Docs Mode (No Notepad++ Required)

You can also run the **Offline HTML Documentation Viewer** as a standalone desktop app (useful as a fast, lightweight local alternative to Zeal or DevDocs) using any Python 3 installation with `wxPython`:

```cmd
pip install wxPython
pythonw npp_edge_dock\standalone\standalone_viewer.py "C:\path\to\your\html-documentations"
```

* Launching with no arguments opens `Offline Docs` mode using your configured `docs\` directory.
* Passing a folder path on the command line automatically indexes and loads that documentation set.
* Drag-and-drop any `.html`, `.svg`, `.md`, or `.pdf` file onto the window (or press `Ctrl+O`) for standalone live preview with automatic reload on external save.

---

## Sublime Text 4 Integration (Floating Tool Window)

In addition to native docking inside Notepad++, the viewer runs alongside **Sublime Text 4** on Windows as an owned floating tool window (`GWLP_HWNDPARENT`), streaming live buffer updates over a local TCP bridge while executing `wxPython` and headless Chromium in an external Python 3.14 host.

### If you are interested in how it looks like in Sublime Text, follow these steps:
1. Place `sublime_bridge.py` (and `EdgeMultiViewer.sublime-commands`) in `Packages/EdgeMultiViewer/` (`Preferences → Browse Packages...`).
2. Verify `PYTHON314_EXE` and `HOST_SCRIPT` in `sublime_bridge.py` point to your `pythonw.exe` (Python 3.14 with `wxPython`) and `sublime_host_314.py`.
3. Open or close the viewer via the Command Palette (`Edge Multi-Viewer: Toggle Floating Window`) or in the Sublime console:
   ```python
   window.run_command("toggle_edge_multi_viewer")
   ```

## License

MIT
