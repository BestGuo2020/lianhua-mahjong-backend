"""BiliToy 好友房的游客会话，平台资料不参与身份验证。"""

import hashlib
import hmac
import os
import re
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

router = APIRouter(prefix='/api/bilitoy', tags=['bilitoy'])
SESSION_PATH = '/api/bilitoy/session'
SESSION_TTL = 7 * 24 * 3600
TOKEN_PREFIX = 'bt1.'
TOKEN_PATTERN = re.compile(r'bt1\.([\w-]{24})\.([0-9]{1,12})\.([a-f0-9]{64})', re.ASCII)


def _secret() -> bytes:
    value = os.environ.get('BILITOY_SESSION_SECRET', '').strip().encode()
    return value if len(value) >= 32 else b''


def _origins() -> list[str]:
    if not _secret():
        return []
    values = os.getenv('BILITOY_ORIGINS', 'https://www.bilibilitoy.com')
    return [value.strip() for value in values.split(',') if value.strip() not in ('', '*', 'null')]


def is_bilitoy_origin(origin: str | None) -> bool:
    return origin in _origins()


def _signature(secret: bytes, payload: str) -> str:
    return hmac.new(secret, payload.encode('ascii'), hashlib.sha256).hexdigest()


def read_bilitoy_guest(request: Request) -> str | None:
    if not is_bilitoy_origin(request.headers.get('origin')):
        return None
    scheme, _, token = request.headers.get('authorization', '').partition(' ')
    match = TOKEN_PATTERN.fullmatch(token) if scheme.lower() == 'bearer' else None
    if match is None:
        return None
    uid, expires_at, signature = match.groups()
    if int(expires_at) <= time.time() or not hmac.compare_digest(
            signature, _signature(_secret(), f'{TOKEN_PREFIX}{uid}.{expires_at}')):
        return None
    return uid


@router.post('/session')
def create_bilitoy_session(request: Request, response: Response) -> dict:
    if not is_bilitoy_origin(request.headers.get('origin')):
        raise HTTPException(status_code=403, detail={'code': 'BILITOY_ORIGIN_DENIED'})
    uid = read_bilitoy_guest(request) or secrets.token_urlsafe(18)
    expires_at = int(time.time()) + SESSION_TTL
    payload = f'{TOKEN_PREFIX}{uid}.{expires_at}'
    response.headers['Cache-Control'] = 'no-store'
    return {'sessionToken': f'{payload}.{_signature(_secret(), payload)}', 'expiresAt': expires_at}


class BiliToyRoomCors:
    """仅向 Toy 页面开放游客入口和房间 API，避免共享宿主获得站外 Cookie 权限。"""

    def __init__(self, app: ASGIApp):
        self.app = app
        self.cors = CORSMiddleware(app, allow_origins=_origins(), allow_methods=['GET', 'POST'],
                                   allow_headers=['Authorization', 'Content-Type'])

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get('path', '')
        if scope['type'] == 'http' and (
                path in (SESSION_PATH, '/api/health', '/api/rooms') or path.startswith('/api/rooms/')):
            origin = dict(scope['headers']).get(b'origin', b'').decode('latin1')
            if is_bilitoy_origin(origin):
                await self.cors(scope, receive, send)
                return
        await self.app(scope, receive, send)
