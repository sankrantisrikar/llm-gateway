"""Build a gateway from a JSON file. API keys for providers come from environment variables, never from the file."""

import json
import os
from pathlib import Path

from .core import Gateway
from .openai import OpenAIProvider
from .policy import POLICIES


def load(path, policy=None):
    settings = json.loads(Path(path).read_text())
    providers = [(_provider(entry), entry["slots"]) for entry in settings["providers"]]
    gateway = Gateway(providers, settings["routes"], POLICIES[policy or settings.get("policy", "full")])
    return gateway, settings["keys"], settings.get("default_deadline_ms", 10_000) / 1000


def _provider(entry):
    key = None
    if variable := entry.get("api_key_env"):
        key = os.environ.get(variable)
        if not key:
            raise SystemExit(f"Provider {entry['name']} needs the environment variable {variable}.")
    return OpenAIProvider(entry["name"], entry["base_url"], entry["model"], key)
