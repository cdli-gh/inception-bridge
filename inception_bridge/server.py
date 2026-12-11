"""Stdlib HTTP server exposing the bridge (plan Phases 2 and 4).

    POST /annotate          {"p_number": "P100065", "user": "cdliuser",
                             "pass": "words"} (pass is optional)
    GET  /texts/{p_number}  ledger status for the CDLI-side button
    POST /webhook           INCEpTION DOCUMENT_STATE notifications
    POST /people/{inception_user}/roles
                            {"roles": ["annotator", ...]}: the project
                            roles the person's CDLI account gives now
    GET  /submissions       export-path monitoring (?status=parked)
    GET  /health

If the config defines an API key, all endpoints except /health require
it in the X-Api-Key header (the CDLI framework holds the key; browsers
never call the bridge directly). /webhook alternatively accepts the
webhook token as a ?token= query parameter, since INCEpTION's hook
configuration can carry a URL but not custom headers.

Run:  python3 -m inception_bridge.server config.json
"""

from __future__ import annotations

import json
import logging
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from .aero import AeroClient
from .cdli_api import CdliClient
from .config import BridgeConfig, build_submitter, load_config
from .export_service import ExportService
from .ledger import Ledger
from .project_roles import (bring_the_roles_in_line,
                            bring_the_roles_in_line_once_the_account_exists)
from .service import BridgeService, Result

log = logging.getLogger("bridge.server")

TOKEN_IN_AN_ADDRESS = re.compile(r"([?&]token=)[^&\s]+")

MAX_BODY = 64 * 1024


def build_service(config: BridgeConfig) -> BridgeService:
    return BridgeService(
        config=config,
        aero=AeroClient(config.inception_url, config.inception_username,
                        config.inception_password,
                        config.deep_link_template),
        cdli=CdliClient(config.cdli_url,
                        host_header=config.cdli_host_header,
                        api_key=config.api_key),
        ledger=Ledger(config.ledger_file))


def build_export_service(config: BridgeConfig,
                         service: BridgeService) -> ExportService:
    return ExportService(
        config=config, aero=service.aero, cdli=service.cdli,
        ledger=service.ledger, submitter=build_submitter(config))


class BridgeHandler(BaseHTTPRequestHandler):
    # set by make_server()
    service: BridgeService
    exports: ExportService
    api_key: str | None
    webhook_token: str | None

    def _send(self, result: Result) -> None:
        body = json.dumps(result.payload).encode("utf-8")
        self.send_response(result.http_status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if self.api_key is None:
            return True
        return self.headers.get("X-Api-Key") == self.api_key

    def _webhook_authorized(self) -> bool:
        if self._authorized():
            return True
        if self.webhook_token is None:
            return False
        query = parse_qs(urlparse(self.path).query)
        return query.get("token", [None])[0] == self.webhook_token

    def _read_json(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        path = urlparse(self.path).path
        if path == "/health":
            self._send(Result(200, {"status": "ok"}))
            return
        if not self._authorized():
            self._send(Result.error(401, "unauthorized", "bad API key"))
            return
        if path.startswith("/texts/"):
            self._send(self.service.text_status(
                path[len("/texts/"):]))
            return
        if path == "/submissions":
            query = parse_qs(urlparse(self.path).query)
            self._send(self.exports.submissions(
                query.get("status", [None])[0]))
            return
        self._send(Result.error(404, "not_found", "unknown endpoint"))

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path

        if path == "/webhook":
            if not self._webhook_authorized():
                self._send(Result.error(401, "unauthorized",
                                        "bad webhook token"))
                return
            data = self._read_json()
            if data is None:
                self._send(Result.error(400, "bad_request",
                                        "expected a JSON object"))
                return
            self._send(self.exports.handle_webhook(data))
            return

        if not self._authorized():
            self._send(Result.error(401, "unauthorized", "bad API key"))
            return
        if path.startswith("/people/") and path.endswith("/roles"):
            inception_user = unquote(
                path[len("/people/"):-len("/roles")]).strip("/")
            data = self._read_json()
            if not inception_user or data is None \
                    or not isinstance(data.get("roles"), list):
                self._send(Result.error(
                    400, "bad_request",
                    'expected JSON body {"roles": [...]}'))
                return
            bring_the_roles = (
                bring_the_roles_in_line_once_the_account_exists
                if data.get("account_may_be_new") is True
                else bring_the_roles_in_line)
            self._send(bring_the_roles(
                self.service.aero, self.service.config, inception_user,
                data["roles"]))
            return
        if path != "/annotate":
            self._send(Result.error(404, "not_found", "unknown endpoint"))
            return
        data = self._read_json()
        if data is None or "p_number" not in data or "user" not in data:
            self._send(Result.error(
                400, "bad_request",
                'expected JSON body {"p_number": ..., "user": ...}'))
            return
        inception_user = data.get("inception_user")
        annotation_pass = data.get("pass")
        self._send(self.service.annotate(
            str(data["p_number"]), str(data["user"]),
            str(inception_user) if inception_user else None,
            str(annotation_pass) if annotation_pass else None))

    def log_message(self, fmt: str, *args) -> None:
        log.info("%s " + fmt, self.address_string(),
                 *(TOKEN_IN_AN_ADDRESS.sub(r"\1<hidden>", str(arg))
                   for arg in args))


def make_server(config: BridgeConfig,
                service: BridgeService | None = None,
                exports: ExportService | None = None
                ) -> ThreadingHTTPServer:
    service = service or build_service(config)
    handler = type("ConfiguredBridgeHandler", (BridgeHandler,), {
        "service": service,
        "exports": exports or build_export_service(config, service),
        "api_key": config.api_key,
        "webhook_token": config.webhook_token,
    })
    return ThreadingHTTPServer(
        (config.listen_host, config.listen_port), handler)


def main(argv: list[str]) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if len(argv) != 1:
        print("usage: python3 -m inception_bridge.server CONFIG.json",
              file=sys.stderr)
        return 2
    config = load_config(argv[0])
    server = make_server(config)
    log.info("bridge listening on %s:%s",
             config.listen_host, server.server_address[1])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
