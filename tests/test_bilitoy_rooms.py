import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.rooms import router as rooms_router
from app.auth.bilitoy import BiliToyRoomCors, router as sessions_router
from app.ws.game_ws import router as ws_router


ORIGIN = 'https://www.bilibilitoy.com'
ORIGIN_HEADER = {'Origin': ORIGIN}


def test_bilitoy_guest_room_and_reconnect(monkeypatch, fresh_rooms):
    monkeypatch.setenv('BILITOY_SESSION_SECRET', 'test-only-secret-' * 3)
    monkeypatch.setenv('BILITOY_ORIGINS', ORIGIN)
    app = FastAPI()
    app.add_middleware(BiliToyRoomCors)
    app.include_router(sessions_router)
    app.include_router(rooms_router)
    app.include_router(ws_router)

    with TestClient(app) as client:
        def guest():
            response = client.post('/api/bilitoy/session', headers=ORIGIN_HEADER)
            assert response.status_code == 200
            return {**ORIGIN_HEADER, 'Authorization': f'Bearer {response.json()["sessionToken"]}'}

        preflight = client.options('/api/rooms', headers={
            **ORIGIN_HEADER, 'Access-Control-Request-Method': 'POST',
            'Access-Control-Request-Headers': 'authorization,content-type',
        })
        assert preflight.status_code == 200
        assert preflight.headers['access-control-allow-origin'] == ORIGIN
        assert 'access-control-allow-credentials' not in preflight.headers
        assert client.post('/api/bilitoy/session').status_code == 403
        assert client.get('/api/rooms/meta?rulesetId=yaotong', headers=ORIGIN_HEADER).status_code == 401

        owner = guest()
        meta = client.get('/api/rooms/meta?rulesetId=yaotong', headers=owner)
        assert meta.status_code == 200, meta.text
        assert meta.json()['llmProviders'] == []
        room_request = {'rulesetId': 'yaotong', 'characterId': 'deepseek'}
        assert client.post('/api/rooms', headers=owner, json={}).status_code == 403
        assert client.post('/api/rooms', headers=owner, json={
            **room_request, 'llmEnabled': True,
        }).status_code == 403
        response = client.post('/api/rooms', headers=owner, json=room_request)
        assert response.status_code == 200, response.text
        room = response.json()
        host = room['joined']
        assert host['seat'] == 0
        assert host['playerId'].startswith('bilitoy-')
        retry = client.post('/api/rooms', headers=owner, json=room_request)
        assert retry.json()['roomId'] == room['roomId']
        assert retry.json()['joined']['rejoinCode'] == host['rejoinCode']

        room_path = f'/api/rooms/{room["roomId"]}'
        assert client.get(room_path).status_code == 404
        tampered = {**owner, 'Authorization': owner['Authorization'] + '0'}
        assert client.get(room_path, headers=tampered).status_code == 401
        assert client.get(room_path, headers={
            **owner, 'Origin': 'https://example.com',
        }).status_code == 401

        peers = [guest() for _ in range(3)]
        for index, peer in enumerate(peers, start=1):
            response = client.post(f'{room_path}/join', headers=peer, json={'nickname': '用户输入'})
            assert response.status_code == 200, response.text
            assert response.json()['seat'] == index
            assert response.json()['nickname'].startswith('牌友 ')
        assert client.post(f'{room_path}/start', headers=peers[0]).status_code == 403

        ws_path = f'/ws/room/{room["roomId"]}?rejoin_code={host["rejoinCode"]}'
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(ws_path):
                pass
        for _ in range(2):
            with client.websocket_connect(ws_path, headers=ORIGIN_HEADER) as socket:
                assert socket.receive_json()['kind'] == 'rejoin_ok'
                assert socket.receive_json()['kind'] == 'yt_snapshot'
