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

from . import formats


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
    # Host header for CDLI requests, when the URL host is a container
    # name the framework's vhost-dependent routing does not recognise
    cdli_host_header: str | None = None
    # export path (Phase 4)
    webhook_token: str | None = None
    webhook_triggers: dict[str, list[str]] = field(
        default_factory=lambda: {"default": ["CURATION_FINISHED"]})
    submission: dict = field(
        default_factory=lambda: {"kind": "directory",
                                 "directory": "submissions"})
    # How many words may have been added, removed or read differently
    # on CDLI since the import for the export still to be merged; a
    # text with more parks as source_conflict.
    changed_words_merged_at_most: int = 0
    # 1 = the word as one SEGM and one XPOSTAG string; 2 = the word in
    # parts. A document sent for a pass is always in parts.
    layer_schema: int = 1
    # pass name -> lowercased language key -> project of that pass
    routing_of_the_passes: dict[str, dict[str, str]] = field(
        default_factory=dict)
    extra: dict = field(default_factory=dict)


def load_users(path: Path) -> dict[str, str]:
    """Identity mapping table: `cdli_username<TAB>inception_username`,
    one per line, # comments and blank lines ignored.

    Since the CDLI users table gained inception_username (set in
    Admin > Users and passed along by the framework), this file is an
    optional fallback for direct callers and export attribution; a
    missing file just means an empty mapping."""
    if not path.exists():
        return {}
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

    webhook_token = None
    webhook_token_env = data.get("webhook_token_env")
    if webhook_token_env:
        webhook_token = os.environ.get(webhook_token_env) or None
        if webhook_token is None:
            raise ValueError(
                f"webhook token expected in ${webhook_token_env}")

    submission = data.get("submission",
                          {"kind": "directory",
                           "directory": "submissions"})
    if submission.get("kind") == "directory":
        submission = dict(submission)
        submission["directory"] = str(
            base / submission.get("directory", "submissions"))

    listen = data.get("listen", {})
    return BridgeConfig(
        inception_url=inception["url"].rstrip("/"),
        inception_username=inception["username"],
        inception_password=password,
        deep_link_template=inception.get(
            "deep_link_template",
            "{url}/p/{project_id}/annotate/{document_id}"),
        cdli_url=data["cdli"]["url"].rstrip("/"),
        cdli_host_header=data["cdli"].get("host") or None,
        routing={k.lower(): v for k, v in data["routing"].items()},
        language_priority=[k.lower()
                           for k in data.get("language_priority", [])],
        users=load_users(base / data.get("users_file", "users.tsv")),
        ledger_file=str(base / data.get("ledger_file", "ledger.sqlite")),
        api_key=api_key,
        listen_host=listen.get("host", "127.0.0.1"),
        listen_port=int(listen.get("port", 8095)),
        document_format=formats.check(
            data.get("document_format", "conllu")),
        webhook_token=webhook_token,
        webhook_triggers=data.get(
            "webhook_triggers", {"default": ["CURATION_FINISHED"]}),
        submission=submission,
        changed_words_merged_at_most=int(
            data.get("changed_words_merged_at_most", 0)),
        layer_schema=int(data.get("layer_schema", 1)),
        routing_of_the_passes={
            str(pass_name): {key.lower(): project
                             for key, project in routing.items()}
            for pass_name, routing
            in data.get("routing_of_the_passes", {}).items()},
        extra=data,
    )


def build_submitter(config: BridgeConfig):
    """Submitter instance from the config's submission block."""
    from .cdli_api import CdliClient
    from .submitter import (CdliSubmitter, DirectorySubmitter,
                            GitHubSubmitter)

    kind = config.submission.get("kind", "directory")
    if kind == "directory":
        return DirectorySubmitter(config.submission["directory"])
    if kind == "cdli":
        return CdliSubmitter(CdliClient(
            config.cdli_url, host_header=config.cdli_host_header,
            api_key=config.api_key))
    if kind == "github":
        github = config.submission.get("github", {})
        token_env = github.get("token_env", "BRIDGE_GITHUB_TOKEN")
        token = os.environ.get(token_env, "")
        if not token:
            raise ValueError(f"GitHub token expected in ${token_env}")
        return GitHubSubmitter(
            repo=github["repo"], token=token,
            base_branch=github.get("base_branch", "master"),
            path_template=github.get("path_template",
                                     "conll/{p_number}.conll"),
            api_url=github.get("api_url", "https://api.github.com"))
    raise ValueError(f"unknown submission kind {kind!r}")
