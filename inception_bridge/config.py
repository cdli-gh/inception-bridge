"""Bridge configuration: one JSON file plus environment for secrets.

See config.example.json. Secrets never live in the file; the config
names the environment variables that hold them (password_env,
api_key_env), matching how the docker-compose INCEpTION service gets
its database password.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class BridgeConfig:
    inception_url: str
    inception_username: str
    inception_password: str
    deep_link_template: str
    cdli_url: str
    routing: dict[str, str]          # lowercased language key -> project
    language_priority: list[str]
    users: dict[str, str]            # CDLI username -> INCEpTION username
    ledger_file: str
    api_key: str | None = None
    listen_host: str = "127.0.0.1"
    listen_port: int = 8095
    document_format: str = "conllu"
    extra: dict = field(default_factory=dict)


def load_users(path: Path) -> dict[str, str]:
    """Identity mapping table: `cdli_username<TAB>inception_username`,
    one per line, # comments and blank lines ignored."""
    users: dict[str, str] = {}
    for line_no, raw in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(
                f"{path}:{line_no}: expected "
                "'cdli_username<TAB>inception_username', got: " + raw)
        users[parts[0]] = parts[1]
    return users


def load_config(path: str | Path) -> BridgeConfig:
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    base = path.parent

    inception = data["inception"]
    password_env = inception.get("password_env", "INCEPTION_BRIDGE_PASSWORD")
    password = os.environ.get(password_env, "")
    if not password:
        raise ValueError(
            f"INCEpTION service-account password expected in ${password_env}")

    api_key = None
    api_key_env = data.get("api_key_env")
    if api_key_env:
        api_key = os.environ.get(api_key_env) or None
        if api_key is None:
            raise ValueError(f"bridge API key expected in ${api_key_env}")

    listen = data.get("listen", {})
    return BridgeConfig(
        inception_url=inception["url"].rstrip("/"),
        inception_username=inception["username"],
        inception_password=password,
        deep_link_template=inception.get(
            "deep_link_template",
            "{url}/p/{project_id}/annotate/{document_id}"),
        cdli_url=data["cdli"]["url"].rstrip("/"),
        routing={k.lower(): v for k, v in data["routing"].items()},
        language_priority=[k.lower()
                           for k in data.get("language_priority", [])],
        users=load_users(base / data.get("users_file", "users.tsv")),
        ledger_file=str(base / data.get("ledger_file", "ledger.sqlite")),
        api_key=api_key,
        listen_host=listen.get("host", "127.0.0.1"),
        listen_port=int(listen.get("port", 8095)),
        document_format=data.get("document_format", "conllu"),
        extra=data,
    )
