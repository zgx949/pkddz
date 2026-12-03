"""Explicit command-line inputs for the local serve process."""

import argparse
import os
from pathlib import Path

from pkddz.server.director.referee_models import RefereeAuth


def arguments() -> argparse.Namespace:
    """Parse the existing mutually exclusive referee credential sources."""
    parser = argparse.ArgumentParser(description="显式本机服务")
    parser.add_argument("manifest", type=Path)
    tokens = parser.add_mutually_exclusive_group(required=True)
    tokens.add_argument("--referee-token-file", type=Path)
    tokens.add_argument("--referee-token-env")
    parser.add_argument("--port", type=int)
    parser.add_argument("--start-games", action="store_true")
    return parser.parse_args()


def token(options: argparse.Namespace) -> str:
    """Read only the explicitly selected referee credential."""
    if options.referee_token_file is not None:
        value = options.referee_token_file.read_text(encoding="utf-8").strip()
    else:
        value = os.environ.get(options.referee_token_env, "").strip()
    return RefereeAuth(value).token
