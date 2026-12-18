"""Settings for hosts that start the plugin's server without filling in plugin options.

``.claude-plugin/plugin.json`` fills the server's environment from Claude Code
plugin options such as ``${user_config.permissions}``. GitHub Copilot CLI and
the VS Code agent host start the same server but have no plugin options, so
they pass these placeholders on unexpanded. This module lets such a host supply
the settings from a user file instead, without weakening any check: the access
settings must still be chosen explicitly.
"""

import os
import re
from collections.abc import MutableMapping
from pathlib import Path
from typing import Optional

from dotenv import dotenv_values

USER_ENV_FILE = Path("~/.config/google-workspace-mcp/.env")

# Every variable that the plugin manifest fills from a plugin option;
# tests/test_plugin_env.py keeps this list in sync with the manifest.
PLUGIN_OPTION_VARIABLES = (
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "WORKSPACE_MCP_HTTP_PORT",
    "WORKSPACE_MCP_PERMISSIONS",
    "WORKSPACE_MCP_READ_ONLY",
    "WORKSPACE_MCP_TOOLS",
    "WORKSPACE_MCP_TOOL_TIER",
)

# The options that narrow what the server can do. Left unset, the server loads
# every tool with full scopes.
ACCESS_OPTION_VARIABLES = (
    "WORKSPACE_MCP_PERMISSIONS",
    "WORKSPACE_MCP_READ_ONLY",
    "WORKSPACE_MCP_TOOLS",
    "WORKSPACE_MCP_TOOL_TIER",
)

_UNEXPANDED_OPTION = re.compile(r"\$\{user_config\.[A-Za-z0-9_]+\}")


def clear_unexpanded_plugin_options(
    environ: MutableMapping[str, str] = os.environ,
) -> list[str]:
    """Unset plugin option variables whose whole value is an unexpanded placeholder.

    Only the variables the plugin manifest fills are considered; every other
    variable is left alone. Returns the cleared names, sorted.
    """
    cleared = sorted(
        name
        for name in PLUGIN_OPTION_VARIABLES
        if _UNEXPANDED_OPTION.fullmatch(environ.get(name, "").strip())
    )
    for name in cleared:
        del environ[name]
    return cleared


def load_user_env_file(
    path: Path = USER_ENV_FILE,
    environ: MutableMapping[str, str] = os.environ,
) -> Optional[Path]:
    """Add the variables of the user's settings file that are not set yet.

    A variable that is already set always wins, so the file only fills gaps.
    Returns the file that was read, or None when it does not exist.
    """
    resolved = path.expanduser()
    if not resolved.is_file():
        return None
    for name, value in dotenv_values(resolved).items():
        if value is not None:
            environ.setdefault(name, value)
    return resolved


def missing_access_setting_error(
    cleared: list[str],
    *,
    tools: Optional[list[str]],
    tool_tier: Optional[str],
    read_only: bool,
    permissions: Optional[list[str]],
) -> Optional[str]:
    """Explain why startup must stop, or return None when it may continue.

    An access option that arrived as an unexpanded placeholder must be replaced
    by an explicit setting. Otherwise ignoring the placeholder would silently
    start the server with every tool and full scopes.
    """
    unexpanded = [name for name in cleared if name in ACCESS_OPTION_VARIABLES]
    if not unexpanded:
        return None
    if tools is not None or tool_tier is not None or read_only or permissions:
        return None
    return (
        "Error: this host leaves the plugin's access options unexpanded, and no "
        "access setting replaces them, so the server would start with every tool "
        "and full scopes. Set WORKSPACE_MCP_PERMISSIONS, WORKSPACE_MCP_TOOLS, "
        f"WORKSPACE_MCP_TOOL_TIER or WORKSPACE_MCP_READ_ONLY in {USER_ENV_FILE} "
        "(WORKSPACE_MCP_TOOL_TIER=complete keeps every tool)."
    )
