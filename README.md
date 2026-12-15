# AI Right Click

A lightweight Windows background assistant triggered by a **Long Right-Click** (hold the right mouse button for ~420 ms) or **`Ctrl+Alt+Space`** on *any* window—browser, terminal, IDE, or desktop app.

- **Normal short right-click** works unchanged everywhere.
- **Error detection:** Select an error code, stack trace, or terminal failure and long-right-click to get **"Find Solution for Error"** + copyable fix + previewed **"Apply Fix"**.
- **Whole-window explanation:** Long-right-click anywhere with nothing selected to get **"Explain This Window"**, **"Find Errors / What's Wrong?"**, or **"Suggest Next Steps"**.
- **Hybrid AI:** Uses **local Ollama** (e.g. `qwen2.5-coder:7b`) for selected text/errors and **Gemini (`gemini-3.5-flash-lite`)** / **OpenAI** (or an Ollama vision model) for full-window visual explanations.

## Quick Start

1. Optional for full-window vision: copy `.env.example` to `.env` and add `GEMINI_API_KEY` (or `OPENAI_API_KEY`). Local Ollama works out-of-the-box for selected errors/code/text.
2. Run:
   ```powershell
   python main.py
   ```
   Or launch silently without a console window:
   ```powershell
   python main.py --silent
   # or double-click main.pyw / run: pythonw main.py
   ```
3. Hold **Right-Click** (~0.42 s) on any error, code snippet, or window—or press **`Ctrl+Alt+Space`**. Right-click the tray icon to switch backends, toggle **Run at Windows Startup**, **Relaunch Silently (No Console)**, pause the hook, or quit.

## Tests

```powershell
python -m unittest discover -s tests -v
```
