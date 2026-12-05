"""One place for every Claude request Clipper makes.

Two ways to reach Claude:
1. an Anthropic API key (Settings -> Keys) - pay per use with API credits;
2. no key: Claude Code on this PC, signed in with your Claude plan (Pro/Max). Clipper runs it headless
   (`claude -p`, no tools except reading its own frame images) so requests use your plan instead of API credits.
   Sign in once with:  claude auth login
"""
from __future__ import annotations

import base64
import glob
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

MODEL = "claude-opus-5-5"
_cli_cache: dict = {"t": 0.0, "path": None, "ok": False}


# ---------------------------------------------------------------- backends ----

def has_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def find_cli() -> str | None:
    """Claude Code: CLIPPER_CLAUDE_CLI, `claude` on PATH, or the copy bundled with the Claude desktop app."""
    cands = [os.environ.get("CLIPPER_CLAUDE_CLI"), shutil.which("claude"),
             str(Path.home() / ".local" / "bin" / "claude.exe")]
    la = os.environ.get("LOCALAPPDATA", "")
    bundled = glob.glob(os.path.join(la, "Claude-Data", "*", "claude-code", "*", "*", "claude.exe"))
    bundled += glob.glob(os.path.join(os.environ.get("APPDATA", ""), "Claude", "claude-code", "*", "claude.exe"))
    cands += sorted(bundled, key=os.path.getmtime, reverse=True)
    return next((c for c in cands if c and os.path.isfile(c)), None)


def cli_status(refresh: bool = False) -> dict:
    """{'path': ..., 'logged_in': bool}. Cached for a minute (the check starts a process)."""
    c = _cli_cache
    if refresh or time.time() - c["t"] > 60:
        path, ok = find_cli(), False
        if path:
            try:
                r = subprocess.run([path, "auth", "status"], capture_output=True, timeout=30,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                ok = bool(json.loads(r.stdout.decode("utf-8", "replace") or "{}").get("loggedIn"))
            except Exception:  # noqa: BLE001
                ok = False
        c.update(t=time.time(), path=path, ok=ok)
    return {"path": c["path"], "logged_in": c["ok"]}


def backend() -> str | None:
    if has_key():
        return "api"
    if os.environ.get("CLIPPER_NO_CLI") != "1" and cli_status()["logged_in"]:
        return "plan"
    return None


def available() -> bool:
    return backend() is not None


class NoAI(RuntimeError):
    pass


NO_AI_MSG = ("No AI connected. Either sign Claude Code in with your Claude plan (free with your subscription: "
             "Settings → AI) or add an Anthropic API key.")


# ------------------------------------------------------------------- ask ----

def ask(system: str, content, schema: dict | None = None, effort: str = "medium", max_tokens: int = 8000,
        model: str | None = None):
    """content: a string, a list of content blocks (text / base64 images), or a list of chat messages.
    Returns parsed JSON when a schema is given, else text."""
    b = backend()
    if b is None:
        raise NoAI(NO_AI_MSG)
    model = model or os.environ.get("CLIPPER_MODEL") or MODEL
    if b == "api":
        return _ask_api(system, content, schema, effort, max_tokens, model)
    return _ask_cli(system, content, schema, effort, model)


def _messages(content) -> list[dict]:
    if isinstance(content, list) and content and isinstance(content[0], dict) and "role" in content[0]:
        return content
    return [{"role": "user", "content": content}]


def _ask_api(system, content, schema, effort, max_tokens, model):
    import anthropic

    cfg: dict = {"effort": effort}
    if schema:
        cfg["format"] = {"type": "json_schema", "schema": schema}
    with anthropic.Anthropic().beta.messages.stream(
        model=model, max_tokens=max_tokens, system=system, messages=_messages(content),
        output_config=cfg, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
    ) as stream:
        resp = stream.get_final_message()
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request.")
    text = "".join(blk.text for blk in resp.content if blk.type == "text")
    return json.loads(text) if schema else text


def _ask_cli(system, content, schema, effort, model):
    cli = cli_status()["path"]
    work = Path(tempfile.mkdtemp(prefix="clipper_ai_"))
    try:
        parts, images = [], 0
        msgs = _messages(content)
        chat = len(msgs) > 1
        for m in msgs:
            blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": str(m["content"])}]
            text = []
            for blk in blocks:
                if blk.get("type") == "image":
                    images += 1
                    f = work / f"image_{images:02d}.jpg"
                    f.write_bytes(base64.b64decode(blk["source"]["data"]))
                    text.append(f"[image {images}: {f.name}]")
                elif blk.get("type") == "text":
                    text.append(blk["text"])
            body = "\n".join(text)
            parts.append(f"{'User' if m['role'] == 'user' else 'Assistant'}: {body}" if chat else body)
        prompt = "\n\n".join(parts)
        if chat:
            prompt = "Conversation so far (answer the last User message):\n\n" + prompt
        if images:
            prompt = (f"First read every image file listed below with the Read tool ({images} files in the current "
                      "folder); they are part of the input.\n\n" + prompt)
        (work / "system.txt").write_text(system, encoding="utf-8")
        cmd = [cli, "-p", "--output-format", "json", "--model", model, "--effort", effort,
               "--system-prompt-file", str(work / "system.txt"), "--no-session-persistence",
               "--strict-mcp-config", "--disable-slash-commands", "--max-turns", str(images + 4)]
        if images:
            cmd += ["--tools", "Read", "--allowedTools", "Read"]
        else:
            cmd += ["--tools", ""]
        if schema:
            cmd += ["--json-schema", json.dumps(schema)]
        env = {**os.environ}
        env.pop("ANTHROPIC_API_KEY", None)
        r = subprocess.run(cmd, input=prompt.encode("utf-8"), capture_output=True, cwd=work, env=env,
                           timeout=900, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = r.stdout.decode("utf-8", "replace").strip()
        try:
            res = json.loads(out.splitlines()[-1] if out else "{}")
        except json.JSONDecodeError:
            raise RuntimeError("Claude Code gave an unreadable answer: " + (out or r.stderr.decode("utf-8", "replace"))[:300])
        if res.get("is_error"):
            msg = str(res.get("result") or res.get("terminal_reason") or "unknown error")
            if "login" in msg.lower():
                _cli_cache["t"] = 0
            raise RuntimeError("Claude Code: " + msg[:300])
        if schema:
            if isinstance(res.get("structured_output"), dict):
                return res["structured_output"]
            txt = str(res.get("result") or "").strip().strip("`")
            txt = txt[txt.find("{"): txt.rfind("}") + 1]
            return json.loads(txt)
        return str(res.get("result") or "")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def login() -> None:
    """Open Claude Code's sign-in (browser) in a console window. The user signs in themselves."""
    cli = find_cli()
    if not cli:
        raise RuntimeError("Claude Code isn't installed on this PC (install the Claude desktop app or Claude Code).")
    subprocess.Popen(["cmd", "/c", "start", "Claude sign-in", "cmd", "/k", cli, "auth", "login"])
    _cli_cache["t"] = 0
