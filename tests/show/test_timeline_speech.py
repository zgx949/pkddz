import wave
from dataclasses import dataclass
from pathlib import Path

import pytest

from pkddz.engine import ActionPlayed, ActionPlayedPayload, Seat, WireMove
from pkddz.show.compile._speech import resolve_speech
from pkddz.tts import SpeechAudio, TTSError, WavImportProvider


def action(taunt=None, *, seat=Seat.LANDLORD, kind="pair", text="33"):
    return ActionPlayed(
        game_id="g_speech",
        seq=3,
        ts="2026-11-28T00:00:00Z",
        game_clock_ms=100,
        payload=ActionPlayedPayload(
            turn_id=1,
            seat=seat,
            request_id="r1",
            move=WireMove(kind=kind, main_rank=0, length=1, text=text),
            card_ids=(0, 1),
            taunt=taunt,
            emotion=None,
            reason=None,
        ),
    )


@dataclass
class FakeProvider:
    """返回确定性音频并记录音色选择。"""

    audio: SpeechAudio
    calls: list

    async def synthesize(self, text, voice_id):
        """不读取时钟或文件。"""
        self.calls.append((text, voice_id))
        return self.audio


@pytest.mark.parametrize("taunt", [None, "", " \n", "对三"])
@pytest.mark.parametrize("seat", list(Seat))
async def test_system_speech_and_role_voice(taunt, seat):
    event = action(taunt, seat=seat)
    before = event.model_dump_json()
    audio = SpeechAudio(Path("/private/cache/ab12.wav"), 41, (0.1, 0.2, 0.3))
    provider = FakeProvider(audio, [])
    cue = await resolve_speech(event, provider, f"voice_{seat}")
    assert provider.calls == [("对三", f"voice_{seat}")]
    assert cue.text == "对三"
    assert cue.audio.duration_ms == 41
    assert cue.source == "/media/audio/ab12.wav"
    assert cue.envelope == "/media/audio/ab12.env.json"
    assert cue.audio.envelope == (0.1, 0.2, 0.3)
    assert event.model_dump_json() == before


async def test_pass_and_original_taunt():
    audio = SpeechAudio(Path("aa.wav"), 20, (0.0,))
    provider = FakeProvider(audio, [])
    cue = await resolve_speech(action(kind="pass", text="PASS"), provider, "v1")
    assert cue.text == "要不起"
    cue = await resolve_speech(action(" 台词 "), provider, "v2")
    assert cue.text == " 台词 "
    assert provider.calls == [("要不起", "v1"), (" 台词 ", "v2")]


@pytest.mark.parametrize(
    "path,duration",
    [("bad.wav", 0), ("aa.mp3", 20), ("voice.wav", 20), ("aa.wav", 1.5)],
)
async def test_invalid_provider_binding_fails(path, duration):
    provider = FakeProvider(SpeechAudio(Path(path), duration, (0.0,)), [])
    with pytest.raises(TTSError):
        await resolve_speech(action(), provider, "v")


async def test_local_wav_duration_envelope_and_missing_resource(tmp_path):
    recording = tmp_path / "original.wav"
    with wave.open(str(recording), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(11025)
        output.writeframes(b"\0\0" * 442)
    provider = WavImportProvider(tmp_path / "cache", {("对三", "v"): recording})
    cue = await resolve_speech(action(), provider, "v")
    # ceil(442 / 11025 * 1000) = 41; three 20ms windows, last partial.
    assert cue.audio.duration_ms == 41
    assert cue.audio.envelope == (0.0, 0.0, 0.0)
    assert cue.source.endswith(".wav")
    assert cue.source.removesuffix(".wav") + ".env.json" == cue.envelope
    assert await resolve_speech(action(), provider, "v") == cue
    with pytest.raises(TTSError, match="没有匹配"):
        await resolve_speech(action(), provider, "missing")
    recording.unlink()
    with pytest.raises(TTSError, match="无法读取"):
        await resolve_speech(action(), provider, "v")
