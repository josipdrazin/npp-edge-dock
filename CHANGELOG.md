## [Unreleased]
### Added
- **Standalone Offline Docs Mode (No Notepad++ Required):** Added `standalone_viewer.py` with drag-and-drop / `Ctrl+O` file preview and command-line documentation indexing.
- **Sublime Text 4 support (`sublime_bridge.py`, `sublime_host_314.py`):**
  - Added an owned floating tool window mode (`GWLP_HWNDPARENT` bound to Sublime's `window.hwnd()`) with no separate taskbar icon and automatic minimize/restore syncing.
  - Added Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) lifecycle management to guarantee `pythonw.exe` and all `msedge.exe` processes terminate cleanly on toggle-off or Sublime exit.
  - Added debounced (`180ms`) live-preview buffer synchronization and Per-Monitor DPI awareness (`SetProcessDpiAwareness(2)`).
