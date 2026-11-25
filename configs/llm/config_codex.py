#!/usr/bin/env -S uv run
# /// script
# dependencies = [
#   "tomlkit",
#   "typer",
# ]
# ///

import json
import subprocess
from pathlib import Path
import tomlkit
import typer


CONFIG_PATH = Path.home() / ".codex/config.toml"


def _default_model() -> str:
    gateways = Path.home() / ".config/llm/gateways.local.json"
    if gateways.exists():
        model = json.loads(gateways.read_text()).get("codex", {}).get("default_model")
        if model:
            return model
    return "gpt-5-codex"


DEFAULT_MODEL = _default_model()
DEFAULT_REASONING_EFFORT = "xhigh"
DEFAULT_SERVICE_TIER = "fast"
DEFAULT_STATUS_LINE = [
    "model-with-reasoning",
    "current-dir",
    "context-remaining",
    "context-window-size",
    "five-hour-limit",
    "weekly-limit",
    "total-input-tokens",
    "total-output-tokens",
]
app = typer.Typer(add_completion=False)


def get_cred(field, fname="gpt.gpg"):
    """Read one credential field via the shared `get-cred` helper."""
    result = subprocess.run(
        ["get-cred", field, fname],
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


def load_config():
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)

    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r") as f:
            doc = tomlkit.parse(f.read())
    else:
        doc = tomlkit.document()
    return doc


def write_config(doc):
    with open(CONFIG_PATH, "w") as f:
        f.write(tomlkit.dumps(doc))
    print(f"Updated {CONFIG_PATH}")


def ensure_common_config(doc):
    doc["model"] = doc.get("model", DEFAULT_MODEL)
    doc["model_reasoning_effort"] = doc.get(
        "model_reasoning_effort",
        DEFAULT_REASONING_EFFORT,
    )
    doc["project_doc_fallback_filenames"] = ["GEMINI.md"]
    doc["service_tier"] = DEFAULT_SERVICE_TIER

    # Ensure [sandbox_workspace_write] exists and enable network access
    if "sandbox_workspace_write" not in doc:
        doc["sandbox_workspace_write"] = tomlkit.table()
    doc["sandbox_workspace_write"]["network_access"] = True

    # Ensure [model_providers] exists
    if "model_providers" not in doc:
        doc["model_providers"] = tomlkit.table()


def ensure_tui_config(doc):
    if "tui" not in doc:
        doc["tui"] = tomlkit.table()
    doc["tui"]["status_line"] = DEFAULT_STATUS_LINE
    doc["tui"]["status_line_use_colors"] = True
    if "notice" not in doc:
        doc["notice"] = tomlkit.table()
    doc["notice"].setdefault("hide_rate_limit_model_nudge", True)


def ensure_hooks_feature(doc):
    if "features" not in doc:
        doc["features"] = tomlkit.table()
    doc["features"].pop("codex_hooks", None)
    doc["features"]["hooks"] = True
    # Codex 0.169+ defaults daemon_auto_start=true (a single shared background
    # `codex app-server --managed-daemon` across all TUI windows), which breaks
    # TMA in three ways:
    # 1. Hooks (wrapper/codex/hook.sh) are spawned by the shared daemon and
    #    inherit the first window's $TMUX_PANE, routing every pane's running /
    #    idle / unread transitions to that first pane.
    # 2. The shared daemon holds all rollout-*.jsonl fds while TUI client
    #    processes hold none, breaking per-pane /proc/$ai_pid/fd session UUID
    #    lookup (wrapper/codex/session.sh: fork, history, retire, respawn).
    # 3. One daemon has one config and process env, whereas conf-llm / codexr
    #    isolates model_provider (-c) and API keys per pane/session.
    doc["features"]["daemon_auto_start"] = False


def update_config_toml_for_api():
    doc = load_config()
    ensure_common_config(doc)
    ensure_tui_config(doc)
    ensure_hooks_feature(doc)

    # Set top-level fields
    doc["model_provider"] = "azure"

    # Update [model_providers.azure]
    azure = tomlkit.table()
    azure["name"] = "Azure OpenAI"

    # Ensure base_url ends with /openai/v1
    base_url = get_cred("base").rstrip("/")
    if not base_url.endswith("/openai/v1"):
        base_url = f"{base_url}/openai/v1"

    azure["base_url"] = base_url
    azure["env_key"] = "AZURE_OPENAI_API_KEY"
    azure["wire_api"] = "responses"

    doc["model_providers"]["azure"] = azure

    # Optional extra provider (xyz). Convention in ~/deploy/keys/gpt.gpg:
    #   Linux: line 4 = xyz api_base, line 5 = xyz api_key
    #   macOS: line 6 = xyz api_base, line 7 = xyz api_key
    xyz_base = get_cred("xyz_base")
    xyz_key = get_cred("xyz_key")

    if xyz_base:
        xyz_provider = tomlkit.table()
        xyz_provider["name"] = "xyz"
        xyz_base_url = xyz_base.rstrip("/")
        if not xyz_base_url.endswith("/v1"):
            xyz_base_url = f"{xyz_base_url}/v1"
        xyz_provider["base_url"] = xyz_base_url
        xyz_provider["env_key"] = "XYZ_API_KEY"
        xyz_provider["wire_api"] = "responses"
        doc["model_providers"]["xyz"] = xyz_provider

    # Store additional key under a separate section (Codex ignores unknown sections).
    # This is mainly for local tooling that wants a single config entry point.
    if xyz_key:
        if "xyz" not in doc:
            doc["xyz"] = tomlkit.table()
        doc["xyz"]["api_key"] = xyz_key
        if xyz_base:
            doc["xyz"]["api_base"] = xyz_base

    write_config(doc)


def update_config_toml_for_login():
    doc = load_config()
    ensure_common_config(doc)
    ensure_tui_config(doc)
    ensure_hooks_feature(doc)
    doc["model_provider"] = "openai"
    write_config(doc)
    print("Default provider switched to Codex login. Run `codex login` if needed.")


def apply_provider_neutral_defaults():
    doc = load_config()
    ensure_common_config(doc)
    ensure_tui_config(doc)
    ensure_hooks_feature(doc)
    write_config(doc)


def enable_hooks_feature():
    doc = load_config()
    ensure_hooks_feature(doc)
    write_config(doc)


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context):
    """Configure ~/.codex/config.toml for API mode or Codex account login."""
    if ctx.invoked_subcommand is None:
        update_config_toml_for_api()


@app.command()
def api():
    """Use the existing Azure API-based Codex setup."""
    update_config_toml_for_api()


@app.command()
def login():
    """Switch the default provider back to the built-in Codex/ChatGPT login."""
    update_config_toml_for_login()


@app.command()
def defaults():
    """Apply provider-neutral Codex defaults, including the TUI status line."""
    apply_provider_neutral_defaults()


@app.command()
def hooks():
    """Enable Codex lifecycle hooks without changing provider settings."""
    enable_hooks_feature()


if __name__ == "__main__":
    app()
