import pytest

try:
    from planner import config
except ImportError:          # the `todo` command alone: no server packages
    config = None


@pytest.fixture(autouse=True)
def _isolated_planner(tmp_path, monkeypatch):
    """No real Claude, no scheduler, no MCP, state and vault in a temporary folder."""
    if config is None:
        return
    monkeypatch.setattr(config, "CLAUDE_ENABLED", False)
    monkeypatch.setattr(config, "SCHEDULER", False)
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(config, "TODO_FILE", tmp_path / "todo.txt")
    monkeypatch.setattr(config, "VAULT_DIR", tmp_path / "vault")
    for k in ("MCP_HEALTH_URL", "MCP_TIME_URL"):
        monkeypatch.setattr(config, k, "")
