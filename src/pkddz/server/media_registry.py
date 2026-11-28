"""server 可信 TTS 媒体能力登记；实例白名单只在整批文件验证后提交。"""

import io
import json
import math
import os
import re
import stat
import wave
from collections.abc import Iterable, Sequence
from pathlib import Path
from threading import Lock

from pkddz.tts import SpeechAudio

_HASH = re.compile(r"[0-9a-f]{64}\Z")


class MediaRegistry:
    """绑定可信音频目录；非法种子或媒体抛 ValueError，不扫描目录。

    种子兼容 T24 的既有白名单，不要求旧 WAV 具备新的登记格式。
    注册入口只接受可信提供方的 SpeechAudio，不接受时间轴 URL。
    """

    def __init__(self, audio_dir: Path, initial_hashes: Iterable[str] = ()) -> None:
        """保存目录和严格小写 64hex 种子；每个实例独立持有集合与锁。"""
        hashes = tuple(initial_hashes)
        if any(not isinstance(key, str) or not _HASH.fullmatch(key) for key in hashes):
            raise ValueError("Invalid media seed")
        self._audio_dir = audio_dir
        # 并行编译只在一次集合提交时持锁，不撤回其他调用已有的能力。
        self._hashes = frozenset(hashes)
        self._lock = Lock()

    @property
    def audio_dir(self) -> Path:
        """返回构造时显式绑定的可信目录。"""
        return self._audio_dir

    @property
    def hashes(self) -> frozenset[str]:
        """返回不可变白名单快照，不暴露实例可变状态。"""
        with self._lock:
            return self._hashes

    def register(self, audio: SpeechAudio) -> str:
        """验证单个可信媒体对并登记；无效时抛 ValueError 且无新增。"""
        return self.register_all((audio,))[0]

    def register_all(self, audios: Sequence[SpeechAudio]) -> tuple[str, ...]:
        """全量预校验后一次提交；失败或取消不影响任何已有登记。"""
        try:
            keys = tuple(self._validate(audio) for audio in audios)
        except (OSError, ValueError, EOFError, wave.Error) as error:
            raise ValueError("Invalid media resource") from error
        with self._lock:
            self._hashes = self._hashes.union(keys)
        return keys

    def _validate(self, audio: SpeechAudio) -> str:
        key = _audio_key(audio)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        descriptor = os.open(self._audio_dir, flags)
        try:
            _require_parent(descriptor, audio.wav_path.parent)
            _require_parent(descriptor, audio.envelope_path.parent)
            _validate_wav(_read_file(descriptor, f"{key}.wav"))
            _validate_envelope(_read_file(descriptor, f"{key}.env.json"))
        finally:
            os.close(descriptor)
        return key


def _audio_key(audio: SpeechAudio) -> str:
    if not isinstance(audio, SpeechAudio):
        raise ValueError("Expected trusted speech audio")
    path = audio.wav_path
    if path.suffix != ".wav" or _HASH.fullmatch(path.stem) is None:
        raise ValueError("Invalid media name")
    if audio.envelope_path.name != f"{path.stem}.env.json":
        raise ValueError("Invalid envelope name")
    if type(audio.duration_ms) is not int or audio.duration_ms <= 0:
        raise ValueError("Invalid media duration")
    if not audio.envelope or not all(_finite_number(value) for value in audio.envelope):
        raise ValueError("Invalid speech envelope")
    return path.stem


def _finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_envelope(content: bytes) -> None:
    values = json.loads(content)
    if not isinstance(values, list) or not values:
        raise ValueError("Invalid media envelope")
    if not all(_finite_number(value) for value in values):
        raise ValueError("Invalid media envelope")


def _require_parent(descriptor: int, parent: Path) -> None:
    expected = os.fstat(descriptor)
    actual = parent.stat(follow_symlinks=False)
    if not stat.S_ISDIR(actual.st_mode) or (actual.st_dev, actual.st_ino) != (
        expected.st_dev,
        expected.st_ino,
    ):
        raise ValueError("Media directory mismatch")


def _read_file(descriptor: int, name: str) -> bytes:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    source = os.open(name, flags, dir_fd=descriptor)
    with os.fdopen(source, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Invalid media file")
        return stream.read()


def _validate_wav(content: bytes) -> None:
    with wave.open(io.BytesIO(content), "rb") as stream:
        frames = stream.getnframes()
        expected = frames * stream.getnchannels() * stream.getsampwidth()
        if frames <= 0 or len(stream.readframes(frames)) != expected:
            raise ValueError("Invalid media WAV")
