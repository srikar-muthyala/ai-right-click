"""Entry point for AI Right Click."""

from __future__ import annotations

import argparse

from ai_right_click.config import AppConfig
from ai_right_click.startup import disable_startup, enable_startup, is_running_silent, launch_silent
from ai_right_click.ui import AIRightClickApp


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Right Click - Context-aware Windows assistant")
    parser.add_argument("--backend", choices=["auto", "ollama", "gemini", "openai"], help="Override AI backend")
    parser.add_argument("--hold-ms", type=int, help="Long right-click hold threshold in milliseconds (default 420)")
    parser.add_argument("--silent", action="store_true", help="Relaunch in background via pythonw.exe (no console window)")
    parser.add_argument("--install-startup", action="store_true", help="Register AI Right Click in Windows Startup and exit")
    parser.add_argument("--remove-startup", action="store_true", help="Remove AI Right Click from Windows Startup and exit")
    args = parser.parse_args()

    if args.install_startup:
        path = enable_startup()
        print(f"Registered Windows Startup shortcut: {path}")
        return
    if args.remove_startup:
        disable_startup()
        print("Removed Windows Startup shortcut.")
        return

    if args.silent and not is_running_silent():
        forward: list[str] = []
        if args.backend:
            forward.extend(["--backend", args.backend])
        if args.hold_ms:
            forward.extend(["--hold-ms", str(args.hold_ms)])
        launch_silent(forward)
        print("AI Right Click launched silently in background (pythonw.exe).")
        return

    cfg = AppConfig.load()
    if args.backend:
        cfg.backend = args.backend
    if args.hold_ms:
        cfg.hold_ms = args.hold_ms

    app = AIRightClickApp(cfg)
    app.start()


if __name__ == "__main__":
    main()
