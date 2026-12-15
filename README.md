# AI Right Click

A lightweight, context-aware Windows desktop assistant triggered by a **Long Right-Click** (hold the right mouse button for ~420 ms) or **`Ctrl+Alt+Space`** on *any* window—terminals, browsers, IDEs, File Explorer, or desktop apps.

Built with pure Python, Win32 hooks, and a monochrome dark UI inspired by Antigravity.

---

## Screenshots

| Context Menu (`Long Right-Click`) | Error Fix & One-Click Apply | Multi-Turn Follow-Up Chat |
|---|---|---|
| ![Context Menu](docs/context-menu.png) | ![Result Popup](docs/result-popup.png) | ![Follow-Up Chat](docs/followup-chat.png) |

---

## Features

### 1. Non-Intrusive Global Triggers
* **Long Right-Click (`WH_MOUSE_LL`):** Hold the right mouse button (~420 ms without dragging) to open the AI context menu cleanly while suppressing the native menu.
* **Normal Right-Click Preserved:** Short right-clicks and right-click drags replay normally so standard Windows menus work everywhere unchanged.
* **Backup Hotkey & Keyboard Shortcuts:** Press **`Ctrl+Alt+Space`** anywhere to trigger at the cursor, press **`1`–`4`** to pick a menu option, or press **`ESC`** to close.

### 2. Smart Context & Error Detection
* **Works on Any Window:** Detects the window under your cursor (`terminal`, `browser`, `editor`, or `desktop`) and captures a DPI-aware cropped screenshot.
* **Terminal-Safe Selection Copy:** Uses `Ctrl+Insert` first (never sends `SIGINT` to running terminal processes), falls back to `Ctrl+C` only on non-terminal GUI apps, and restores your previous clipboard contents.
* **Automatic Context Classification:**
  * **Error Detected** (`0x...`, `Traceback`, `HTTP 4xx/5xx`, `ERR_*`, etc.): Prioritizes *Find Solution for Error*, *Explain This Error*, *Explain Full Window*, and *Ask Custom Question...*
  * **Code / CLI Selected:** Offers *Explain Code / Command*, *Find Bugs or Fix*, *Explain Full Window*, and *Ask Custom Question...*
  * **Text Selected:** Offers *Explain Selection*, *Summarize / Key Points*, *Check for Issues / Fixes*, and *Ask Custom Question...*
  * **No Selection (Full Window):** Offers *Explain This Window*, *Find Errors / What's Wrong?*, *Suggest Next Steps*, and *Ask About This Screen...*
* **Inline Quick Prompt:** Type directly into `"Ask AI anything about this..."` (`Ask ↵`) at the bottom of the menu.

### 3. Hybrid AI Backends
* **`auto` (Hybrid):** Uses local **Ollama** (e.g., `qwen2.5-coder:7b`) for selected text/errors and **Gemini (`gemini-3.5-flash-lite`)** / **OpenAI-compatible Vision** (or an Ollama vision model) when inspecting a full window without selected text.
* **Runtime Switcher:** Switch backends (`Auto`, `Ollama`, `Gemini`, `OpenAI`) anytime from the system tray icon or `--backend`.
* **Automatic Fix Extraction:** Automatically extracts command/code snippets into the copyable **FIX / SNIPPET** card even if the model leaves structured fields blank.

### 4. One-Click Copy, Paste & Auto-Run Fixes + Follow-Up Chat
* **Copy Everything or Just the Fix:** Dedicated **FIX / SNIPPET** block with 1-click **Copy**, plus **Copy All**.
* **⚡ Paste Fix (Auto-Enter):** Focuses your target terminal or app, pastes the fix via `Ctrl+V`, and presses **`Enter`** automatically—plus an inline confirmation preview for launching separate PowerShell commands or opening URLs (with non-`http(s)` URL schemes blocked).
* **Multi-Turn Follow-Up Chatbox:** Continue the conversation right inside the popup (`"Ask a follow-up..."` → `Send ↵`). Your follow-up prompts render in right-aligned rounded dark bubbles while preserving conversation context and updating the fix snippet in place.

### 5. Sleek Monochrome Dark UI
* **Windows 11 Native Aesthetics:** Near-black `#0a0a0c` / `#16161a` / `#27272a` monochrome palette, rounded outer window corners (`CreateRoundRectRgn` + DWM), 2× supersampled anti-aliased inner cards and pill buttons, smooth cubic ease-out slide/fade animations, pulsing shimmer loader, draggable header, bottom-right resize grip, and an auto-hiding **`SlimScrollbar`**.

### 6. Silent Background Mode & Windows Startup
* **No Console Window (`pythonw.exe`):** Launch silently via `python main.py --silent`, `pythonw main.py`, or by double-clicking `main.pyw`.
* **System Tray Controls:** Pause/resume the hook, switch AI backends, **Relaunch Silently (No Console)**, and toggle **Run at Windows Startup** (creates/removes `AI Right Click.lnk` in your Windows Startup folder).

---

## Setup

1. **Install dependencies** (Python 3.10+ on Windows 10/11):
   ```powershell
   pip install -r requirements.txt
   ```
2. **Configure API keys (optional):**
   * Local **Ollama** works out-of-the-box for selected errors, code, and text.
   * For **Explain This Window** (and Vision analysis), copy `.env.example` to `.env` and add `GEMINI_API_KEY` or `OPENAI_API_KEY`:
     ```powershell
     Copy-Item .env.example .env
     ```

---

## Usage

```powershell
# Standard run (with terminal output)
python main.py

# Silent background run (no console window, sits in system tray)
python main.py --silent
```

### CLI Flags
* `--backend {auto,ollama,gemini,openai}` — Override the default AI backend
* `--hold-ms <ms>` — Set long right-click hold threshold (default `420`)
* `--silent` — Launch detached via `pythonw.exe` with no console window
* `--install-startup` / `--remove-startup` — Register or remove the Windows Startup shortcut

---

## Tests

```powershell
python -m unittest discover -s tests -v
```
