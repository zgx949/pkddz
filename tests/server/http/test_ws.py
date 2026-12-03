import pytest
from starlette.testclient import TestClient, WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect
from tests.server.director.referee_support import AUTH, EVENT, PLAYER, TOKEN, harness

from pkddz.server.app import create_app

DIRECTOR = "/ws/sync?role=director"
STAGE = "/ws/sync?role=stage"
SYNC_PROTOCOL = "pkddz-sync.v1"


@pytest.fixture
def setup(tmp_path):
    return harness(tmp_path)


@pytest.mark.parametrize(
    "path,status",
    [
        ("/ws/sync", 400),
        ("/ws/sync?role=bad", 400),
        ("/ws/sync?role=director&role=stage", 400),
        (f"{DIRECTOR}&token={TOKEN}", 400),
        (DIRECTOR, 401),
    ],
)
def test_handshake_role_query_and_missing_auth(setup, path, status):
    with (
        TestClient(create_app(setup.config)) as client,
        pytest.raises(WebSocketDenialResponse) as denied,
        client.websocket_connect(path),
    ):
        pytest.fail("invalid handshake accepted")
    assert denied.value.status_code == status
    assert TOKEN not in denied.value.text


@pytest.mark.parametrize(
    "headers,protocols",
    [
        ({"Authorization": f"Bearer {PLAYER}"}, []),
        ({"Authorization": "Bearer bad"}, []),
        (AUTH, [SYNC_PROTOCOL, f"pkddz-auth.{PLAYER}"]),
        ({}, [f"pkddz-auth.{TOKEN}"]),
        ({}, [SYNC_PROTOCOL, "pkddz-auth."]),
        ({}, [SYNC_PROTOCOL, f"pkddz-auth.{TOKEN}", f"pkddz-auth.{TOKEN}"]),
    ],
)
def test_handshake_cannot_mix_or_escalate_player_credentials(setup, headers, protocols):
    with (
        TestClient(create_app(setup.config)) as client,
        pytest.raises(WebSocketDenialResponse) as denied,
        client.websocket_connect(
            DIRECTOR, headers=headers.copy(), subprotocols=protocols
        ),
    ):
        pytest.fail("invalid credentials accepted")
    assert denied.value.status_code == 401
    assert TOKEN not in denied.value.text and PLAYER not in denied.value.text


@pytest.mark.parametrize(
    "headers,protocols,expected",
    [
        (AUTH, [], None),
        (AUTH, [SYNC_PROTOCOL], SYNC_PROTOCOL),
        ({}, [SYNC_PROTOCOL, f"pkddz-auth.{TOKEN}"], SYNC_PROTOCOL),
        (AUTH, [SYNC_PROTOCOL, f"pkddz-auth.{TOKEN}"], SYNC_PROTOCOL),
    ],
)
def test_handshake_header_or_browser_protocol_never_echoes_secret(
    setup, headers, protocols, expected
):
    with (
        TestClient(create_app(setup.config)) as client,
        client.websocket_connect(
            DIRECTOR, headers=headers.copy(), subprotocols=protocols
        ) as socket,
    ):
        assert socket.accepted_subprotocol == expected
        assert TOKEN not in str(socket.extra_headers)


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "null",
        "http://localhost.evil",
        "file://localhost",
        "https://user@localhost",
        "https://testclient",
    ],
)
def test_rejects_nonlocal_browser_origins(setup, origin):
    with (
        TestClient(create_app(setup.config)) as client,
        pytest.raises(WebSocketDenialResponse) as denied,
        client.websocket_connect(DIRECTOR, headers={**AUTH, "Origin": origin}),
    ):
        pytest.fail("untrusted origin accepted")
    assert denied.value.status_code == 403


@pytest.mark.parametrize(
    "origin", ["http://localhost:5173", "https://127.0.0.1:8000", "http://[::1]:5173"]
)
def test_local_browser_origins_and_anonymous_stage_are_supported(setup, origin):
    with (
        TestClient(create_app(setup.config)) as client,
        client.websocket_connect(STAGE, headers={"Origin": origin}) as stage,
    ):
        assert stage.accepted_subprotocol is None


def test_remote_stage_and_missing_origin_director_are_forbidden(setup):
    with TestClient(create_app(setup.config), client=("192.0.2.3", 9000)) as client:
        _expect_denied(client, STAGE, {"Origin": "http://localhost:5173"}, 403)
        _expect_denied(client, DIRECTOR, {**AUTH, "X-Forwarded-For": "127.0.0.1"}, 403)


def _expect_denied(client, path, headers, status):
    with (
        pytest.raises(WebSocketDenialResponse) as denied,
        client.websocket_connect(path, headers=headers.copy()),
    ):
        pytest.fail("forbidden handshake accepted")
    assert denied.value.status_code == status


def messages():
    return [
        {
            "type": "playhead",
            "game_id": "g_test",
            "timeline_rev": 3,
            "playing": True,
            "t_ms": 42350,
            "rate": 1.0,
            "sent_at": 1764225600000,
        },
        {"type": "camera_override", "camera": "closeup_1"},
        {"type": "camera_override", "camera": None},
        {"type": "load", "game_id": "g_test", "timeline_rev": 3},
    ]


def _broadcast_messages(director, first, second):
    for message in messages():
        director.send_json(message)
        assert first.receive_json() == message
        assert second.receive_json() == message


def test_three_messages_broadcast_in_order_to_multiple_stages_and_cleanup(setup):
    app = create_app(setup.config)
    with TestClient(app) as client:
        with (
            client.websocket_connect(STAGE) as first,
            client.websocket_connect(STAGE) as second,
            client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as director,
        ):
            _broadcast_messages(director, first, second)
            assert app.state.sync_hub.connection_count == 3
        assert app.state.sync_hub.connection_count == 0


def test_multiple_directors_have_same_broadcast_order_at_all_stages(setup):
    app = create_app(setup.config)
    with (
        TestClient(app) as client,
        client.websocket_connect(STAGE) as first,
        client.websocket_connect(STAGE) as second,
        client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as one,
        client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as two,
    ):
        one.send_json(messages()[0])
        two.send_json(messages()[1])
        first_order = [first.receive_json(), first.receive_json()]
        second_order = [second.receive_json(), second.receive_json()]
        assert first_order == second_order
        assert {item["type"] for item in first_order} == {"playhead", "camera_override"}


def test_server_events_only_directors_and_no_director_control_echo(setup):
    app = create_app(setup.config)
    with (
        TestClient(app) as client,
        client.websocket_connect(STAGE) as stage,
        client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as director,
    ):
        director.send_json(messages()[0])
        assert stage.receive_json() == messages()[0]
        assert (
            client.post("/referee/games/g_test/suspend", headers=AUTH).status_code
            == 200
        )
        committed = client.get(
            "/referee/games/g_test/events?from_seq=3", headers=AUTH
        ).json()[0]
        client.portal.call(
            app.state.sync_hub.publish_event, EVENT.validate_python(committed)
        )
        received = director.receive_json()  # no control echo preceding event
        assert received == {
            "type": "event",
            "game_id": "g_test",
            "event": committed,
        }
        director.send_json(messages()[3])
        assert stage.receive_json() == messages()[3]  # no private event preceding load
        assert (
            client.post("/referee/games/g_test/resume", headers=AUTH).status_code == 200
        )
        assert director.receive_json()["event"]["seq"] == 4  # no duplicate seq=3


def test_real_suspend_resume_pushes_persisted_events_to_all_directors(setup):
    app = create_app(setup.config)
    with (
        TestClient(app) as client,
        client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as first,
        client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as second,
    ):
        assert (
            client.post("/referee/games/g_test/suspend", headers=AUTH).status_code
            == 200
        )
        suspended = first.receive_json()
        assert second.receive_json() == suspended
        assert suspended["event"]["type"] == "TurnSuspended"
        assert (
            client.post("/referee/games/g_test/resume", headers=AUTH).status_code == 200
        )
        resumed = first.receive_json()
        assert second.receive_json() == resumed
        assert resumed["event"]["seq"] == suspended["event"]["seq"] + 1
        stored = client.get(
            "/referee/games/g_test/events?from_seq=3", headers=AUTH
        ).json()
        assert [suspended["event"], resumed["event"]] == stored


@pytest.mark.parametrize(
    "message",
    [
        {"type": "camera_override", "camera": "top", "extra": TOKEN},
        {"type": "camera_override", "camera": "invalid"},
        {"type": "load", "game_id": "g_test", "timeline_rev": True},
        {"type": "load", "game_id": "", "timeline_rev": 1},
        {"type": "load", "game_id": "g_test", "timeline_rev": 0},
        {
            "type": "playhead",
            "game_id": "g_test",
            "timeline_rev": 1,
            "playing": True,
            "t_ms": -1,
            "rate": 1.0,
            "sent_at": 0,
        },
        {"type": "event", "game_id": "g_test", "event": {}},
        [],
        None,
    ],
)
def test_invalid_director_message_closes_1008_without_broadcast(setup, message):
    app = create_app(setup.config)
    with TestClient(app) as client, client.websocket_connect(STAGE) as stage:
        with client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as bad:
            bad.send_json(message)
            with pytest.raises(WebSocketDisconnect) as closed:
                bad.receive_json()
            assert closed.value.code == 1008
        with client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as good:
            good.send_json(messages()[3])
            assert stage.receive_json() == messages()[3]


@pytest.mark.parametrize(
    "raw",
    [
        "{bad",
        "",
        '{"type":"load","type":"load"}',
        "x" * 17000,
        '{"rate":NaN}',
        '{"rate":Infinity}',
    ],
)
def test_invalid_json_closes_1003(setup, raw):
    with (
        TestClient(create_app(setup.config)) as client,
        client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as socket,
    ):
        socket.send_text(raw)
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
        assert closed.value.code == 1003


def test_binary_director_and_even_authenticated_stage_cannot_send_controls(setup):
    with TestClient(create_app(setup.config)) as client:
        with client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as socket:
            socket.send_bytes(b"binary")
            with pytest.raises(WebSocketDisconnect) as binary:
                socket.receive_json()
            assert binary.value.code == 1003
        with client.websocket_connect(STAGE, headers=AUTH.copy()) as stage:
            stage.send_json(messages()[0])
            with pytest.raises(WebSocketDisconnect) as closed:
                stage.receive_json()
            assert closed.value.code == 1008


def test_abrupt_disconnect_does_not_break_other_clients(setup):
    app = create_app(setup.config)
    with TestClient(app) as client:
        with client.websocket_connect(STAGE) as first:
            with client.websocket_connect(STAGE):
                assert app.state.sync_hub.connection_count == 2
            with client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as director:
                director.send_json(messages()[3])
                assert first.receive_json() == messages()[3]
        assert app.state.sync_hub.connection_count == 0


@pytest.mark.parametrize(
    "update",
    [
        {"rate": 0.49},
        {"rate": 8.01},
        {"playing": 1},
        {"t_ms": True},
        {"sent_at": -1},
        {"timeline_rev": 0},
        {"game_id": ""},
    ],
)
def test_playhead_exact_types_and_bounds(setup, update):
    message = {**messages()[0], **update}
    with (
        TestClient(create_app(setup.config)) as client,
        client.websocket_connect(DIRECTOR, headers=AUTH.copy()) as director,
    ):
        director.send_json(message)
        with pytest.raises(WebSocketDisconnect) as closed:
            director.receive_json()
        assert closed.value.code == 1008
