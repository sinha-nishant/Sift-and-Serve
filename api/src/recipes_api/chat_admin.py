"""The Kitchen's Recipe chat switch (spec-reader-chat §4 Kill switch, §10.6): the Admin turns
chat on and off without a deploy. Under the Admin API, the Admin's only.

- `GET  /chat`: `{enabled, configured}`. `configured` says whether the server has chat's keys
  (`chat_settings.ChatConfig`); without them chat stays off whatever the switch says.
- `PUT  /chat` with `{enabled}`: set the switch; answers as GET.
"""

import logging

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from recipes_api import chat_settings, replies
from recipes_api.auth import AdminDep
from recipes_api.chat_settings import ChatConfig
from recipes_api.db import Database

logger = logging.getLogger("uvicorn.error")

NO_STORE = {"Cache-Control": "no-store"}
DATABASE_DOWN = "Can't reach the database. Try again shortly."

chat_admin = APIRouter(responses=replies.ERRORS)


class ChatSwitchChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


def _answer(request: Request, enabled: bool) -> JSONResponse:
    config: ChatConfig = request.app.state.chat_config
    return JSONResponse({"enabled": enabled, "configured": config.configured}, headers=NO_STORE)


@chat_admin.get("/chat", response_model=replies.ChatSwitch)
def chat_switch(request: Request, _admin: AdminDep) -> JSONResponse:
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            enabled = chat_settings.enabled(conn)
    except psycopg.Error as exc:
        logger.warning("Chat switch: database unreachable: %s", type(exc).__name__)
        return JSONResponse({"detail": DATABASE_DOWN}, 503, headers=NO_STORE)
    return _answer(request, enabled)


@chat_admin.put("/chat", response_model=replies.ChatSwitch)
def set_chat_switch(body: ChatSwitchChange, request: Request, _admin: AdminDep) -> JSONResponse:
    database: Database = request.app.state.database
    try:
        with database.connection() as conn:
            chat_settings.set_enabled(conn, body.enabled)
            enabled = chat_settings.enabled(conn)
    except psycopg.Error as exc:
        logger.warning("Chat switch: database unreachable: %s", type(exc).__name__)
        return JSONResponse({"detail": DATABASE_DOWN}, 503, headers=NO_STORE)
    logger.info("Recipe chat switched %s by the Admin", "on" if enabled else "off")
    return _answer(request, enabled)
