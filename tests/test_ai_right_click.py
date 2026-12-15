"""Unit and live-environment smoke tests for AI Right Click."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ai_right_click.analyzer import AnalysisResult, build_analysis_prompt, parse_analysis_json
from ai_right_click.config import AppConfig, model_supports_vision
from ai_right_click.context_capture import (
    DesktopContext,
    build_menu_actions,
    capture_context_at,
    classify_app_category,
    classify_selection_kind,
)
from ai_right_click.fix_applier import apply_fix, describe_apply_preview
from ai_right_click.mouse_hook import LongRightClickHook
from ai_right_click.startup import (
    disable_startup,
    enable_startup,
    find_pythonw,
    is_startup_enabled,
    launch_silent,
    toggle_startup,
)
from ai_right_click.theme import SlimScrollbar, lerp_hex, make_rounded_image, render_chat_transcript, render_markdown_into_text
from ai_right_click.ui import AIRightClickApp


class ContextClassificationTests(unittest.TestCase):
    def test_error_detection_patterns(self) -> None:
        self.assertEqual(classify_selection_kind("Error 0x80070005: Access is denied"), "error")
        self.assertEqual(classify_selection_kind("Traceback (most recent call last):\nModuleNotFoundError: No module named 'foo'"), "error")
        self.assertEqual(classify_selection_kind("HTTP 502 Bad Gateway"), "error")
        self.assertEqual(classify_selection_kind("def hello():\n    return 42"), "code")
        self.assertEqual(classify_selection_kind("This is a regular sentence about clouds."), "text")
        self.assertEqual(classify_selection_kind("   "), "window")

    def test_app_categories(self) -> None:
        self.assertEqual(classify_app_category("WindowsTerminal.exe"), "terminal")
        self.assertEqual(classify_app_category("msedge.exe"), "browser")
        self.assertEqual(classify_app_category("Code.exe"), "editor")
        self.assertEqual(classify_app_category("explorer.exe"), "desktop")

    def test_menu_actions_for_error_and_window(self) -> None:
        err_ctx = DesktopContext(
            cursor_x=100,
            cursor_y=100,
            hwnd=1,
            window_title="Terminal",
            process_name="WindowsTerminal.exe",
            app_category="terminal",
            selected_text="ERR_CONNECTION_REFUSED on port 8080",
            context_kind="error",
            window_rect=(0, 0, 800, 600),
            jpeg_bytes=b"jpg",
            image_width=800,
            image_height=600,
        )
        actions = build_menu_actions(err_ctx)
        self.assertEqual(actions[0].id, "find_solution")
        self.assertTrue(actions[0].highlight)

        win_ctx = DesktopContext(
            cursor_x=100,
            cursor_y=100,
            hwnd=1,
            window_title="GitHub",
            process_name="msedge.exe",
            app_category="browser",
            selected_text="",
            context_kind="window",
            window_rect=(0, 0, 1200, 800),
            jpeg_bytes=b"jpg",
            image_width=1200,
            image_height=800,
        )
        win_actions = build_menu_actions(win_ctx)
        self.assertEqual(win_actions[0].id, "explain_window")


class AnalyzerAndFixTests(unittest.TestCase):
    def test_parse_analysis_json_with_fences(self) -> None:
        raw = """```json
        {
          "title": "Missing Python Package",
          "explanation": "The package foo is not installed.",
          "solution": "Install it with pip.",
          "copy_snippet": "pip install foo",
          "apply_mode": "run_command",
          "apply_payload": "pip install foo",
          "apply_label": "Run pip install"
        }
        ```"""
        res = parse_analysis_json(raw, "Ollama (qwen2.5-coder:7b)")
        self.assertEqual(res.title, "Missing Python Package")
        self.assertEqual(res.apply_mode, "run_command")
        self.assertIn("PowerShell", describe_apply_preview(res))

    def test_parse_analysis_extracts_solution_command_fallback(self) -> None:
        raw = '{"title":"PS ls error","explanation":"-al not supported","solution":"Run `Get-ChildItem -Force` instead."}'
        res = parse_analysis_json(raw, "Gemini")
        self.assertEqual(res.copy_snippet, "Get-ChildItem -Force")
        self.assertEqual(res.apply_mode, "paste_text")
        self.assertEqual(res.apply_payload, "Get-ChildItem -Force")

    def test_apply_fix_blocks_unsafe_url_schemes(self) -> None:
        res = AnalysisResult(
            backend_name="test",
            title="Bad URL",
            explanation="test",
            apply_mode="open_url",
            apply_payload="file:///C:/Windows/System32/cmd.exe",
        )
        with self.assertRaises(ValueError):
            apply_fix(res, target_hwnd=0)

    def test_apply_fix_pastes_and_presses_enter(self) -> None:
        res = AnalysisResult(
            backend_name="test",
            title="Fix",
            explanation="test",
            apply_mode="paste_text",
            apply_payload="Get-ChildItem -Force",
        )
        with patch("ai_right_click.fix_applier.copy_to_clipboard") as mock_copy, \
             patch("ai_right_click.fix_applier._send_ctrl_v") as mock_paste, \
             patch("ai_right_click.fix_applier._send_enter") as mock_enter:
            msg = apply_fix(res, target_hwnd=0, press_enter=True)
            mock_copy.assert_called_once_with("Get-ChildItem -Force")
            mock_paste.assert_called_once()
            mock_enter.assert_called_once()
            self.assertIn("Enter", msg)

    def test_config_and_vision_hints(self) -> None:
        self.assertTrue(model_supports_vision("qwen2.5vl:7b"))
        self.assertFalse(model_supports_vision("qwen2.5-coder:7b"))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ".env"
            p.write_text("AIRC_HOLD_MS=550\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("AIRC_HOLD_MS", None)
                cfg = AppConfig.load(config_path=Path(tmp) / "missing.json", env_path=p)
                self.assertEqual(cfg.hold_ms, 550)

    def test_build_analysis_prompt(self) -> None:
        ctx = DesktopContext(
            cursor_x=10,
            cursor_y=10,
            hwnd=1,
            window_title="Demo",
            process_name="notepad.exe",
            app_category="editor",
            selected_text="ValueError: bad int",
            context_kind="error",
            window_rect=(0, 0, 500, 500),
            jpeg_bytes=b"x",
            image_width=500,
            image_height=500,
        )
        p = build_analysis_prompt(ctx, "find_solution")
        self.assertIn("ValueError: bad int", p)
        self.assertIn("notepad.exe", p)

        p2 = build_analysis_prompt(
            ctx,
            "custom_ask",
            custom_question="show a one-liner",
            history=[("find solution", "Cast with int() safely")],
        )
        self.assertIn("Previous conversation:", p2)
        self.assertIn("Cast with int() safely", p2)
        self.assertIn("show a one-liner", p2)


class LiveHookAndUISmokeTests(unittest.TestCase):
    def test_live_capture_without_selection_keystroke(self) -> None:
        ctx = capture_context_at(300, 300, grab_selection=False)
        self.assertGreater(len(ctx.jpeg_bytes), 500)
        self.assertGreater(ctx.image_width, 50)

    def test_live_mouse_hook_start_and_stop(self) -> None:
        hook = LongRightClickHook(on_trigger=lambda _x, _y: None, hold_ms=420)
        started = hook.start()
        try:
            self.assertTrue(started)
        finally:
            hook.stop()

    def test_ui_menu_and_result_popup_smoke(self) -> None:
        app = AIRightClickApp(AppConfig(backend="ollama"))
        ctx = DesktopContext(
            cursor_x=200,
            cursor_y=200,
            hwnd=0,
            window_title="Sample",
            process_name="Code.exe",
            app_category="editor",
            selected_text="TypeError: undefined is not a function",
            context_kind="error",
            window_rect=(0, 0, 800, 600),
            jpeg_bytes=b"jpg",
            image_width=800,
            image_height=600,
        )
        actions = build_menu_actions(ctx)
        app.show_context_menu(ctx, actions)
        popup = app._open_loading_popup(ctx)
        app._render_analysis_result(
            popup,
            ctx,
            AnalysisResult(
                backend_name="Ollama (qwen2.5-coder:7b)",
                title="Fix TypeError",
                explanation="Check if the object exists before calling it.",
                solution="Add a null check.",
                copy_snippet="obj?.fn?.()",
                apply_mode="paste_text",
                apply_payload="obj?.fn?.()",
                apply_label="Paste fix",
            ),
            question_label="find solution",
        )
        app._render_analysis_result(
            popup,
            ctx,
            AnalysisResult(
                backend_name="Ollama (qwen2.5-coder:7b)",
                title="One-liner Fix",
                explanation="Use optional chaining.",
                copy_snippet="obj?.fn?.()",
                apply_mode="paste_text",
                apply_payload="obj?.fn?.()",
            ),
            question_label="make it shorter",
        )
        self.assertEqual(len(popup._history), 2)
        self.assertIsNotNone(popup._followup_entry)
        self.assertGreater(len(popup._txt.window_names()), 0)
        app.root.update()
        app.root.after(200, app.quit)
        app.start()

    def test_markdown_rich_text_renderer(self) -> None:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        try:
            txt = tk.Text(root)
            render_markdown_into_text(txt, "### Cause\n* Missing **module** `requests`")
            rendered = txt.get("1.0", "end-1c")
            self.assertIn("Cause", rendered)
            self.assertIn("• Missing module  requests ", rendered)
            self.assertEqual(lerp_hex("#000000", "#ffffff", 0.0), "#000000")
            self.assertEqual(lerp_hex("#000000", "#ffffff", 1.0), "#ffffff")
            img = make_rounded_image(120, 40, radius=10, fill_hex="#141924", border_hex="#242c3d", outer_bg_hex="#0b0e14", master=root)
            self.assertEqual(img.width(), 120)
            self.assertEqual(img.height(), 40)

            sb = SlimScrollbar(root, command=txt.yview, width=10)
            sb.configure(height=120)
            sb.pack(fill="y", expand=True)
            root.update_idletasks()
            sb.set(0.0, 1.0)
            self.assertEqual(len(sb.find_all()), 0)
            sb.set(0.0, 0.5)
            self.assertGreater(len(sb.find_all()), 0)

            render_chat_transcript(txt, [(None, "Initial answer"), ("Follow up question", "Second answer")])
            self.assertEqual(len(txt.window_names()), 1)
            self.assertIn("Second answer", txt.get("1.0", "end-1c"))
        finally:
            root.destroy()

    def test_startup_shortcut_and_silent_launcher(self) -> None:
        import win32com.client

        pyw = find_pythonw()
        self.assertEqual(pyw.name.lower(), "pythonw.exe")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            self.assertFalse(is_startup_enabled(tmp_dir))
            lnk = enable_startup(tmp_dir)
            self.assertTrue(lnk.is_file())
            self.assertTrue(is_startup_enabled(tmp_dir))

            shell = win32com.client.Dispatch("WScript.Shell")
            sc = shell.CreateShortcut(str(lnk))
            self.assertTrue(sc.TargetPath.lower().endswith("pythonw.exe"))
            self.assertIn("main.py", sc.Arguments)

            self.assertFalse(toggle_startup(tmp_dir))
            self.assertFalse(is_startup_enabled(tmp_dir))
            self.assertTrue(toggle_startup(tmp_dir))
            disable_startup(tmp_dir)
            self.assertFalse(is_startup_enabled(tmp_dir))

        with patch("ai_right_click.startup.subprocess.Popen") as mock_popen:
            launch_silent(["--backend", "auto"])
            mock_popen.assert_called_once()
            cmd_arg = mock_popen.call_args.args[0]
            self.assertTrue(cmd_arg[0].lower().endswith("pythonw.exe"))
            self.assertTrue(cmd_arg[1].endswith("main.py"))
            self.assertEqual(cmd_arg[2:], ["--backend", "auto"])


if __name__ == "__main__":
    unittest.main()
