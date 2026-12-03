import asyncio
import os
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from tests.server.http.show_media_support import write_audio

from pkddz.server import LocalResources, MediaRegistry
from pkddz.tts import SpeechAudio


@pytest.mark.parametrize(
    "key", ["a" * 63, "A" * 64, "g" * 64, "a" * 64 + "\n", "../a", 1]
)
def test_invalid_seed_rejected(tmp_path, key):
    with pytest.raises(ValueError):
        MediaRegistry(tmp_path, (key,))


def test_valid_batch_atomic_and_cache_key_is_not_content_hash(tmp_path):
    first = write_audio(tmp_path, "a" * 64)
    second = write_audio(tmp_path, "b" * 64)
    registry = MediaRegistry(tmp_path, ("c" * 64,))
    assert registry.register_all((first, second)) == ("a" * 64, "b" * 64)
    assert registry.hashes == frozenset(("a" * 64, "b" * 64, "c" * 64))
    assert first.wav_path.read_bytes() == second.wav_path.read_bytes()
    assert registry.register(first) == "a" * 64
    with pytest.raises(AttributeError):
        registry.hashes.add("d" * 64)


def test_later_failure_preserves_prior_whitelist_and_no_partial_registration(tmp_path):
    first = write_audio(tmp_path, "a" * 64)
    second = write_audio(tmp_path, "b" * 64)
    second.envelope_path.write_text("[false]")
    registry = MediaRegistry(tmp_path, ("c" * 64,))
    with pytest.raises(ValueError):
        registry.register_all((first, second))
    assert registry.hashes == frozenset(("c" * 64,))


@pytest.mark.parametrize("duration", [0, -1, True, 1.0])
def test_invalid_duration(tmp_path, duration):
    audio = write_audio(tmp_path, "a" * 64)
    with pytest.raises(ValueError):
        MediaRegistry(tmp_path).register(replace(audio, duration_ms=duration))


@pytest.mark.parametrize(
    "values", [(), (True,), (float("nan"),), (float("inf"),), ("1",)]
)
def test_invalid_in_memory_envelope(tmp_path, values):
    audio = write_audio(tmp_path, "a" * 64)
    registry = MediaRegistry(tmp_path)
    with pytest.raises(ValueError):
        registry.register(replace(audio, envelope=values))
    assert not registry.hashes


@pytest.mark.parametrize(
    "content",
    ["[]", "[true]", "[NaN]", "[Infinity]", "[1e999]", "{}", '["secret"]', "bad"],
)
def test_invalid_disk_envelope(tmp_path, content):
    audio = write_audio(tmp_path, "a" * 64)
    audio.envelope_path.write_text(content)
    registry = MediaRegistry(tmp_path)
    with pytest.raises(ValueError):
        registry.register(audio)
    assert not registry.hashes


@pytest.mark.parametrize("name", ["a.wav", "A" * 64 + ".wav", "a" * 64 + ".mp3"])
def test_invalid_name_and_untrusted_url(tmp_path, name):
    with pytest.raises(ValueError):
        MediaRegistry(tmp_path).register(SpeechAudio(tmp_path / name, 1, (0.0,)))
    with pytest.raises(ValueError):
        MediaRegistry(tmp_path).register("/media/audio/" + "a" * 64 + ".wav")


@pytest.mark.parametrize("part", ["wav_path", "envelope_path"])
@pytest.mark.parametrize(
    "kind", ["symlink", "hardlink", "directory", "fifo", "missing"]
)
def test_file_inode_boundaries(tmp_path, part, kind):
    audio = write_audio(tmp_path, "a" * 64)
    target = getattr(audio, part)
    saved = tmp_path / "saved"
    target.rename(saved)
    replace_target(target, saved, kind)
    with pytest.raises(ValueError):
        MediaRegistry(tmp_path).register(audio)


def replace_target(target, saved, kind):
    if kind == "symlink":
        target.symlink_to(saved)
    if kind == "hardlink":
        target.hardlink_to(saved)
    if kind == "directory":
        target.mkdir()
    if kind == "fifo":
        os.mkfifo(target)


def test_directory_outside_symlink_alias_and_root_symlink(tmp_path):
    trusted = tmp_path / "trusted"
    trusted.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    audio = write_audio(outside, "a" * 64)
    with pytest.raises(ValueError):
        MediaRegistry(trusted).register(audio)
    alias = tmp_path / "alias"
    alias.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        MediaRegistry(outside).register(
            replace(audio, wav_path=alias / audio.wav_path.name)
        )
    with pytest.raises(ValueError):
        MediaRegistry(alias).register(audio)


@pytest.mark.parametrize("content", [b"not-WAV", b"RIFF\x00\x00\x00\x00WAVE"])
def test_wav_must_decode_nonempty(tmp_path, content):
    audio = write_audio(tmp_path, "a" * 64)
    audio.wav_path.write_bytes(content)
    with pytest.raises(ValueError):
        MediaRegistry(tmp_path).register(audio)


def test_config_positional_compatibility_and_dual_source_rejected(tmp_path):
    registry = MediaRegistry(tmp_path, ("a" * 64,))
    old = LocalResources(tmp_path, tmp_path, frozenset(("a" * 64,)), set())
    assert old.media_registry is None
    assert replace(old, media_registry=registry).audio_hashes == old.audio_hashes
    with pytest.raises(ValueError):
        replace(old, media_registry=MediaRegistry(tmp_path / "other"))
    with pytest.raises(ValueError):
        replace(old, media_registry=MediaRegistry(tmp_path))


def test_parallel_registration_does_not_erase_successes(tmp_path):
    first = write_audio(tmp_path, "a" * 64)
    second = write_audio(tmp_path, "b" * 64)
    registry = MediaRegistry(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(registry.register, (first, second)))
    assert set(results) == registry.hashes == {"a" * 64, "b" * 64}


def test_batch_cancellation_after_first_validation_does_not_commit(
    tmp_path, monkeypatch
):
    first = write_audio(tmp_path, "a" * 64)
    second = write_audio(tmp_path, "b" * 64)
    registry = MediaRegistry(tmp_path, ("c" * 64,))
    validate = registry._validate

    def cancel_later(audio):
        if audio == second:
            raise asyncio.CancelledError
        return validate(audio)

    monkeypatch.setattr(registry, "_validate", cancel_later)
    with pytest.raises(asyncio.CancelledError):
        registry.register_all((first, second))
    assert registry.hashes == frozenset(("c" * 64,))


@pytest.mark.parametrize("kind", ["empty", "truncated"])
def test_wav_frames_must_exist_and_decode_fully(tmp_path, kind):
    audio = write_audio(tmp_path, "a" * 64)
    if kind == "empty":
        with wave.open(str(audio.wav_path), "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(8000)
            stream.writeframes(b"")
    else:
        audio.wav_path.write_bytes(audio.wav_path.read_bytes()[:-2])
    with pytest.raises(ValueError):
        MediaRegistry(tmp_path).register(audio)
