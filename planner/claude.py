"""Claude Code in headless mode with the user's subscription: `claude -p` + CLAUDE_CODE_OAUTH_TOKEN, no API key.

No tools and no MCP: the context is built by the planner and passed in the prompt; the answer is structured JSON
(--json-schema). Returns None if Claude does not answer (token, limits, timeout): the caller has a fallback.
"""
import json
import subprocess

from . import config


class ClaudeError(Exception):
    pass


def ask(system: str, prompt: str, schema: dict, timeout: int | None = None) -> dict:
    """The structured answer, or ClaudeError."""
    if not config.CLAUDE_ENABLED:
        raise ClaudeError("Claude disattivato (CLAUDE_ENABLED=0)")
    cmd = [config.CLAUDE_BIN, "-p", "--output-format", "json", "--tools", "", "--no-session-persistence",
           "--strict-mcp-config", "--setting-sources", "", "--system-prompt", system,
           "--json-schema", json.dumps(schema)]
    if config.CLAUDE_MODEL:
        cmd += ["--model", config.CLAUDE_MODEL]
    try:
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                           timeout=timeout or config.CLAUDE_TIMEOUT, cwd=str(_workdir()))
    except FileNotFoundError:
        raise ClaudeError("comando claude non trovato")
    except subprocess.TimeoutExpired:
        raise ClaudeError("claude non ha risposto in tempo")
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise ClaudeError(f"risposta non valida (exit {r.returncode}): {(r.stderr or r.stdout)[:300]}")
    if out.get("is_error") or out.get("subtype") != "success":
        raise ClaudeError(f"errore di claude: {str(out.get('result') or out.get('subtype'))[:300]}")
    data = out.get("structured_output")
    if not isinstance(data, dict):
        try:
            data = json.loads(out.get("result") or "")
        except ValueError:
            raise ClaudeError("claude non ha restituito il JSON richiesto")
    return data


def _workdir():
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    return config.STATE_DIR
