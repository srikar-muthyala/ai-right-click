"""Modern dark UI theme, PIL anti-aliased rounded widgets, and smooth 60fps animations."""

from __future__ import annotations

import ctypes
import re
import tkinter as tk
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageTk

TRANSPARENT_KEY = "#010203"

PALETTE = {
    "bg_root": "#0a0a0c",
    "bg_header": "#111114",
    "bg_card": "#16161a",
    "bg_card_hi": "#1c1c21",
    "bg_hover": "#232329",
    "bg_code": "#050507",
    "bg_input": "#121215",
    "border": "#27272a",
    "border_hi": "#3f3f46",
    "text": "#f4f4f5",
    "text_soft": "#d4d4d8",
    "text_muted": "#a1a1aa",
    "text_dim": "#71717a",
    "accent": "#e4e4e7",
    "accent_btn": "#e4e4e7",
    "accent_btn_hover": "#ffffff",
    "accent_btn_fg": "#09090b",
    "success": "#27272a",
    "success_hover": "#3f3f46",
    "danger": "#f87171",
    "danger_bg": "#241316",
    "badge_code_bg": "#1e1e23",
    "badge_text_bg": "#1e1e23",
    "badge_text_fg": "#d4d4d8",
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def lerp_hex(c1: str, c2: str, t: float) -> str:
    """Linearly interpolate between two #RRGGBB colors for smooth hover fades."""
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    r = round(r1 + (r2 - r1) * t)
    g = round(g1 + (g2 - g1) * t)
    b = round(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


def make_rounded_image(
    width: int,
    height: int,
    radius: int,
    fill_hex: str,
    border_hex: str | None = None,
    border_width: int = 1,
    outer_bg_hex: str | None = None,
    supersample: int = 2,
    master: tk.Misc | None = None,
) -> ImageTk.PhotoImage:
    """Render an anti-aliased rounded rectangle as a PhotoImage."""
    w = max(4, int(width))
    h = max(4, int(height))
    s = max(1, supersample)

    bg_rgba = (*_hex_to_rgb(outer_bg_hex), 255) if outer_bg_hex else (0, 0, 0, 0)
    img = Image.new("RGBA", (w * s, h * s), bg_rgba)
    draw = ImageDraw.Draw(img)

    inset = (border_width * s) // 2 if border_hex else 0
    draw.rounded_rectangle(
        (inset, inset, w * s - 1 - inset, h * s - 1 - inset),
        radius=radius * s,
        fill=(*_hex_to_rgb(fill_hex), 255),
        outline=(*_hex_to_rgb(border_hex), 255) if border_hex else None,
        width=border_width * s if border_hex else 0,
    )
    if s > 1:
        img = img.resize((w, h), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(img, master=master)


def apply_rounded_window_shape(win: tk.Misc, width: int, height: int, radius: int = 14) -> None:
    """Clip an overrideredirect Tkinter window cleanly to rounded corners via Win32 region + DWM."""
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        # Use native DWM rounded corners + dark mode first
        dwm = ctypes.windll.dwmapi
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(ctypes.c_int(2)), 4)
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(ctypes.c_int(1)), 4)
        # Apply exact rounded region so overrideredirect never shows square corners
        rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius * 2, radius * 2)
        if rgn:
            ctypes.windll.user32.SetWindowRgn(wintypes.HWND(hwnd), rgn, True)
    except Exception:
        pass


def animate_window_in(
    win: tk.Toplevel,
    target_x: int,
    target_y: int,
    width: int,
    height: int,
    slide_px: int = 12,
    duration_ms: int = 150,
    target_alpha: float = 0.99,
) -> None:
    """Smooth cubic ease-out slide-up and fade-in animation."""
    steps = max(4, duration_ms // 15)
    start_y = target_y + slide_px

    try:
        win.attributes("-alpha", 0.0)
    except Exception:
        pass
    win.geometry(f"{width}x{height}+{target_x}+{start_y}")

    state = {"step": 0}

    def _tick() -> None:
        if not win.winfo_exists():
            return
        state["step"] += 1
        t = min(1.0, state["step"] / float(steps))
        ease = 1.0 - (1.0 - t) ** 3  # cubic ease-out
        cur_y = round(start_y - slide_px * ease)
        cur_alpha = target_alpha * ease
        win.geometry(f"{width}x{height}+{target_x}+{cur_y}")
        try:
            win.attributes("-alpha", cur_alpha)
        except Exception:
            pass
        if t < 1.0:
            win.after(15, _tick)

    win.after(10, _tick)


def animate_window_out(win: tk.Toplevel | None, on_done=None, duration_ms: int = 90) -> None:
    """Smoothly fade out a window before destroying it."""
    if win is None:
        if on_done:
            on_done()
        return
    try:
        if not win.winfo_exists():
            if on_done:
                on_done()
            return
    except Exception:
        return

    steps = max(3, duration_ms // 15)
    state = {"step": 0}

    def _tick() -> None:
        try:
            if not win.winfo_exists():
                if on_done:
                    on_done()
                return
            state["step"] += 1
            t = min(1.0, state["step"] / float(steps))
            win.attributes("-alpha", max(0.0, 1.0 - t))
            if t < 1.0:
                win.after(15, _tick)
            else:
                win.destroy()
                if on_done:
                    on_done()
        except Exception:
            if on_done:
                on_done()

    _tick()


class RoundedButton(tk.Canvas):
    """Anti-aliased rounded pill button with smooth hover color transitions."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command,
        bg_outer: str,
        fill: str,
        hover_fill: str,
        fg: str = PALETTE["text"],
        width: int = 90,
        height: int = 30,
        radius: int = 8,
        font: tuple = ("Segoe UI", 8, "bold"),
        border: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=bg_outer,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._btn_w = width
        self._btn_h = height
        self._radius = radius
        self._fill = fill
        self._hover_fill = hover_fill
        self._bg_outer = bg_outer
        self._border = border
        self._command = command
        self._progress = 0.0
        self._target = 0.0
        self._anim_id: str | None = None
        self._img_ref: ImageTk.PhotoImage | None = None

        self._img_item = self.create_image(0, 0, anchor="nw")
        self._txt_item = self.create_text(width // 2, height // 2, text=text, fill=fg, font=font)
        self._redraw()

        self.bind("<Enter>", lambda _e: self._animate_to(1.0))
        self.bind("<Leave>", lambda _e: self._animate_to(0.0))
        self.bind("<Button-1>", lambda _e: self._command())

    def _redraw(self) -> None:
        cur_fill = lerp_hex(self._fill, self._hover_fill, self._progress)
        self._img_ref = make_rounded_image(
            self._btn_w,
            self._btn_h,
            self._radius,
            fill_hex=cur_fill,
            border_hex=self._border,
            outer_bg_hex=self._bg_outer,
            master=self,
        )
        self.itemconfigure(self._img_item, image=self._img_ref)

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
            self._progress += diff * 0.35
            self._redraw()
            self._anim_id = self.after(16, _step)

        self._anim_id = self.after(16, _step)


class SlimScrollbar(tk.Canvas):
    """Minimalist dark rounded scrollbar that auto-hides when content fits."""

    def __init__(
        self,
        parent: tk.Misc,
        command,
        bg: str = PALETTE["bg_card"],
        thumb: str = "#32323a",
        hover_thumb: str = "#52525b",
        width: int = 10,
    ) -> None:
        super().__init__(
            parent,
            width=width,
            bg=bg,
            highlightthickness=0,
            bd=0,
        )
        self._command = command
        self._bg = bg
        self._thumb_color = thumb
        self._hover_color = hover_thumb
        self._sb_width = width
        self._first = 0.0
        self._last = 1.0
        self._hovered = False
        self._dragging = False
        self._drag_offset = 0.0

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def set(self, first: str | float, last: str | float) -> None:
        """Update thumb position from linked Text widget yscrollcommand."""
        self._first = max(0.0, min(1.0, float(first)))
        self._last = max(0.0, min(1.0, float(last)))
        self._redraw()

    def _thumb_bounds(self) -> tuple[float, float] | None:
        h = self.winfo_height()
        if h <= 1:
            h = self.winfo_reqheight()
        if self._last - self._first >= 0.995 or h <= 16:
            return None
        pad = 4.0
        usable = max(1.0, h - pad * 2)
        thumb_h = max(24.0, (self._last - self._first) * usable)
        max_top = pad + usable - thumb_h
        top = pad + (self._first / max(1e-6, 1.0 - (self._last - self._first))) * (max_top - pad)
        return top, top + thumb_h

    def _redraw(self) -> None:
        self.delete("all")
        bounds = self._thumb_bounds()
        if bounds is None:
            self.configure(cursor="")
            return
        self.configure(cursor="hand2")
        y1, y2 = bounds
        color = self._hover_color if (self._hovered or self._dragging) else self._thumb_color
        x1, x2 = 2, max(4, self._sb_width - 2)
        r = (x2 - x1) / 2.0
        self.create_oval(x1, y1, x2, y1 + r * 2, fill=color, outline="")
        self.create_oval(x1, y2 - r * 2, x2, y2, fill=color, outline="")
        self.create_rectangle(x1, y1 + r, x2, y2 - r, fill=color, outline="")

    def _on_enter(self, _e: tk.Event) -> None:
        self._hovered = True
        self._redraw()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._redraw()

    def _on_press(self, e: tk.Event) -> None:
        bounds = self._thumb_bounds()
        if bounds is None:
            return
        y1, y2 = bounds
        if y1 <= e.y <= y2:
            self._dragging = True
            self._drag_offset = e.y - y1
        else:
            h = max(1, self.winfo_height())
            frac = max(0.0, min(1.0, (e.y - (y2 - y1) / 2.0) / h))
            self._command("moveto", frac)
        self._redraw()

    def _on_drag(self, e: tk.Event) -> None:
        if not self._dragging:
            return
        h = max(1, self.winfo_height())
        bounds = self._thumb_bounds()
        thumb_h = (bounds[1] - bounds[0]) if bounds else 24.0
        usable = max(1.0, h - 8.0 - thumb_h)
        new_top = max(0.0, min(usable, e.y - self._drag_offset - 4.0))
        span = max(1e-6, self._last - self._first)
        frac = (new_top / usable) * max(0.0, 1.0 - span)
        self._command("moveto", frac)

    def _on_release(self, _e: tk.Event) -> None:
        self._dragging = False
        self._redraw()


_INLINE_TOKEN_RE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")


def _configure_text_tags(widget: tk.Text) -> None:
    widget.tag_configure("heading", font=("Segoe UI", 10, "bold"), foreground=PALETTE["text"], spacing1=6, spacing3=3)
    widget.tag_configure("bold", font=("Segoe UI", 9, "bold"), foreground=PALETTE["text"])
    widget.tag_configure("code", font=("Consolas", 9), foreground="#e4e4e7", background="#09090b")
    widget.tag_configure("muted", font=("Segoe UI", 8, "italic"), foreground=PALETTE["text_muted"])


def append_markdown_lines(widget: tk.Text, content: str) -> None:
    """Append lightweight bold/code/bullet formatting to a tk.Text widget."""
    _configure_text_tags(widget)
    lines = content.splitlines()
    for i, raw in enumerate(lines):
        line = raw
        if line.startswith("### ") or line.startswith("## ") or line.startswith("# "):
            widget.insert("end", line.lstrip("# ").strip(), ("heading",))
        else:
            if line.lstrip().startswith("* "):
                indent = len(line) - len(line.lstrip())
                line = (" " * indent) + "• " + line.lstrip()[2:]
            pos = 0
            for match in _INLINE_TOKEN_RE.finditer(line):
                if match.start() > pos:
                    widget.insert("end", line[pos : match.start()])
                tok = match.group(0)
                if tok.startswith("**") and tok.endswith("**"):
                    widget.insert("end", tok[2:-2], ("bold",))
                elif tok.startswith("`") and tok.endswith("`"):
                    widget.insert("end", f" {tok[1:-1]} ", ("code",))
                pos = match.end()
            if pos < len(line):
                widget.insert("end", line[pos:])
        if i + 1 < len(lines):
            widget.insert("end", "\n")


def render_markdown_into_text(widget: tk.Text, content: str) -> None:
    """Render lightweight bold/code/bullet formatting into a read-only tk.Text widget."""
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    append_markdown_lines(widget, content)
    widget.configure(state="disabled")


def insert_user_bubble(widget: tk.Text, message: str, row_width: int = 456) -> None:
    """Embed a snug, anti-aliased rounded right-aligned user bubble inside tk.Text."""
    max_text_w = max(180, min(350, row_width - 96))
    cv = tk.Canvas(widget, bg=PALETTE["bg_card"], highlightthickness=0, bd=0)

    txt_id = cv.create_text(
        14,
        9,
        text=message.strip(),
        anchor="nw",
        width=max_text_w,
        fill=PALETTE["text"],
        font=("Segoe UI", 9),
    )
    bbox = cv.bbox(txt_id) or (14, 9, 80, 25)
    bubble_w = max(60, (bbox[2] - bbox[0]) + 28)
    bubble_h = max(34, (bbox[3] - bbox[1]) + 18)

    img = make_rounded_image(
        bubble_w,
        bubble_h,
        radius=12,
        fill_hex="#24242b",
        border_hex="#363640",
        outer_bg_hex=PALETTE["bg_card"],
        master=widget,
    )
    imgs: list = getattr(widget, "_bubble_imgs", [])
    imgs.append(img)
    widget._bubble_imgs = imgs  # type: ignore[attr-defined]

    cv.configure(width=bubble_w, height=bubble_h)
    bg_id = cv.create_image(0, 0, anchor="nw", image=img)
    cv.tag_lower(bg_id, txt_id)

    def _forward_wheel(e: tk.Event) -> str:
        widget.yview_scroll(int(-1 * (e.delta / 120)), "units")
        return "break"

    cv.bind("<MouseWheel>", _forward_wheel)

    widget.tag_configure("user_row", justify="right", rmargin=6)
    start_idx = widget.index("end-1c")
    widget.window_create("end", window=cv, padx=2, pady=6)
    end_idx = widget.index("end-1c")
    widget.tag_add("user_row", start_idx, end_idx)


def render_chat_transcript(widget: tk.Text, turns: list[tuple[str | None, str]], row_width: int = 456) -> None:
    """Render multi-turn chat history with distinct user bubbles and AI markdown replies."""
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget._bubble_imgs = []  # type: ignore[attr-defined]

    for idx, (user_msg, ai_markdown) in enumerate(turns):
        if user_msg:
            if idx > 0:
                widget.insert("end", "\n")
            insert_user_bubble(widget, user_msg, row_width=row_width)
            widget.insert("end", "\n\n")
        if ai_markdown:
            append_markdown_lines(widget, ai_markdown)
            if idx + 1 < len(turns):
                widget.insert("end", "\n")

    widget.configure(state="disabled")
