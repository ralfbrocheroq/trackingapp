import json
import os

# Overridable so you can run an Admin client and an Employee client on the
# same machine at the same time (e.g. for local testing) without them
# fighting over the same config.json. Leave unset for normal use.
CONFIG_DIR = os.environ.get("WATCHTOWER_CONFIG_DIR", os.path.join(os.path.expanduser("~"), ".watchtower"))
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULTS = {
    "mode": None,            # "admin" | "employee"
    "server_url": None,      # e.g. "http://123.45.67.89:4000"
    "admin_token": None,     # set after admin logs in (short-lived JWT)
    "employee_name": None,   # set during employee setup
    "agent_token": None,     # set during employee setup (long-lived)
}


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        return dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r") as f:
            data = json.load(f)
        merged = dict(DEFAULTS)
        merged.update(data)
        return merged
    except (json.JSONDecodeError, OSError):
        return dict(DEFAULTS)


def save_config(config: dict) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2)


def update_config(**kwargs) -> dict:
    config = load_config()
    config.update(kwargs)
    save_config(config)
    return config


def is_configured(config: dict) -> bool:
    """True once the app knows its mode and server -- used to decide whether to show mode-select on launch."""
    if not config.get("mode") or not config.get("server_url"):
        return False
    if config["mode"] == "employee" and not config.get("agent_token"):
        return False
    return True