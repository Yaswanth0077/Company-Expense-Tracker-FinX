"""Process-local demo sessions and request-scoped ledger snapshots."""
from contextvars import ContextVar
from dataclasses import replace
from secrets import token_urlsafe
from threading import RLock
from time import monotonic
from uuid import uuid4

import pandas as pd
from fastapi import HTTPException
from starlette.responses import JSONResponse
from starlette.datastructures import MutableHeaders

TTL = 4 * 3600
MAX_SESSIONS = 256
MAX_CHANGES = 2000
LOCK = RLock()
SESSIONS = {}
CURRENT = ContextVar("demo_session", default=None)


def _prune(now):
    for token in tuple(SESSIONS):
        if SESSIONS[token][0] <= now:
            del SESSIONS[token]


def create_session():
    with LOCK:
        _prune(monotonic())
        if len(SESSIONS) >= MAX_SESSIONS:
            raise HTTPException(503, "Demo session capacity reached. Try again later.")
        token = token_urlsafe(32)
        SESSIONS[token] = (monotonic() + TTL, {})
    return {"token": token, "expires_in_seconds": TTL}


class DemoSessionMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or scope["method"] == "OPTIONS" or not (
            path.startswith(("/api/demo/", "/api/ml/")) or path == "/api/chat"
        ) or path == "/api/demo/session":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        token = headers.get(b"x-finx-demo-session")
        if token is None:
            return await self.app(scope, receive, send)
        key = token.decode("latin1")
        with LOCK:
            _prune(monotonic())
            state = SESSIONS.get(key)
        if state is None:
            return await JSONResponse({"detail": "Demo session expired or unavailable. Start a new demo session.",
                                       "code": "demo_session_expired"}, status_code=410)(scope, receive, send)
        context = CURRENT.set({"key": key, "changes": state[1]})

        async def private_send(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "private, no-store"
            await send(message)

        try:
            return await self.app(scope, receive, private_send)
        finally:
            CURRENT.reset(context)


def effective_ledger(baseline):
    session = CURRENT.get()
    if not session or not session["changes"]:
        return baseline
    if "ledger" not in session:
        changes = session["changes"]
        records = baseline.records.loc[~baseline.records["transaction_id"].isin(changes)]
        additions = [row for row in changes.values() if row is not None]
        if additions:
            records = pd.concat([records, pd.DataFrame(additions)], ignore_index=True)
        session["ledger"] = replace(baseline, records=records,
                                    as_of=max(baseline.as_of, records["date"].max()))
    return session["ledger"]


def mutate(baseline, rows, *, target=None, delete=False, deduplicate=False):
    session = CURRENT.get()
    if not session:
        raise HTTPException(401, "Start a demo session before editing transactions.")
    with LOCK:
        state = SESSIONS.get(session["key"])
        if not state or state[0] <= monotonic():
            raise HTTPException(410, "Demo session expired.")
        changes = dict(state[1])
        baseline_ids = set(baseline.records["transaction_id"])
        if target and ((target in changes and changes[target] is None)
                       or (target not in changes and target not in baseline_ids)):
            raise HTTPException(404, "Transaction is unavailable in this demo session.")
        if delete:
            if target in baseline_ids:
                changes[target] = None
            else:
                changes.pop(target)
        imported = []
        def signature(row):
            return tuple(str(row[field]).strip().casefold() for field in
                         ("date", "department", "transaction_type", "category", "description", "vendor", "amount_inr"))
        known = set()
        if deduplicate:
            current = CURRENT.set({"changes": changes})
            try:
                known = {signature(row) for row in effective_ledger(baseline).records.to_dict("records")}
            finally:
                CURRENT.reset(current)
        for row in rows:
            if deduplicate and signature(row) in known:
                continue
            known.add(signature(row))
            key = target or str(uuid4())
            changes[key] = {**row, "transaction_id": key}
            imported.append(key)
        if len(changes) > MAX_CHANGES:
            raise HTTPException(409, "This demo session has reached its transaction change limit.")
        SESSIONS[session["key"]] = (state[0], changes)
    return imported
