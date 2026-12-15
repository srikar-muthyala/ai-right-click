"""Sleek dark Windows 11 context menu, rounded PIL cards, smooth animations, and tray runner."""

from __future__ import annotations

import queue
import threading
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

from .analyzer import AnalysisResult, analyze_context
from .config import AppConfig
from .context_capture import DesktopContext, MenuAction, build_menu_actions, capture_context_at, enable_dpi_awareness
from .fix_applier import apply_fix, copy_to_clipboard, describe_apply_preview
from .mouse_hook import LongRightClickHook
from .startup import is_running_silent, is_startup_enabled, launch_silent, toggle_startup
from .theme import (
    PALETTE,
    RoundedButton,
    SlimScrollbar,
    animate_window_in,
    animate_window_out,
    apply_rounded_window_shape,
    insert_user_bubble,
    lerp_hex,
    make_rounded_image,
    render_chat_transcript,
)

ACTION_ICONS = {
    "find_solution": "⚡",
    "explain_selection": "✦",
    "explain_window": "◈",
    "summarize": "≡",
    "next_steps": "→",
    "custom_ask": "?",
}


def _clamp_window_pos(x: int, y: int, w: int, h: int, sw: int, sh: int) -> tuple[int, int]:
    nx = max(12, min(sw - w - 12, x))
    ny = max(12, min(sh - h - 52, y))
    return nx, ny


def _make_tray_icon() -> Image.Image:
    img = Image.new("RGBA", (64, 64), (10, 10, 12, 255))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=16, outline=(228, 228, 231, 255), width=4)
    draw.ellipse((21, 21, 43, 43), fill=(228, 228, 231, 255))
    return img


class _RoundedActionCard(tk.Canvas):
    """Anti-aliased rounded menu card with smooth hover animation."""

    def __init__(
        self,
        parent: tk.Misc,
        action: MenuAction,
        index: int,
        width: int,
        on_click,
    ) -> None:
        height = 56
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=PALETTE["bg_root"],
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._card_w = width
        self._card_h = height
        self._base_fill = PALETTE["bg_card_hi"] if action.highlight else PALETTE["bg_card"]
        self._hover_fill = PALETTE["bg_hover"]
        self._border = PALETTE["border_hi"] if action.highlight else PALETTE["border"]
        self._progress = 0.0
        self._target = 0.0
        self._anim_id: str | None = None
        self._img_ref: ImageTk.PhotoImage | None = None
        self._on_click = on_click

        self._bg_item = self.create_image(0, 0, anchor="nw")
        if action.highlight:
            self.create_oval(12, 24, 19, 31, fill=PALETTE["accent"], outline="")
            glyph_x = 32
        else:
            glyph_x = 22

        glyph = ACTION_ICONS.get(action.id, "•")
        self.create_text(
            glyph_x,
            28,
            text=glyph,
            fill=PALETTE["accent"] if action.highlight else PALETTE["text_muted"],
            font=("Segoe UI", 10, "bold"),
        )
        text_x = glyph_x + 18
        self.create_text(
            text_x,
            19,
            text=action.label,
            fill=PALETTE["text"],
            anchor="w",
            font=("Segoe UI", 9, "bold"),
        )
        sub = action.subtitle if len(action.subtitle) <= 44 else action.subtitle[:41] + "..."
        self.create_text(
            text_x,
            38,
            text=sub,
            fill=PALETTE["text_muted"],
            anchor="w",
            font=("Segoe UI", 8),
        )
        self.create_text(
            width - 16,
            28,
            text=str(index),
            fill=PALETTE["text_dim"],
            font=("Segoe UI", 8, "bold"),
        )

        self._redraw()
        self.bind("<Enter>", lambda _e: self._animate_to(1.0))
        self.bind("<Leave>", lambda _e: self._animate_to(0.0))
        self.bind("<Button-1>", lambda _e: self._on_click())

    def _redraw(self) -> None:
        fill = lerp_hex(self._base_fill, self._hover_fill, self._progress)
        self._img_ref = make_rounded_image(
            self._card_w,
            self._card_h,
            radius=10,
            fill_hex=fill,
            border_hex=self._border,
            outer_bg_hex=PALETTE["bg_root"],
            master=self,
        )
        self.itemconfigure(self._bg_item, image=self._img_ref)

    def _animate_to(self, target: float) -> None:
        self._target = target
        if self._anim_id is not None:
            return

        def _step() -> None:
            self._anim_id = None
            diff = self._target - self._progress
            if abs(diff) < 0.08:
                self._progress = self._target
                self._redraw()
                return
            self._progress += diff * 0.38
            self._redraw()
            self._anim_id = self.after(15, _step)

        self._anim_id = self.after(15, _step)


class AIRightClickApp:
    """Resident background service listening for long right-clicks and Ctrl+Alt+Space."""

    def __init__(self, config: AppConfig | None = None) -> None:
        enable_dpi_awareness()
        self.config = config or AppConfig.load()

        self.root = tk.Tk()
        self.root.title("AI Right Click")
        self.root.withdraw()

        self._events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._menu_win: tk.Toplevel | None = None
        self._result_win: tk.Toplevel | None = None
        self._tray = None
        self._loading_anim_id: str | None = None
        self._img_cache: list[ImageTk.PhotoImage] = []

        self.hook = LongRightClickHook(
            on_trigger=lambda x, y: self._events.put(("trigger", (x, y))),
            hold_ms=self.config.hold_ms,
            move_tolerance_px=self.config.move_tolerance_px,
        )

    def start(self) -> None:
        """Start mouse hook, system tray icon, and Tkinter event loop."""
        hook_ok = self.hook.start()
        if not hook_ok:
            print("Warning: WH_MOUSE_LL hook did not initialize; Ctrl+Alt+Space hotkey active.")
        self._start_tray()
        print(
            f"AI Right Click running | Hold Right-Click ({self.config.hold_ms}ms) or press Ctrl+Alt+Space | "
            f"Backend={self.config.backend}"
        )
        self.root.after(40, self._poll_events)
        self.root.mainloop()

    def _start_tray(self) -> None:
        try:
            import pystray
        except ImportError:
            return

        def _set_backend(mode: str):
            def _inner(_icon, _item) -> None:
                self.config.backend = mode
            return _inner

        def _toggle_pause(_icon, _item) -> None:
            self.hook.paused = not self.hook.paused

        def _toggle_startup(_icon, _item) -> None:
            toggle_startup()

        menu = pystray.Menu(
            pystray.MenuItem(
                "Trigger at Cursor (Ctrl+Alt+Space)",
                lambda _i, _it: self._events.put(("trigger_cursor", None)),
            ),
            pystray.MenuItem(
                "Backend",
                pystray.Menu(
                    pystray.MenuItem("Auto (Hybrid)", _set_backend("auto"), checked=lambda _i: self.config.backend == "auto"),
                    pystray.MenuItem("Ollama (Local)", _set_backend("ollama"), checked=lambda _i: self.config.backend == "ollama"),
                    pystray.MenuItem("Gemini (Vision)", _set_backend("gemini"), checked=lambda _i: self.config.backend == "gemini"),
                    pystray.MenuItem("OpenAI (Vision)", _set_backend("openai"), checked=lambda _i: self.config.backend == "openai"),
                ),
            ),
            pystray.MenuItem(
                "Pause Long Right-Click",
                _toggle_pause,
                checked=lambda _i: self.hook.paused,
            ),
            pystray.MenuItem(
                "Run at Windows Startup",
                _toggle_startup,
                checked=lambda _i: is_startup_enabled(),
            ),
            pystray.MenuItem(
                "Relaunch Silently (No Console)",
                lambda _i, _it: self._events.put(("relaunch_silent", None)),
                visible=lambda _i: not is_running_silent(),
            ),
            pystray.MenuItem("Quit", lambda _i, _it: self._events.put(("quit", None))),
        )
        self._tray = pystray.Icon("ai-right-click", _make_tray_icon(), "AI Right Click", menu)
        threading.Thread(target=self._tray.run, daemon=True).start()

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self._events.get_nowait()
                if kind == "trigger":
                    x, y = payload  # type: ignore[misc]
                    self._handle_trigger(int(x), int(y))
                elif kind == "trigger_cursor":
                    self._handle_trigger(self.root.winfo_pointerx(), self.root.winfo_pointery())
                elif kind == "analysis_done":
                    win, ctx, q_label, result = payload  # type: ignore[misc]
                    self._render_analysis_result(win, ctx, result, question_label=q_label)
                elif kind == "analysis_error":
                    win, err_msg = payload  # type: ignore[misc]
                    self._render_analysis_error(win, str(err_msg))
                elif kind == "followup_error":
                    win, err_msg = payload  # type: ignore[misc]
                    self._handle_followup_error(win, str(err_msg))
                elif kind == "relaunch_silent":
                    self.hook.stop()
                    launch_silent(["--backend", self.config.backend, "--hold-ms", str(self.config.hold_ms)])
                    self.quit()
                    return
                elif kind == "quit":
                    self.quit()
                    return
        except queue.Empty:
            pass
        self.root.after(40, self._poll_events)

    def _close_menu(self, animate: bool = False) -> None:
        win = self._menu_win
        self._menu_win = None
        if win is None:
            return
        if animate:
            animate_window_out(win)
        else:
            try:
                win.destroy()
            except Exception:
                pass

    def _close_result(self, animate: bool = False) -> None:
        if self._loading_anim_id is not None and self._result_win is not None:
            try:
                self._result_win.after_cancel(self._loading_anim_id)
            except Exception:
                pass
            self._loading_anim_id = None
        win = self._result_win
        self._result_win = None
        if win is None:
            return
        if animate:
            animate_window_out(win)
        else:
            try:
                win.destroy()
            except Exception:
                pass

    def _handle_trigger(self, x: int, y: int) -> None:
        self._close_menu(animate=False)
        ctx = capture_context_at(
            cursor_x=x,
            cursor_y=y,
            max_image_width=self.config.max_image_width,
            jpeg_quality=self.config.jpeg_quality,
            grab_selection=True,
        )
        actions = build_menu_actions(ctx)
        self.show_context_menu(ctx, actions)

    def show_context_menu(self, ctx: DesktopContext, actions: list[MenuAction]) -> None:
        """Render a sleek opaque dark menu with rounded outer & inner cards and smooth slide-in."""
        self._close_menu(animate=False)
        self._img_cache.clear()

        win = tk.Toplevel(self.root)
        self._menu_win = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=PALETTE["bg_root"])

        card_w = 352
        outer = tk.Frame(win, bg=PALETTE["bg_root"], padx=14, pady=12)
        outer.pack(fill="both", expand=True)

        badge_styles = {
            "error": ("ERROR", PALETTE["danger"], PALETTE["danger_bg"]),
            "code": ("CODE", PALETTE["accent"], PALETTE["badge_code_bg"]),
            "text": ("TEXT", PALETTE["badge_text_fg"], PALETTE["badge_text_bg"]),
            "window": ("WINDOW", PALETTE["accent"], PALETTE["badge_code_bg"]),
        }
        badge_text, badge_fg, badge_bg = badge_styles.get(
            ctx.context_kind, ("CONTEXT", PALETTE["accent"], PALETTE["badge_code_bg"])
        )

        # Header
        hdr = tk.Frame(outer, bg=PALETTE["bg_root"])
        hdr.pack(fill="x", pady=(0, 8))

        tk.Label(hdr, text="✦", bg=PALETTE["bg_root"], fg=PALETTE["accent"], font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 6))
        tk.Label(hdr, text=ctx.process_name, bg=PALETTE["bg_root"], fg=PALETTE["text"], font=("Segoe UI", 9, "bold")).pack(side="left")

        tk.Label(hdr, text="ESC", bg=PALETTE["bg_root"], fg=PALETTE["text_dim"], font=("Segoe UI", 7), padx=6).pack(side="right")

        badge_cv = tk.Canvas(hdr, width=68, height=20, bg=PALETTE["bg_root"], highlightthickness=0, bd=0)
        badge_cv.pack(side="right")
        badge_img = make_rounded_image(68, 20, radius=7, fill_hex=badge_bg, outer_bg_hex=PALETTE["bg_root"], master=win)
        self._img_cache.append(badge_img)
        badge_cv.create_image(0, 0, anchor="nw", image=badge_img)
        badge_cv.create_text(34, 10, text=badge_text, fill=badge_fg, font=("Segoe UI", 7, "bold"))

        # Selection preview pill
        if ctx.selected_text:
            snippet = " ".join(ctx.selected_text.split())
            if len(snippet) > 48:
                snippet = snippet[:45] + "..."
            sel_cv = tk.Canvas(outer, width=card_w, height=30, bg=PALETTE["bg_root"], highlightthickness=0, bd=0)
            sel_cv.pack(pady=(0, 8))
            sel_img = make_rounded_image(card_w, 30, radius=8, fill_hex=PALETTE["bg_code"], border_hex=PALETTE["border"], outer_bg_hex=PALETTE["bg_root"], master=win)
            self._img_cache.append(sel_img)
            sel_cv.create_image(0, 0, anchor="nw", image=sel_img)
            sel_cv.create_text(10, 15, text=snippet, fill=PALETTE["text_soft"], anchor="w", font=("Consolas", 8))

        # Action cards
        ask_entry_ref: list[tk.Entry] = []
        for idx, act in enumerate(actions, start=1):
            card = _RoundedActionCard(
                outer,
                action=act,
                index=idx,
                width=card_w,
                on_click=lambda obj=act: self._on_menu_selected(ctx, obj, ask_entry_ref),
            )
            card.pack(pady=3)
            if idx <= 9:
                win.bind(str(idx), lambda _e, obj=act: self._on_menu_selected(ctx, obj, ask_entry_ref))

        # Rounded prompt input bar
        input_wrap = tk.Canvas(outer, width=card_w, height=38, bg=PALETTE["bg_root"], highlightthickness=0, bd=0)
        input_wrap.pack(pady=(8, 0))
        in_img = make_rounded_image(card_w, 38, radius=10, fill_hex=PALETTE["bg_input"], border_hex=PALETTE["border"], outer_bg_hex=PALETTE["bg_root"], master=win)
        self._img_cache.append(in_img)
        input_wrap.create_image(0, 0, anchor="nw", image=in_img)

        ask_var = tk.StringVar()
        placeholder = "Ask AI anything about this..."
        ask_entry = tk.Entry(
            input_wrap,
            textvariable=ask_var,
            bg=PALETTE["bg_input"],
            fg=PALETTE["text_dim"],
            insertbackground=PALETTE["accent"],
            relief="flat",
            bd=0,
            font=("Segoe UI", 9),
        )
        input_wrap.create_window(12, 19, window=ask_entry, anchor="w", width=card_w - 88, height=24)
        ask_entry.insert(0, placeholder)
        ask_entry_ref.append(ask_entry)

        def _clear_placeholder(_e=None) -> None:
            if ask_var.get() == placeholder:
                ask_entry.delete(0, "end")
                ask_entry.configure(fg=PALETTE["text"])

        def _submit_custom(_e=None) -> None:
            q = ask_var.get().strip()
            if q and q != placeholder:
                self._launch_analysis(ctx, "custom_ask", q)

        ask_entry.bind("<FocusIn>", _clear_placeholder)
        ask_entry.bind("<Return>", _submit_custom)

        ask_btn = RoundedButton(
            input_wrap,
            text="Ask ↵",
            command=_submit_custom,
            bg_outer=PALETTE["bg_input"],
            fill=PALETTE["accent_btn"],
            hover_fill=PALETTE["accent_btn_hover"],
            fg=PALETTE["accent_btn_fg"],
            width=64,
            height=26,
            radius=7,
            font=("Segoe UI", 8, "bold"),
        )
        input_wrap.create_window(card_w - 6, 19, window=ask_btn, anchor="e")

        win.update_idletasks()
        w = win.winfo_reqwidth()
        h = win.winfo_reqheight()
        nx, ny = _clamp_window_pos(
            ctx.cursor_x + 10,
            ctx.cursor_y + 10,
            w,
            h,
            self.root.winfo_screenwidth(),
            self.root.winfo_screenheight(),
        )
        apply_rounded_window_shape(win, w, h, radius=14)
        animate_window_in(win, nx, ny, w, h, slide_px=12, duration_ms=150, target_alpha=1.0)
        win.focus_force()
        win.bind("<Escape>", lambda _e: self._close_menu(animate=True))
        win.bind("<FocusOut>", lambda _e: win.after(120, self._check_menu_focus_lost))

    def _check_menu_focus_lost(self) -> None:
        if self._menu_win is None:
            return
        try:
            focused = self.root.focus_get()
            if focused is None or focused.winfo_toplevel() != self._menu_win:
                self._close_menu(animate=True)
        except Exception:
            self._close_menu(animate=False)

    def _on_menu_selected(
        self,
        ctx: DesktopContext,
        act: MenuAction,
        ask_entry_ref: list[tk.Entry],
    ) -> None:
        if act.id == "custom_ask":
            if ask_entry_ref:
                entry = ask_entry_ref[0]
                entry.focus_set()
                entry.delete(0, "end")
                entry.configure(fg=PALETTE["text"])
            return
        self._launch_analysis(ctx, act.id)

    def _launch_analysis(self, ctx: DesktopContext, action_id: str, custom_q: str = "") -> None:
        self._close_menu(animate=False)
        popup = self._open_loading_popup(ctx)
        q_label = custom_q.strip() if custom_q.strip() else action_id.replace("_", " ")

        def _worker() -> None:
            try:
                res = analyze_context(self.config, ctx, action_id, custom_question=custom_q)
                self._events.put(("analysis_done", (popup, ctx, q_label, res)))
            except Exception as exc:
                self._events.put(("analysis_error", (popup, str(exc))))

        threading.Thread(target=_worker, daemon=True).start()

    def _launch_followup(self, win: tk.Toplevel, ctx: DesktopContext, question: str) -> None:
        history: list[tuple[str, str]] = list(getattr(win, "_history", []))

        def _worker() -> None:
            try:
                res = analyze_context(
                    self.config,
                    ctx,
                    "custom_ask",
                    custom_question=question,
                    history=history,
                )
                self._events.put(("analysis_done", (win, ctx, question, res)))
            except Exception as exc:
                self._events.put(("followup_error", (win, str(exc))))

        threading.Thread(target=_worker, daemon=True).start()

    def _open_loading_popup(self, ctx: DesktopContext) -> tk.Toplevel:
        self._close_result(animate=False)
        win = tk.Toplevel(self.root)
        self._result_win = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=PALETTE["bg_root"])

        w, h = 540, 480
        nx, ny = _clamp_window_pos(
            ctx.cursor_x + 12,
            ctx.cursor_y + 12,
            w,
            h,
            self.root.winfo_screenwidth(),
            self.root.winfo_screenheight(),
        )

        outer = tk.Frame(win, bg=PALETTE["bg_root"])
        outer.pack(fill="both", expand=True)

        drag = {"origin": None}
        hdr = tk.Frame(outer, bg=PALETTE["bg_header"], height=40, padx=14)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)

        def _start_drag(e: tk.Event) -> None:
            drag["origin"] = (e.x_root - win.winfo_x(), e.y_root - win.winfo_y())

        def _on_drag(e: tk.Event) -> None:
            if drag["origin"] is not None:
                win.geometry(f"+{e.x_root - drag['origin'][0]}+{e.y_root - drag['origin'][1]}")

        hdr.bind("<ButtonPress-1>", _start_drag)
        hdr.bind("<B1-Motion>", _on_drag)

        title_lbl = tk.Label(
            hdr,
            text="✦  Analyzing context...",
            bg=PALETTE["bg_header"],
            fg=PALETTE["text"],
            font=("Segoe UI", 9, "bold"),
        )
        title_lbl.pack(side="left")
        title_lbl.bind("<ButtonPress-1>", _start_drag)
        title_lbl.bind("<B1-Motion>", _on_drag)

        close_lbl = tk.Label(
            hdr,
            text="✕",
            bg=PALETTE["bg_header"],
            fg=PALETTE["text_muted"],
            padx=8,
            pady=4,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        close_lbl.pack(side="right")
        close_lbl.bind("<Enter>", lambda _e: close_lbl.configure(fg=PALETTE["danger"]))
        close_lbl.bind("<Leave>", lambda _e: close_lbl.configure(fg=PALETTE["text_muted"]))
        close_lbl.bind("<Button-1>", lambda _e: self._close_result(animate=True))

        badge_lbl = tk.Label(
            hdr,
            text=ctx.process_name,
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_muted"],
            padx=8,
            pady=2,
            font=("Segoe UI", 7, "bold"),
        )
        badge_lbl.pack(side="right", padx=(0, 6))

        body = tk.Frame(outer, bg=PALETTE["bg_root"], padx=14, pady=12)
        body.pack(fill="both", expand=True)

        # Resize grip
        grip = tk.Label(outer, text="◢", bg=PALETTE["bg_root"], fg=PALETTE["border"], font=("Segoe UI", 8), cursor="size_nw_se")
        grip.place(relx=1.0, rely=1.0, anchor="se", x=-3, y=-2)
        resize_state = {"start": None}

        def _start_resize(e: tk.Event) -> None:
            resize_state["start"] = (e.x_root, e.y_root, win.winfo_width(), win.winfo_height())

        def _do_resize(e: tk.Event) -> None:
            if resize_state["start"] is None:
                return
            sx, sy, sw0, sh0 = resize_state["start"]
            nw = max(400, sw0 + (e.x_root - sx))
            nh = max(280, sh0 + (e.y_root - sy))
            win.geometry(f"{nw}x{nh}")
            apply_rounded_window_shape(win, nw, nh, radius=14)

        grip.bind("<ButtonPress-1>", _start_resize)
        grip.bind("<B1-Motion>", _do_resize)

        win._title_lbl = title_lbl  # type: ignore[attr-defined]
        win._badge_lbl = badge_lbl  # type: ignore[attr-defined]
        win._body = body  # type: ignore[attr-defined]
        win._history = []  # type: ignore[attr-defined]
        win._transcript = []  # type: ignore[attr-defined]
        win._img_refs = []  # type: ignore[attr-defined]
        win._status_var = None  # type: ignore[attr-defined]
        win._followup_entry = None  # type: ignore[attr-defined]
        win._txt = None  # type: ignore[attr-defined]

        # Smooth shimmer bar loading indicator
        load_card = tk.Frame(body, bg=PALETTE["bg_card"], padx=14, pady=14)
        load_card.pack(fill="x")
        tk.Label(
            load_card,
            text=f"Inspecting {ctx.process_name} ({ctx.context_kind})...",
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_soft"],
            font=("Segoe UI", 9),
        ).pack(anchor="w")

        bar_cv = tk.Canvas(load_card, width=460, height=6, bg=PALETTE["bg_code"], highlightthickness=0, bd=0)
        bar_cv.pack(fill="x", pady=(10, 0))
        pill = bar_cv.create_rectangle(0, 0, 120, 6, fill=PALETTE["accent"], outline="")
        pos_box = [0, 14]

        def _tick_bar() -> None:
            if not win.winfo_exists() or not bar_cv.winfo_exists():
                return
            bw = max(200, bar_cv.winfo_width())
            pos_box[0] += pos_box[1]
            if pos_box[0] + 120 >= bw or pos_box[0] <= 0:
                pos_box[1] = -pos_box[1]
                pos_box[0] = max(0, min(bw - 120, pos_box[0]))
            bar_cv.coords(pill, pos_box[0], 0, pos_box[0] + 120, 6)
            self._loading_anim_id = win.after(18, _tick_bar)

        self._loading_anim_id = win.after(18, _tick_bar)

        apply_rounded_window_shape(win, w, h, radius=14)
        animate_window_in(win, nx, ny, w, h, slide_px=12, duration_ms=150, target_alpha=1.0)
        win.bind("<Escape>", lambda _e: self._close_result(animate=True))
        win.focus_force()
        return win

    def _clear_popup_body(self, win: tk.Toplevel) -> tk.Frame:
        if self._loading_anim_id is not None:
            try:
                win.after_cancel(self._loading_anim_id)
            except Exception:
                pass
            self._loading_anim_id = None
        body: tk.Frame = win._body  # type: ignore[attr-defined]
        for child in body.winfo_children():
            child.destroy()
        return body

    def _render_analysis_error(self, win: tk.Toplevel, err_msg: str) -> None:
        if not win.winfo_exists():
            return
        win._title_lbl.configure(text="✕  Could not complete request", fg=PALETTE["danger"])  # type: ignore[attr-defined]
        body = self._clear_popup_body(win)

        txt = tk.Text(
            body,
            bg=PALETTE["danger_bg"],
            fg="#fecaca",
            relief="flat",
            wrap="word",
            font=("Segoe UI", 9),
            padx=10,
            pady=10,
            highlightthickness=1,
            highlightbackground="#7f1d1d",
        )
        txt.pack(fill="both", expand=True)
        txt.insert("1.0", err_msg)
        txt.configure(state="disabled")

    def _handle_followup_error(self, win: tk.Toplevel, err_msg: str) -> None:
        if not win.winfo_exists():
            return
        status_var = getattr(win, "_status_var", None)
        entry = getattr(win, "_followup_entry", None)
        if entry is not None:
            try:
                entry.configure(state="normal")
            except Exception:
                pass
        if status_var is not None:
            status_var.set(f"Follow-up error: {err_msg[:90]}")

    def _render_analysis_result(
        self,
        win: tk.Toplevel,
        ctx: DesktopContext,
        result: AnalysisResult,
        question_label: str = "",
    ) -> None:
        if not win.winfo_exists():
            return
        win._title_lbl.configure(text=f"✦  {result.title}", fg=PALETTE["text"])  # type: ignore[attr-defined]
        win._badge_lbl.configure(text=result.backend_name, fg=PALETTE["accent"], bg=PALETTE["badge_code_bg"])  # type: ignore[attr-defined]
        body = self._clear_popup_body(win)

        history: list[tuple[str, str]] = getattr(win, "_history", [])
        transcript: list[tuple[str, AnalysisResult]] = getattr(win, "_transcript", [])
        summary_for_history = result.explanation.strip()
        if result.solution.strip():
            summary_for_history += f" | Fix: {result.solution.strip()}"
        if result.copy_snippet.strip():
            summary_for_history += f" | Snippet: {result.copy_snippet.strip()}"
        history.append((question_label or "Analyze", summary_for_history))
        transcript.append((question_label or "Analyze", result))

        status_var = tk.StringVar(value="")
        win._status_var = status_var  # type: ignore[attr-defined]
        snippet = result.copy_snippet.strip()

        # Pack bottom elements FIRST so they never clip off-screen
        tk.Label(
            body,
            textvariable=status_var,
            bg=PALETTE["bg_root"],
            fg=PALETTE["text_muted"],
            anchor="w",
            font=("Segoe UI", 8),
        ).pack(side="bottom", fill="x", pady=(4, 0))

        # Follow-up chatbox bar
        fu_width = 512
        fu_wrap = tk.Canvas(body, width=fu_width, height=38, bg=PALETTE["bg_root"], highlightthickness=0, bd=0)
        fu_wrap.pack(side="bottom", fill="x", pady=(6, 0))
        fu_bg = make_rounded_image(
            fu_width,
            38,
            radius=10,
            fill_hex=PALETTE["bg_input"],
            border_hex=PALETTE["border"],
            outer_bg_hex=PALETTE["bg_root"],
            master=win,
        )
        img_refs: list = getattr(win, "_img_refs", [])
        img_refs.clear()
        img_refs.append(fu_bg)
        fu_wrap.create_image(0, 0, anchor="nw", image=fu_bg)

        fu_var = tk.StringVar()
        fu_placeholder = "Ask a follow-up..."
        fu_entry = tk.Entry(
            fu_wrap,
            textvariable=fu_var,
            bg=PALETTE["bg_input"],
            fg=PALETTE["text_dim"],
            insertbackground=PALETTE["accent"],
            relief="flat",
            bd=0,
            font=("Segoe UI", 9),
        )
        fu_wrap.create_window(12, 19, window=fu_entry, anchor="w", width=fu_width - 90, height=24)
        fu_entry.insert(0, fu_placeholder)
        win._followup_entry = fu_entry  # type: ignore[attr-defined]

        def _clear_fu_placeholder(_e=None) -> None:
            if fu_var.get() == fu_placeholder:
                fu_entry.delete(0, "end")
                fu_entry.configure(fg=PALETTE["text"])

        def _submit_followup(_e=None) -> None:
            q = fu_var.get().strip()
            if not q or q == fu_placeholder:
                return
            fu_entry.delete(0, "end")
            fu_entry.configure(state="disabled")
            txt_widget = getattr(win, "_txt", None)
            if txt_widget is not None and txt_widget.winfo_exists():
                txt_widget.configure(state="normal")
                txt_widget.insert("end", "\n")
                insert_user_bubble(txt_widget, q, row_width=max(320, txt_widget.winfo_width() - 24))
                txt_widget.insert("end", "\n\nThinking...", ("muted",))
                txt_widget.configure(state="disabled")
                txt_widget.see("end")
            status_var.set("Thinking...")
            self._launch_followup(win, ctx, q)

        fu_entry.bind("<FocusIn>", _clear_fu_placeholder)
        fu_entry.bind("<Return>", _submit_followup)

        fu_btn = RoundedButton(
            fu_wrap,
            text="Send ↵",
            command=_submit_followup,
            bg_outer=PALETTE["bg_input"],
            fill=PALETTE["accent_btn"],
            hover_fill=PALETTE["accent_btn_hover"],
            fg=PALETTE["accent_btn_fg"],
            width=66,
            height=26,
            radius=7,
            font=("Segoe UI", 8, "bold"),
        )
        fu_wrap.create_window(fu_width - 6, 19, window=fu_btn, anchor="e")

        btn_row = tk.Frame(body, bg=PALETTE["bg_root"])
        btn_row.pack(side="bottom", fill="x", pady=(4, 0))

        preview_frame = tk.Frame(
            body,
            bg=PALETTE["bg_card_hi"],
            highlightbackground=PALETTE["border_hi"],
            highlightthickness=1,
            padx=10,
            pady=8,
        )

        if snippet:
            snip_card = tk.Frame(body, bg=PALETTE["bg_code"], highlightbackground=PALETTE["border"], highlightthickness=1)
            snip_card.pack(side="bottom", fill="x", pady=(0, 8))

            snip_hdr = tk.Frame(snip_card, bg=PALETTE["bg_header"], padx=8, pady=3)
            snip_hdr.pack(fill="x")
            tk.Label(
                snip_hdr,
                text="FIX / SNIPPET",
                bg=PALETTE["bg_header"],
                fg=PALETTE["text_muted"],
                font=("Segoe UI", 7, "bold"),
            ).pack(side="left")

            def _copy_snip() -> None:
                copy_to_clipboard(snippet)
                status_var.set("Copied fix snippet to clipboard.")

            RoundedButton(
                snip_hdr,
                text="Copy",
                command=_copy_snip,
                bg_outer=PALETTE["bg_header"],
                fill=PALETTE["bg_card"],
                hover_fill=PALETTE["bg_hover"],
                fg=PALETTE["accent"],
                width=52,
                height=22,
                radius=6,
                font=("Segoe UI", 7, "bold"),
            ).pack(side="right")

            snip_lines = min(4, max(1, snippet.count("\n") + 1))
            snip_box = tk.Text(
                snip_card,
                height=snip_lines,
                bg=PALETTE["bg_code"],
                fg=PALETTE["text"],
                relief="flat",
                wrap="word",
                font=("Consolas", 9),
                padx=8,
                pady=6,
            )
            snip_box.pack(fill="x")
            snip_box.insert("1.0", snippet)
            snip_box.configure(state="disabled")

        text_wrap = tk.Frame(
            body,
            bg=PALETTE["bg_card"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=2,
            pady=2,
        )
        text_wrap.pack(fill="both", expand=True, pady=(0, 8))

        txt = tk.Text(
            text_wrap,
            height=7,
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_soft"],
            relief="flat",
            wrap="word",
            font=("Segoe UI", 9),
            padx=10,
            pady=8,
            spacing2=2,
        )
        scroll = SlimScrollbar(text_wrap, command=txt.yview, bg=PALETTE["bg_card"], width=10)
        txt.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y", padx=(0, 2))
        txt.pack(side="left", fill="both", expand=True)
        win._txt = txt  # type: ignore[attr-defined]

        turns_data: list[tuple[str | None, str]] = []
        for idx, (q_text, item_res) in enumerate(transcript):
            sections = [item_res.explanation.strip()]
            if item_res.solution.strip():
                sections.append(f"\n### Recommended Fix\n{item_res.solution.strip()}")
            ai_md = "\n".join(s for s in sections if s)
            turns_data.append((q_text if idx > 0 else None, ai_md))

        render_chat_transcript(txt, turns_data, row_width=456)
        if len(transcript) > 1:
            txt.see("end")

        full_copy = "\n".join(p for p in [result.explanation.strip(), result.solution.strip(), snippet] if p)

        def _copy_all() -> None:
            copy_to_clipboard(full_copy)
            status_var.set("Copied full answer to clipboard.")

        RoundedButton(
            btn_row,
            text="Copy All",
            command=_copy_all,
            bg_outer=PALETTE["bg_root"],
            fill=PALETTE["bg_card"],
            hover_fill=PALETTE["bg_hover"],
            width=86,
            height=30,
            radius=8,
            border=PALETTE["border"],
        ).pack(side="left", padx=(0, 8))

        if result.apply_mode != "none" and result.apply_payload.strip():
            def _do_paste_now() -> None:
                self._close_result(animate=False)
                self.root.update_idletasks()
                apply_fix(result, ctx.hwnd, press_enter=True)

            def _open_apply_preview() -> None:
                if result.apply_mode in ("paste_text", "replace_selection"):
                    _do_paste_now()
                    return
                for c in preview_frame.winfo_children():
                    c.destroy()
                tk.Label(
                    preview_frame,
                    text=describe_apply_preview(result),
                    bg=PALETTE["bg_card_hi"],
                    fg=PALETTE["text"],
                    justify="left",
                    anchor="w",
                    wraplength=480,
                    font=("Consolas", 8),
                ).pack(fill="x", pady=(0, 8))

                act_row = tk.Frame(preview_frame, bg=PALETTE["bg_card_hi"])
                act_row.pack(fill="x")

                def _confirm_apply() -> None:
                    try:
                        msg = apply_fix(result, ctx.hwnd)
                        status_var.set(msg)
                        preview_frame.pack_forget()
                    except Exception as exc:
                        status_var.set(f"Apply failed: {exc}")

                RoundedButton(
                    act_row,
                    text="Confirm Apply",
                    command=_confirm_apply,
                    bg_outer=PALETTE["bg_card_hi"],
                    fill=PALETTE["success"],
                    hover_fill=PALETTE["success_hover"],
                    width=110,
                    height=28,
                    radius=7,
                ).pack(side="left", padx=(0, 6))
                RoundedButton(
                    act_row,
                    text="Cancel",
                    command=preview_frame.pack_forget,
                    bg_outer=PALETTE["bg_card_hi"],
                    fill=PALETTE["bg_card"],
                    hover_fill=PALETTE["bg_hover"],
                    width=72,
                    height=28,
                    radius=7,
                    font=("Segoe UI", 8),
                ).pack(side="left")
                preview_frame.pack(side="bottom", fill="x", pady=(0, 8))

            apply_lbl = f"⚡ {result.apply_label or 'Apply Fix'}"
            RoundedButton(
                btn_row,
                text=apply_lbl[:22],
                command=_open_apply_preview,
                bg_outer=PALETTE["bg_root"],
                fill=PALETTE["accent_btn"],
                hover_fill=PALETTE["accent_btn_hover"],
                fg=PALETTE["accent_btn_fg"],
                width=max(120, len(apply_lbl[:22]) * 7 + 26),
                height=30,
                radius=8,
            ).pack(side="left", padx=(0, 8))

        RoundedButton(
            btn_row,
            text="Close",
            command=lambda: self._close_result(animate=True),
            bg_outer=PALETTE["bg_root"],
            fill=PALETTE["bg_root"],
            hover_fill=PALETTE["bg_card"],
            fg=PALETTE["text_muted"],
            width=70,
            height=30,
            radius=8,
            font=("Segoe UI", 8),
        ).pack(side="right")

    def quit(self) -> None:
        self.hook.stop()
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
        self._close_menu(animate=False)
        self._close_result(animate=False)
        self.root.destroy()
