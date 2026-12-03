"""C 卡仅本地合成已有库、PCM 录音与可信清单夹具。"""

import hashlib
import json
import wave
from datetime import UTC, datetime, timedelta

from tests.server.runtime.runtime_support import seed

from pkddz.store.security import credentials
from pkddz.tournament import open_track_database

REFEREE = "synthetic-C-referee-credential"
PLAYER = "synthetic-C-player-credential"


def seats():
    return [
        {
            "seat": index,
            "agent_id": f"agent{index}",
            "display_name": f"Synthetic {index}",
            "character": "local",
            "voice": "offline",
        }
        for index in range(3)
    ]


def write_wav(path):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\x00\x10\x00\xf0" * 320)


def fixture_manifest(tmp_path, *, events=None):
    tmp_path.mkdir(exist_ok=True, parents=True)
    for name in ("dist", "dist/assets", "audio", "overrides"):
        (tmp_path / name).mkdir()
    (tmp_path / "dist/index.html").write_text("<!doctype html><title>C fixture</title>")
    (tmp_path / "dist/assets/app.js").write_text("document.title='C fixture';")
    write_wav(tmp_path / "recording.wav")
    with open_track_database(tmp_path / "facts.sqlite") as database:
        seed(database, events=events)
        for seat in range(3):
            _credential(database, seat)
    document = {
        "port": 8100,
        "database": "facts.sqlite",
        "web_dist": "dist",
        "overrides_dir": "overrides",
        "audio_dir": "audio",
        "tracks": [{"id": "track", "name": "Synthetic local"}],
        "seats": {"default": seats()},
        "tts": {
            "mode": "wav_import",
            "recordings": [
                _recording(text) for text in ("三", "要不起", "覆盖二", "覆盖三")
            ],
        },
    }
    path = tmp_path / "serve.json"
    path.write_text(json.dumps(document, ensure_ascii=False))
    return path, document


def _recording(text):
    return {"text": text, "voice": "offline", "wav_path": "recording.wav"}


def _credential(database, seat):
    token = PLAYER
    if seat:
        token += f"-{seat}"
    credentials.create_credential(
        database.connection,
        credentials.Credential(
            hashlib.sha256(token.encode()).hexdigest(),
            "game",
            seat,
            datetime.now(UTC) + timedelta(days=1),
        ),
    )


def write_manifest(path, document):
    path.write_text(json.dumps(document, ensure_ascii=False))
    return path
