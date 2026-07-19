"""Stdlib HTTP server exposing the bridge (plan Phase 2).

    POST /annotate          {"p_number": "P100065", "user": "cdliuser"}
    GET  /texts/{p_number}  ledger status for the CDLI-side button
    GET  /health

If the config defines an API key, POST /annotate and /texts require it
in the X-Api-Key header (the CDLI framework holds the key; the endpoint
must not be callable by browsers directly).

Run:  python3 -m inception_bridge.server config.json
"""

from __future__ import annotations

import json
import logging
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .aero import AeroClient
from .cdli_api import CdliClient
from .config import BridgeConfig, load_config
from .ledger import Ledger
from .service import BridgeService, Result

log = logging.getLogger("bridge.server")

MAX_BODY = 64 * 1024


def build_service(config: BridgeConfig) -> BridgeService:
    return BridgeService(
        config=config,
        aero=AeroClient(config.inception_url, config.inception_username,
                        config.inception_password,
                        config.deep_link_template),
        cdli=CdliClient(config.cdli_url),
        ledger=Ledger(config.ledger_file))


class BridgeHandler(BaseHTTPRequestHandler):
    # set by make_server()
    service: BridgeService
    api_key: str | None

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

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        if self.path == "/health":
            self._send(Result(200, {"status": "ok"}))
            return
        if not self._authorized():
            self._send(Result.error(401, "unauthorized", "bad API key"))
            return
        if self.path.startswith("/texts/"):
            self._send(self.service.text_status(
                self.path[len("/texts/"):]))
            return
        self._send(Result.error(404, "not_found", "unknown endpoint"))

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            self._send(Result.error(401, "unauthorized", "bad API key"))
            return
        if self.path != "/annotate":
            self._send(Result.error(404, "not_found", "unknown endpoint"))
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            p_number = str(data["p_number"])
            user = str(data["user"])
        except (ValueError, KeyError, json.JSONDecodeError):
            self._send(Result.error(
                400, "bad_request",
                'expected JSON body {"p_number": ..., "user": ...}'))
            return
        self._send(self.service.annotate(p_number, user))

    def log_message(self, fmt: str, *args) -> None:
        log.info("%s " + fmt, self.address_string(), *args)


def make_server(config: BridgeConfig,
                service: BridgeService | None = None) -> ThreadingHTTPServer:
    handler = type("ConfiguredBridgeHandler", (BridgeHandler,), {
        "service": service or build_service(config),
        "api_key": config.api_key,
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
