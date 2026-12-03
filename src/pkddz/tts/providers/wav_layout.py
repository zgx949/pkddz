"""在 TTS 文件边界校验 RIFF 块范围及整数 PCM 的原始帧布局。"""

import struct
from dataclasses import dataclass
from typing import BinaryIO

from pkddz.tts.base import InvalidAudioError

RIFF_HEADER_BYTES = 12
CHUNK_HEADER_BYTES = 8
PCM_FORMAT_BYTES = 16
EXTRA_SIZE_BYTES = 2
EXTENSIBLE_EXTRA_BYTES = 22
EXTENSIBLE_FORMAT_BYTES = PCM_FORMAT_BYTES + EXTRA_SIZE_BYTES + EXTENSIBLE_EXTRA_BYTES
PCM_FORMAT_TAG = 0x0001
EXTENSIBLE_FORMAT_TAG = 0xFFFE
PCM_SUBFORMAT = bytes.fromhex("0100000000001000800000aa00389b71")
BITS_PER_BYTE = 8
SUPPORTED_BITS = (8, 16, 24, 32)
REQUIRED_CHUNKS = (b"fmt ", b"data")


@dataclass(frozen=True)
class _Chunk:
    name: bytes
    offset: int
    size: int
    next_offset: int


def validate_layout(source: BinaryIO) -> None:
    """校验实际 RIFF/chunk 范围、PCM 对齐及整帧数据，坏布局抛领域异常。

    不用 wave 向下取整后的 nframes 证明完整性；未知附加块可跳过。
    兼容标准库 wave 写出的末尾奇数 data 无 pad，其余块按偶数字节对齐。
    """
    chunks = _scan_chunks(source, _riff_end(source))
    if not all(name in chunks for name in REQUIRED_CHUNKS):
        raise InvalidAudioError("WAV 缺少 fmt 或 data 块")
    frame_size = _frame_size(source, chunks[b"fmt "])
    if chunks[b"data"].size % frame_size:
        raise InvalidAudioError("WAV 的 data 长度不是完整 PCM 帧")


def _read_exact(source: BinaryIO, size: int) -> bytes:
    data = source.read(size)
    if len(data) != size:
        raise InvalidAudioError("WAV 的 RIFF 或块头被截断")
    return data


def _riff_end(source: BinaryIO) -> int:
    source.seek(0, 2)
    physical_size = source.tell()
    source.seek(0)
    header = _read_exact(source, RIFF_HEADER_BYTES)
    riff_end: int = struct.unpack("<I", header[4:8])[0] + CHUNK_HEADER_BYTES
    if header[:4] != b"RIFF" or header[8:] != b"WAVE":
        raise InvalidAudioError("文件不是 RIFF/WAVE")
    if riff_end != physical_size or riff_end < RIFF_HEADER_BYTES:
        raise InvalidAudioError("RIFF 声明长度与实际文件不符")
    return riff_end


def _scan_chunks(source: BinaryIO, riff_end: int) -> dict[bytes, _Chunk]:
    chunks: dict[bytes, _Chunk] = {}
    while source.tell() < riff_end:
        chunk = _read_chunk(source, riff_end)
        if chunk.name in REQUIRED_CHUNKS:
            if chunk.name in chunks:
                raise InvalidAudioError("WAV 的 fmt 或 data 块重复")
            chunks[chunk.name] = chunk
        source.seek(chunk.next_offset)
    return chunks


def _read_chunk(source: BinaryIO, riff_end: int) -> _Chunk:
    if riff_end - source.tell() < CHUNK_HEADER_BYTES:
        raise InvalidAudioError("RIFF 内的块头不完整")
    name, size = struct.unpack("<4sI", _read_exact(source, CHUNK_HEADER_BYTES))
    offset = source.tell()
    data_end = offset + size
    if data_end > riff_end:
        raise InvalidAudioError("WAV 子块越过 RIFF 边界")
    next_offset = data_end + size % 2
    if name == b"data" and data_end == riff_end:
        next_offset = data_end
    if next_offset > riff_end:
        raise InvalidAudioError("WAV 子块缺少对齐字节")
    return _Chunk(name, offset, size, next_offset)


def _frame_size(source: BinaryIO, chunk: _Chunk) -> int:
    if chunk.size < PCM_FORMAT_BYTES:
        raise InvalidAudioError("WAV 的 fmt 块不完整")
    source.seek(chunk.offset)
    format_tag, channels, rate, byte_rate, alignment, bits = struct.unpack(
        "<HHIIHH", _read_exact(source, PCM_FORMAT_BYTES)
    )
    if bits not in SUPPORTED_BITS or channels <= 0 or rate <= 0:
        raise InvalidAudioError("WAV 的 PCM 通道、采样率或位深无效")
    frame_size: int = channels * (bits // BITS_PER_BYTE)
    if alignment != frame_size or byte_rate != rate * frame_size:
        raise InvalidAudioError("WAV 的 PCM 帧对齐或字节率不符")
    _validate_format(source, chunk, format_tag, bits)
    return frame_size


def _validate_format(
    source: BinaryIO, chunk: _Chunk, format_tag: int, container_bits: int
) -> None:
    if format_tag == PCM_FORMAT_TAG:
        return
    if format_tag != EXTENSIBLE_FORMAT_TAG:
        raise InvalidAudioError("只支持普通或扩展整数 PCM WAV")
    _validate_extensible(source, chunk, container_bits)


def _validate_extensible(source: BinaryIO, chunk: _Chunk, container_bits: int) -> None:
    if chunk.size < EXTENSIBLE_FORMAT_BYTES:
        raise InvalidAudioError("WAV 的扩展 fmt 头不完整")
    extra_size, valid_bits, _channel_mask, subformat = struct.unpack(
        "<HHI16s", _read_exact(source, EXTRA_SIZE_BYTES + EXTENSIBLE_EXTRA_BYTES)
    )
    # Microsoft WAVEFORMATEX/EXTENSIBLE：cbSize 不含自身，至少 22，且须实存。
    actual_extra_size = chunk.size - PCM_FORMAT_BYTES - EXTRA_SIZE_BYTES
    if extra_size < EXTENSIBLE_EXTRA_BYTES or extra_size != actual_extra_size:
        raise InvalidAudioError("WAV 的扩展 cbSize 与实际 fmt 长度不符")
    if valid_bits > container_bits:
        raise InvalidAudioError("WAV 的有效采样位数超过容器位数")
    if subformat != PCM_SUBFORMAT:
        raise InvalidAudioError("只支持扩展 WAV 的整数 PCM 子格式")
