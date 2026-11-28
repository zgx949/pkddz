import asyncio
import sys


async def test_fresh_package_import_has_no_synthesis_or_file_io():
    script = """
import asyncio
from pathlib import Path

def forbidden(*args, **kwargs):
    raise AssertionError('TTS import attempted file IO or process execution')

asyncio.create_subprocess_exec = forbidden
Path.mkdir = forbidden
Path.open = forbidden
Path.read_bytes = forbidden
Path.write_bytes = forbidden
Path.write_text = forbidden

from pkddz.tts import (
    TTSProvider, SpeechAudio, TTSError, InvalidAudioError, SynthesisError,
    MacOSSayProvider, WavImportProvider, speech_text,
)

assert speech_text(None, kind='pair', text='33') == '对三'
"""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        script,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode()
    assert stdout == b""
