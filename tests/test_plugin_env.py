import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.plugin_env import (  # noqa: E402
    ACCESS_OPTION_VARIABLES,
    PLUGIN_OPTION_VARIABLES,
    USER_ENV_FILE,
    clear_unexpanded_plugin_options,
    load_user_env_file,
    missing_access_setting_error,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = REPO_ROOT / ".claude-plugin" / "plugin.json"


def _manifest_env() -> dict[str, str]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return manifest["mcpServers"]["google-workspace"]["env"]


def test_plugin_option_variables_match_the_manifest():
    from_options = {
        name for name, value in _manifest_env().items() if "${user_config." in value
    }

    assert set(PLUGIN_OPTION_VARIABLES) == from_options
    assert set(ACCESS_OPTION_VARIABLES) <= from_options


def test_clear_unexpanded_plugin_options_only_touches_manifest_variables():
    environ = {
        "WORKSPACE_MCP_TOOLS": "${user_config.tools}",
        "WORKSPACE_MCP_PERMISSIONS": " ${user_config.permissions} ",
        "GOOGLE_OAUTH_CLIENT_ID": "id.apps.googleusercontent.com",
        "WORKSPACE_MCP_READ_ONLY": "",
        "WORKSPACE_MCP_TOOL_TIER": "core ${user_config.tool_tier}",
        "WORKSPACE_MCP_BASE_URI": "${user_config.base_uri}",
        "SOME_PATH": "${HOME}/x",
    }

    cleared = clear_unexpanded_plugin_options(environ)

    assert cleared == ["WORKSPACE_MCP_PERMISSIONS", "WORKSPACE_MCP_TOOLS"]
    assert environ == {
        "GOOGLE_OAUTH_CLIENT_ID": "id.apps.googleusercontent.com",
        "WORKSPACE_MCP_READ_ONLY": "",
        "WORKSPACE_MCP_TOOL_TIER": "core ${user_config.tool_tier}",
        "WORKSPACE_MCP_BASE_URI": "${user_config.base_uri}",
        "SOME_PATH": "${HOME}/x",
    }


def test_load_user_env_file_only_fills_gaps(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "WORKSPACE_MCP_PERMISSIONS=gmail:readonly\nUSER_GOOGLE_EMAIL=file@example.com\n"
    )
    environ = {"USER_GOOGLE_EMAIL": "host@example.com"}

    assert load_user_env_file(env_file, environ) == env_file
    assert environ == {
        "WORKSPACE_MCP_PERMISSIONS": "gmail:readonly",
        "USER_GOOGLE_EMAIL": "host@example.com",
    }


def test_load_user_env_file_missing_returns_none(tmp_path):
    environ: dict[str, str] = {}

    assert load_user_env_file(tmp_path / "missing.env", environ) is None
    assert environ == {}


NO_ACCESS_SETTING = dict(tools=None, tool_tier=None, read_only=False, permissions=None)


@pytest.mark.parametrize(
    "setting",
    [
        {"tools": ["gmail"]},
        {"tool_tier": "core"},
        {"read_only": True},
        {"permissions": ["gmail:readonly"]},
    ],
)
def test_access_option_placeholder_is_fine_when_another_setting_replaces_it(setting):
    settings = {**NO_ACCESS_SETTING, **setting}

    assert (
        missing_access_setting_error(["WORKSPACE_MCP_PERMISSIONS"], **settings) is None
    )


def test_access_option_placeholder_without_replacement_stops_startup():
    error = missing_access_setting_error(
        ["GOOGLE_OAUTH_CLIENT_ID", "WORKSPACE_MCP_PERMISSIONS"], **NO_ACCESS_SETTING
    )

    assert error is not None
    assert "unexpanded" in error
    assert "full scopes" in error
    assert str(USER_ENV_FILE) in error


@pytest.mark.parametrize("cleared", [[], ["GOOGLE_OAUTH_CLIENT_ID"]])
def test_other_unexpanded_options_do_not_need_an_access_setting(cleared):
    assert missing_access_setting_error(cleared, **NO_ACCESS_SETTING) is None


def _start_main_as_a_host_without_plugin_options(home: Path):
    """Run main() with the plugin manifest's environment, as Copilot passes it."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("WORKSPACE_MCP_", "GOOGLE_"))
    }
    env.update(_manifest_env())
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        MCP_ENABLE_OAUTH21="false",
        WORKSPACE_MCP_STATELESS_MODE="false",
    )
    # Keep a developer's repository .env out of the child; the user file is read
    # without load_dotenv, so it still applies.
    script = (
        "import os, sys\n"
        "import dotenv\n"
        "dotenv.load_dotenv = lambda *args, **kwargs: False\n"
        "import main\n"
        "sys.argv = ['main.py']\n"
        "def stop_after_checks(transport):\n"
        "    assert os.environ['WORKSPACE_MCP_PERMISSIONS'] == 'gmail:readonly'\n"
        "    assert 'WORKSPACE_MCP_TOOLS' not in os.environ\n"
        "    sys.exit(0)\n"
        "main.validate_streamable_http_auth = stop_after_checks\n"
        "main.main()\n"
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_server_starts_when_the_user_file_sets_the_access_option(tmp_path):
    config_dir = tmp_path / ".config" / "google-workspace-mcp"
    config_dir.mkdir(parents=True)
    (config_dir / ".env").write_text("WORKSPACE_MCP_PERMISSIONS=gmail:readonly\n")

    result = _start_main_as_a_host_without_plugin_options(tmp_path)

    assert result.returncode == 0, result.stderr
    assert "invalid WORKSPACE_MCP" not in result.stderr


def test_server_refuses_full_access_when_nothing_replaces_the_placeholders(tmp_path):
    result = _start_main_as_a_host_without_plugin_options(tmp_path)

    assert result.returncode == 1
    assert "full scopes" in result.stderr
