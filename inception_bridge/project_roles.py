"""The project roles a CDLI account gives in INCEpTION.

When an account changes on the site, the site sends the roles the
account gives now: ``POST /people/{inception_user}/roles`` with
``{"roles": ["annotator", "curator", "manager"]}`` (any of the three,
or none). The bridge brings every project of its routing tables in
line with them:

- curator and manager hold on every project: granted when given,
  removed when not;
- annotator is granted text by text, at the first click on the site,
  so here it is only removed when the account no longer gives it.

The annotations the person made stay in INCEpTION. The bridge's own
account is never touched.

At a person's first sign-in to INCEpTION with CDLI, the site sends the
roles with ``"account_may_be_new": true``: INCEpTION makes the account a
moment after CDLI answers, so where it has no such account yet the bridge
answers 202 and keeps trying in the background, once a second.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from .aero import AeroClient
from .config import BridgeConfig
from .service import Result
from .transport import TransportError

log = logging.getLogger("bridge.roles")

ROLE_IN_INCEPTION_OF_EACH_ROLE_OF_THE_SITE = {
    "annotator": "ANNOTATOR",
    "curator": "CURATOR",
    "manager": "MANAGER",
}

ROLES_HELD_ON_EVERY_PROJECT = ("curator", "manager")

SECONDS_A_NEW_ACCOUNT_IS_WAITED_FOR = 30


def projects_of_the_routing(config: BridgeConfig) -> list[str]:
    """Every project the routing tables name, once each, in order."""
    projects: list[str] = []
    tables = [config.routing, *config.routing_of_the_passes.values()]
    for table in tables:
        for project in table.values():
            if project not in projects:
                projects.append(project)
    return projects


def bring_the_roles_in_line(aero: AeroClient, config: BridgeConfig,
                            inception_user: str,
                            roles_given: list) -> Result:
    roles_given = [str(role) for role in roles_given]
    unknown_roles = sorted(
        set(roles_given) - set(ROLE_IN_INCEPTION_OF_EACH_ROLE_OF_THE_SITE))
    if unknown_roles:
        return Result.error(
            400, "unknown_role",
            "the roles are " + ", ".join(
                ROLE_IN_INCEPTION_OF_EACH_ROLE_OF_THE_SITE)
            + "; unknown: " + ", ".join(unknown_roles))
    if inception_user == config.inception_username:
        return Result.error(
            409, "own_account",
            "the roles of the bridge's own account are not set this way")

    changes = []
    for name in projects_of_the_routing(config):
        project = aero.find_project(name)
        if project is None:
            log.warning("project %r of the routing is not in INCEpTION",
                        name)
            continue
        held = aero.roles_of(project["id"], inception_user)
        granted, removed = [], []
        for role_of_the_site, role in \
                ROLE_IN_INCEPTION_OF_EACH_ROLE_OF_THE_SITE.items():
            given = role_of_the_site in roles_given
            if given and role_of_the_site in ROLES_HELD_ON_EVERY_PROJECT \
                    and role not in held:
                try:
                    aero.grant(project["id"], inception_user, role)
                except TransportError as err:
                    return Result.error(
                        404, "unknown_user",
                        f"INCEpTION has no account {inception_user!r}, "
                        "or refused the role", detail=str(err))
                granted.append(role)
            elif not given and role in held:
                aero.revoke(project["id"], inception_user, role)
                removed.append(role)
        if granted or removed:
            changes.append({"project": name, "granted": granted,
                            "removed": removed})
    return Result(200, {"status": "ok", "inception_user": inception_user,
                        "roles": roles_given, "changes": changes})


def bring_the_roles_in_line_once_the_account_exists(
        aero: AeroClient, config: BridgeConfig, inception_user: str,
        roles_given: list,
        seconds_to_wait: int = SECONDS_A_NEW_ACCOUNT_IS_WAITED_FOR,
        wait: Callable[[float], None] = time.sleep,
        run_in_the_background: Callable[[Callable[[], None]], None]
        | None = None) -> Result:
    result = bring_the_roles_in_line(aero, config, inception_user,
                                     roles_given)
    if result.payload.get("code") != "unknown_user":
        return result

    def keep_trying() -> None:
        for _ in range(seconds_to_wait):
            wait(1)
            again = bring_the_roles_in_line(aero, config, inception_user,
                                            roles_given)
            if again.payload.get("code") != "unknown_user":
                log.info("roles of the new account %s set: %s",
                         inception_user, again.payload.get("changes"))
                return
        log.warning("INCEpTION made no account %s within %d seconds; "
                    "its roles were not set", inception_user,
                    seconds_to_wait)

    (run_in_the_background or start_a_thread)(keep_trying)
    return Result(202, {"status": "waiting_for_the_account",
                        "inception_user": inception_user,
                        "roles": [str(role) for role in roles_given]})


def start_a_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, daemon=True).start()
