"""可选本机 FFmpeg/FFprobe 消费回归；不作为运行时依赖，不播放。"""

import asyncio
import json
import shutil

import pytest

from pkddz.show.export import ExportError, render_srt


@pytest.fixture
def media_tools():
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("可选真实消费回归需要本机 ffmpeg 和 ffprobe")
    return ffmpeg, ffprobe


def speech_timeline(text):
    common = {"event_seq": 1, "start_ms": 100, "duration_ms": 100}
    return {
        "game_id": "g_consumer",
        "rev": 1,
        "duration_ms": 1000,
        "seats": [],
        "markers": [],
        "clips": [
            {
                **common,
                "id": "e1:subtitle",
                "track": "subtitle",
                "payload": {"seat": 0, "text": text},
            },
            {
                **common,
                "id": "e1:audio:0",
                "track": "audio:0",
                "payload": {"src": "local", "envelope": "local.env.json"},
            },
        ],
    }


async def command(arguments):
    process = await asyncio.create_subprocess_exec(
        *arguments,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode()
    return stdout.decode()


async def consume(path, media_tools):
    ffmpeg, ffprobe = media_tools
    target = path.with_suffix(".ass")
    await command([ffmpeg, "-v", "error", "-y", "-i", str(path), str(target)])
    decoded = target.read_text(encoding="utf-8").splitlines()
    dialogues = [
        line.split(",", 9)[9] for line in decoded if line.startswith("Dialogue:")
    ]
    packets = json.loads(
        await command(
            [
                ffprobe,
                "-v",
                "error",
                "-show_packets",
                "-of",
                "json",
                str(path),
            ]
        )
    )["packets"]
    return dialogues, packets


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("你 & 我，1 < 2，3 > 2。", "你 & 我，1 < 2，3 > 2。"),
        ("&", "&"),
        ("<", "<"),
        (">", ">"),
        ("&amp;", "&amp;"),
        ("第一行！\r\n第二行？", r"第一行！\N第二行？"),
        ("甲 --> 乙", "甲 --> 乙"),
        ("a < b，c > d", "a < b，c > d"),
        ("1:2 --> 3号", "1:2 --> 3号"),
        ("< b，c >", "< b，c >"),
        ("< word>", "< word>"),
        ("<<word>", "<<word>"),
        ("<b，c>", "<b，c>"),
        ("牌数 < 10，分数 > 2", "牌数 < 10，分数 > 2"),
        ("1:2 --> 3:4", "1:2 --> 3:4"),
        ("00:00:01,000 --> 3号", "00:00:01,000 --> 3号"),
        ("00:00:01 --> 00:00:02", "00:00:01 --> 00:00:02"),
        ("前缀00:00:01,000 --> 00:00:02,000", "前缀00:00:01,000 --> 00:00:02,000"),
    ],
)
async def test_real_consumer_preserves_plain_text(
    tmp_path, media_tools, text, expected
):
    exported = tmp_path / "exported.srt"
    exported.write_text(render_srt(speech_timeline(text)), encoding="utf-8")
    dialogues, packets = await consume(exported, media_tools)
    assert dialogues == [expected]
    assert len(packets) == 1
    assert packets[0]["pts_time"] == "0.100000"
    assert packets[0]["duration_time"] == "0.100000"
    control = tmp_path / "raw.srt"
    control.write_text(
        "1\n00:00:00,100 --> 00:00:00,200\n" + text + "\n\n",
        encoding="utf-8",
    )
    assert (await consume(control, media_tools))[0] == dialogues


@pytest.mark.parametrize(
    ("text", "expected_count"),
    [
        ("<b>普通文字</b>", 1),
        ("< b >普通文字", 1),
        ("比较 a<b 且 c>d", 1),
        ("<word>", 1),
        ("<2>", 1),
        ("<>", 1),
        ("正常\n\n2\n00:00:01,000 --> 00:00:02,000\n伪造", 2),
        ("正常\n0:0:1,0 --> 0:0:2,0\n伪造", 2),
        ("正常\n-0:0:1,0 --> +0:0:2,0\n伪造", 2),
    ],
)
async def test_real_consumer_explains_rejected_syntax(
    tmp_path,
    media_tools,
    text,
    expected_count,
):
    with pytest.raises(ExportError):
        render_srt(speech_timeline(text))
    raw = tmp_path / "unsupported.srt"
    raw.write_text(
        "1\n00:00:00,100 --> 00:00:00,200\n" + text + "\n\n",
        encoding="utf-8",
    )
    dialogues, packets = await consume(raw, media_tools)
    assert len(packets) == expected_count
    assert dialogues != [text]
