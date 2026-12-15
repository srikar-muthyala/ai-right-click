"""Hybrid AI context analyzer returning explanations, copyable snippets, and safe apply actions."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from .config import AppConfig, model_supports_vision
from .context_capture import DesktopContext

SYSTEM_PROMPT = """You are AI Right Click, a concise, practical Windows desktop assistant.
Analyze the user's app context, selected text (if any), and screenshot (if attached), and respond with EXACTLY ONE JSON object:

{
  "title": "Short 3-7 word heading",
  "explanation": "Clear explanation in 2-5 short sentences or bullet points.",
  "solution": "Concrete steps or recommended fix (empty string if not applicable).",
  "copy_snippet": "Exact command, code fix, or text the user can copy with 1 click (empty string if none).",
  "apply_mode": "none | replace_selection | paste_text | run_command | open_url",
  "apply_payload": "Exact text/command/URL to apply (empty string if apply_mode is none).",
  "apply_label": "Short button label like 'Paste fixed code' or 'Run command in PowerShell'"
}

Rules:
1. Return ONLY raw JSON (no markdown code fences outside the JSON).
2. Whenever there is a command, CLI fix, or code snippet, ALWAYS put the exact command/code in "copy_snippet" (with no surrounding quotes/backticks).
3. Whenever "copy_snippet" is a command or code/text fix that can be pasted into the active terminal or editor, set "apply_mode" to "paste_text", "apply_payload" to that exact command/code, and "apply_label" to "Paste Fix" (never include a trailing newline so the user can review and press Enter).
4. Use "run_command" only if explicitly asked to launch a separate PowerShell window; otherwise prefer "paste_text" or "none".
5. Never invent file paths or claim something was run; be direct and accurate.
"""


@dataclass
class AnalysisResult:
    """Structured AI response displayed in the popup card."""

    backend_name: str
    title: str
    explanation: str
    solution: str = ""
    copy_snippet: str = ""
    apply_mode: str = "none"  # none | replace_selection | paste_text | run_command | open_url
    apply_payload: str = ""
    apply_label: str = ""


def build_analysis_prompt(
    ctx: DesktopContext,
    action_id: str,
    custom_question: str = "",
    history: list[tuple[str, str]] | None = None,
) -> str:
    """Construct the task prompt from captured window/selection context and optional history."""
    action_instructions = {
        "find_solution": "Diagnose the error or issue, explain why it happens, and provide a concrete fix.",
        "explain_selection": "Explain clearly what the selected text/code/command means and does.",
        "summarize": "Summarize the key points clearly and concisely.",
        "explain_window": "Explain what this application window is showing, its purpose, and anything important on screen.",
        "next_steps": "Suggest the most helpful next actions based on what is currently shown in this window.",
        "custom_ask": f"Answer the user's specific question: {custom_question.strip()}",
    }
    task_line = action_instructions.get(action_id, "Help the user with this context.")
    sel_block = ctx.selected_text if ctx.selected_text else "(no text selected)"

    hist_block = ""
    if history:
        turns = []
        for idx, (user_q, ai_a) in enumerate(history[-6:], start=1):
            turns.append(f"[Turn {idx}] User: {user_q}\nAssistant: {ai_a}")
        hist_block = "\n\nPrevious conversation:\n" + "\n\n".join(turns)

    return (
        f"Requested action: {task_line}\n"
        f"App: {ctx.process_name} ({ctx.app_category})\n"
        f"Window title: {ctx.window_title or '(untitled)'}\n"
        f"Detected context kind: {ctx.context_kind}\n\n"
        f"Selected text:\n{sel_block}"
        f"{hist_block}\n\n"
        "Respond with the single JSON object."
    )


def parse_analysis_json(raw_text: str, backend_name: str) -> AnalysisResult:
    """Parse model JSON output gracefully, falling back to plain text if needed."""
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)

    data: dict | None = None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            data = obj
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(text[start : end + 1])
                if isinstance(obj, dict):
                    data = obj
            except json.JSONDecodeError:
                data = None

    if data is None:
        return AnalysisResult(
            backend_name=backend_name,
            title="AI Explanation",
            explanation=raw_text.strip() or "(empty response)",
        )

    apply_mode = str(data.get("apply_mode") or "none").strip().lower()
    if apply_mode not in ("none", "replace_selection", "paste_text", "run_command", "open_url"):
        apply_mode = "none"

    solution_str = str(data.get("solution") or "")
    copy_snippet = str(data.get("copy_snippet") or "").strip()
    apply_payload = str(data.get("apply_payload") or "").strip()
    apply_label = str(data.get("apply_label") or "").strip()

    # Fallback: extract backticked/quoted command from solution if model omitted copy_snippet
    if not copy_snippet and solution_str:
        m_fence = re.search(r"```[a-zA-Z]*\n([\s\S]+?)```", solution_str)
        if m_fence:
            copy_snippet = m_fence.group(1).strip()
        else:
            m_tick = re.search(r"[`']([^`'\n]{3,120})[`']", solution_str)
            if m_tick:
                copy_snippet = m_tick.group(1).strip()

    if copy_snippet and apply_mode == "none":
        apply_mode = "paste_text"
        apply_payload = copy_snippet
        apply_label = apply_label or "Paste Fix"

    if apply_mode in ("paste_text", "replace_selection") and apply_payload:
        apply_payload = apply_payload.rstrip("\r\n")

    return AnalysisResult(
        backend_name=backend_name,
        title=str(data.get("title") or "AI Assistant"),
        explanation=str(data.get("explanation") or ""),
        solution=solution_str,
        copy_snippet=copy_snippet,
        apply_mode=apply_mode,
        apply_payload=apply_payload,
        apply_label=apply_label,
    )


def list_ollama_models(base_url: str = "http://localhost:11434") -> list[str]:
    """Return locally installed Ollama models, or [] if Ollama is unreachable."""
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get(f"{base_url.rstrip('/')}/api/tags")
            resp.raise_for_status()
            models = resp.json().get("models", [])
            return [str(m.get("name", "")) for m in models if m.get("name")]
    except Exception:
        return []


def _call_gemini(cfg: AppConfig, prompt: str, ctx: DesktopContext, include_image: bool) -> AnalysisResult:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=cfg.gemini_api_key)
    contents: list = []
    if include_image:
        contents.append(types.Part.from_bytes(data=ctx.jpeg_bytes, mime_type="image/jpeg"))
    contents.append(prompt)

    resp = client.models.generate_content(
        model=cfg.gemini_model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.2,
            response_mime_type="application/json",
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        ),
    )
    return parse_analysis_json(resp.text or "{}", f"Gemini ({cfg.gemini_model})")


def _call_openai(cfg: AppConfig, prompt: str, ctx: DesktopContext, include_image: bool) -> AnalysisResult:
    from openai import OpenAI

    kwargs = {"api_key": cfg.openai_api_key}
    if cfg.openai_base_url:
        kwargs["base_url"] = cfg.openai_base_url
    client = OpenAI(**kwargs)

    user_content: list[dict] | str
    if include_image:
        user_content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{ctx.base64_jpeg}"}},
        ]
    else:
        user_content = prompt

    resp = client.chat.completions.create(
        model=cfg.openai_model,
        temperature=0.2,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
    )
    return parse_analysis_json(resp.choices[0].message.content or "{}", f"OpenAI ({cfg.openai_model})")


def _call_ollama(cfg: AppConfig, prompt: str, ctx: DesktopContext, model: str) -> AnalysisResult:
    has_vision = model_supports_vision(model)
    msg: dict = {"role": "user", "content": prompt}
    if has_vision:
        msg["images"] = [ctx.base64_jpeg]

    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.2},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            msg,
        ],
    }
    with httpx.Client(timeout=90.0) as client:
        resp = client.post(f"{cfg.ollama_base_url}/api/chat", json=payload)
        resp.raise_for_status()
        raw = str(resp.json().get("message", {}).get("content", "{}"))
    return parse_analysis_json(raw, f"Ollama ({model})")


def analyze_context(
    cfg: AppConfig,
    ctx: DesktopContext,
    action_id: str,
    custom_question: str = "",
    history: list[tuple[str, str]] | None = None,
) -> AnalysisResult:
    """Route the context analysis to Gemini, OpenAI, or Local Ollama."""
    prompt = build_analysis_prompt(
        ctx,
        action_id,
        custom_question=custom_question,
        history=history,
    )
    needs_vision = (not ctx.selected_text) or action_id == "explain_window"
    choice = (cfg.backend or "auto").lower()

    if choice == "gemini":
        if not cfg.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not set in .env.")
        return _call_gemini(cfg, prompt, ctx, include_image=True)

    if choice == "openai":
        if not cfg.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is not set in .env.")
        return _call_openai(cfg, prompt, ctx, include_image=True)

    if choice == "ollama":
        installed = list_ollama_models(cfg.ollama_base_url)
        model = cfg.ollama_model
        if installed and model not in installed:
            model = installed[0]
        if needs_vision and not model_supports_vision(model):
            vision_pick = next((m for m in installed if model_supports_vision(m)), None)
            if vision_pick:
                model = vision_pick
            elif not ctx.selected_text:
                raise RuntimeError(
                    f"Ollama model '{model}' is text-only and no text was selected. "
                    "Select text/error first, pull a vision model (e.g. ollama pull qwen2.5vl), or switch Backend to auto/gemini."
                )
        return _call_ollama(cfg, prompt, ctx, model=model)

    # Hybrid auto mode:
    # - Prefer local Ollama for selected text/error if no cloud key is set
    # - Prefer Cloud Vision (Gemini/OpenAI) when explaining windows or when configured
    if cfg.gemini_api_key and (needs_vision or not list_ollama_models(cfg.ollama_base_url)):
        return _call_gemini(cfg, prompt, ctx, include_image=True)
    if cfg.openai_api_key and (needs_vision or not list_ollama_models(cfg.ollama_base_url)):
        return _call_openai(cfg, prompt, ctx, include_image=True)

    installed = list_ollama_models(cfg.ollama_base_url)
    if installed:
        if needs_vision:
            vision_pick = next((m for m in installed if model_supports_vision(m)), None)
            if vision_pick:
                return _call_ollama(cfg, prompt, ctx, model=vision_pick)
            if cfg.gemini_api_key:
                return _call_gemini(cfg, prompt, ctx, include_image=True)
            if cfg.openai_api_key:
                return _call_openai(cfg, prompt, ctx, include_image=True)
            raise RuntimeError(
                "No vision backend available to inspect a whole window without selected text. "
                "Add GEMINI_API_KEY in .env or pull an Ollama vision model."
            )
        chosen = cfg.ollama_model if cfg.ollama_model in installed else installed[0]
        return _call_ollama(cfg, prompt, ctx, model=chosen)

    if cfg.gemini_api_key:
        return _call_gemini(cfg, prompt, ctx, include_image=True)
    if cfg.openai_api_key:
        return _call_openai(cfg, prompt, ctx, include_image=True)

    raise RuntimeError("No AI backend available. Start Ollama or set GEMINI_API_KEY / OPENAI_API_KEY in .env.")
