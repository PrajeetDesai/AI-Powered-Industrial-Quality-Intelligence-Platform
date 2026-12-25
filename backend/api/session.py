"""Signing in from the browser. Only needed when INDUSTRIAL_AI_API_KEY is set."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field

from backend.api.deps import Body
from backend.core import config, security

router = APIRouter(prefix="/api/session", tags=["Session"])


class SignIn(Body):
    key: str = Field(min_length=1, max_length=200)


def _state(protected: bool, signed_in: bool) -> dict:
    return {"protected": protected, "signed_in": signed_in}


@router.get("")
def state(request: Request):
    """Whether this installation needs a key, and whether the caller has one."""
    return _state(bool(config.API_KEY), security.signed_in(request))


@router.post("")
async def sign_in(body: SignIn, request: Request, response: Response):
    """Exchange the access key for a session cookie that scripts in the page cannot read."""
    if not config.API_KEY:
        return _state(False, True)
    if not await security.key_is_valid(body.key.strip(), request):
        raise HTTPException(401, "The access key is wrong.")
    response.set_cookie(security.COOKIE, security.new_session(), max_age=config.SESSION_HOURS * 3600, httponly=True, samesite="strict", secure=request.url.scheme == "https")
    return _state(True, True)


@router.delete("")
def sign_out(response: Response):
    response.delete_cookie(security.COOKIE, httponly=True, samesite="strict")
    return _state(bool(config.API_KEY), False)
