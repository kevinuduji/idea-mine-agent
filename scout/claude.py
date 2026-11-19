"""Claude Code on Kevin's Claude subscription, for structured JSON answers (no API key, no API bill).

Needs CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`) and the `claude` CLI. Every call runs in an empty
temporary directory, so no CLAUDE.md, hooks or MCP config get picked up, and the payload goes in on stdin.
"""
import json
import os
import shutil
import subprocess
import tempfile

MODEL = os.environ.get("FLAGS_MODEL", "sonnet")


def available():
    return bool(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "").strip()) and bool(shutil.which("claude"))


def ask_json(prompt, schema, payload, model=None, timeout=600, max_turns=4):
    """Run `claude -p prompt` with payload on stdin and return its structured output (a dict matching schema)."""
    if not shutil.which("claude"):
        raise RuntimeError("claude CLI not installed")
    cmd = ["claude", "-p", prompt, "--output-format", "json", "--json-schema", json.dumps(schema),
           "--model", model or MODEL, "--max-turns", str(max_turns), "--permission-mode", "dontAsk"]
    env = os.environ.copy()
    # A token copied from a terminal can pick up a line break where the line wrapped; tokens have no whitespace.
    env["CLAUDE_CODE_OAUTH_TOKEN"] = "".join(env.get("CLAUDE_CODE_OAUTH_TOKEN", "").split())
    stdin = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env)
    try:
        out = json.loads(r.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"claude exited {r.returncode}: {(r.stdout or r.stderr)[-300:]}")
    so = out.get("structured_output")
    if r.returncode != 0 or not so:
        raise RuntimeError(f"claude exited {r.returncode}: {str(out.get('result'))[:300]}")
    return so
