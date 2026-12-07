"""
This is where every part of the app reads its settings from.

Order (the later one wins):
1. DEFAULTS below
2. settings.json in the user's data folder (written by the first run pop-up of the installed app)
3. .env in the project folder
4. environment variables in the terminal

The setting names are the same as in .env.example.
"""

import json
import os
import sys
from pathlib import Path

APP_NAME = "PriceChangeExplainer"

#CONSTANT CONFIG
DEFAULTS = {
    "LLM_PROVIDER": "openai",          # openai (any OpenAI compatible API) or stub (no AI, for tests and demo)
    "LLM_BASE_URL": "https://api.openai.com/v1",
    "LLM_MODEL": "gpt-6-luna",
    "LLM_API_KEY": "",
    "LLM_TIMEOUT_S": "30",
    "LLM_MAX_RETRIES": "2",
    "LLM_PRICE_IN_PER_M": "0.10",      # USD for one million input tokens
    "LLM_PRICE_OUT_PER_M": "0.50",     # USD for one million output tokens
    "LLM_REASONING_EFFORT": "low",     # none, low, medium or high. Empty means it is not sent
    "LLM_DAILY_CALL_LIMIT": "200",     # most AI calls in one day
    "PROMPT_VERSION": "explain_v1",
    "EXPORTS_DIR": "",
    "COMPANY_DIR": "",
    "USE_SAMPLE_DATA": "0",
    "PORT": "8765",
}
SECRET_KEYS = {"LLM_API_KEY"}


def data_dir():
    """The user's own folder for settings and logs"""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    folder = base / APP_NAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def settings_path():
    return data_dir() / "settings.json"


def app_root():
    """The folder that holds prompts and sample_data, from source or from the installed app"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def _load_dotenv():
    """Read the .env file into a dict {name : value}"""
    path = app_root() / ".env"
    out = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def load():
    cfg = dict(DEFAULTS)
    path = settings_path()
    if path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            cfg.update({k: str(v) for k, v in saved.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass
    cfg.update({k: v for k, v in _load_dotenv().items() if k in DEFAULTS})
    cfg.update({k: os.environ[k] for k in DEFAULTS if k in os.environ})
    return cfg


def save(values:dict):
    """Save the settings from the first run pop-up into settings.json"""
    current = {}
    path = settings_path()
    if path.is_file():
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            current = {}
    current.update({k: str(v) for k, v in values.items() if k in DEFAULTS})
    path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    # only the user can read the file, because it holds the API key
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def is_configured(cfg:dict):
    """True when the app has an AI setting and a data folder"""
    has_ai = cfg["LLM_PROVIDER"] == "stub" or bool(cfg["LLM_API_KEY"])
    has_data = cfg["USE_SAMPLE_DATA"] == "1" or (cfg["EXPORTS_DIR"] and cfg["COMPANY_DIR"])
    return bool(has_ai and has_data)


def masked(value:str):
    """Show only the last 4 characters of a secret"""
    if value and len(value) > 4:
        return "*" * 8 + value[-4:]
    return "set" if value else ""


def data_folders(cfg:dict):
    """Return the SAP exports folder and the company files folder"""
    if cfg["USE_SAMPLE_DATA"] == "1" or not (cfg["EXPORTS_DIR"] and cfg["COMPANY_DIR"]):
        root = app_root() / "sample_data"
        return root / "exports", root / "company_files"
    return Path(cfg["EXPORTS_DIR"]), Path(cfg["COMPANY_DIR"])
