#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bridge ikernel's guest speaker stream (IDAU) to Linux PipeWire or ALSA."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
from typing import Callable, Optional, Sequence


AUDIO_MAGIC = 0x55414449  # 'IDAU'
HEADER_STRUCT = struct.Struct("<4I")

_PW_FORMATS = {16: "s16", 24: "s24", 32: "s32"}
_ALSA_FORMATS = {16: "S16_LE", 24: "S24_LE", 32: "S32_LE"}


def parse_audio_header(data: bytes) -> tuple[int, int, int]:
    """Validate a 16-byte IDAU header and return (rate, channels, bits)."""
    if len(data) != HEADER_STRUCT.size:
        raise ValueError(f"expected {HEADER_STRUCT.size}-byte audio header, got {len(data)}")
    magic, rate, channels, bits = HEADER_STRUCT.unpack(data)
    if magic != AUDIO_MAGIC:
        raise ValueError(f"unexpected audio magic: {magic:#x}")
    if rate == 0 or rate > 384000:
        raise ValueError(f"invalid sample rate: {rate}")
    if channels == 0 or channels > 16:
        raise ValueError(f"invalid channel count: {channels}")
    if bits not in _PW_FORMATS:
        raise ValueError(f"unsupported sample width: {bits}")
    return rate, channels, bits


def build_player_command(
    rate: int,
    channels: int,
    bits: int,
    which: Callable[[str], Optional[str]] = shutil.which,
    preferred_player: Optional[str] = None,
) -> Optional[list[str]]:
    """Build a raw-PCM playback command for PipeWire (pw-play) or ALSA (aplay)."""
    if bits not in _PW_FORMATS:
        return None

    order: Sequence[str]
    if preferred_player:
        order = (preferred_player,)
    else:
        order = ("pw-play", "aplay")

    for candidate in order:
        name = Path(candidate).name
        resolved = candidate if Path(candidate).is_file() else which(candidate)
        if not resolved:
            continue
        if name == "pw-play":
            return [
                resolved,
                "--rate",
                str(rate),
                "--channels",
                str(channels),
                "--format",
                _PW_FORMATS[bits],
                "-",
            ]
        if name == "aplay":
            return [
                resolved,
                "-q",
                "-t",
                "raw",
                "-f",
                _ALSA_FORMATS[bits],
                "-r",
                str(rate),
                "-c",
                str(channels),
                "-",
            ]
    return None


def recv_exact(sock: socket.socket, count: int) -> bytes:
    """Receive exactly `count` bytes or raise EOFError on disconnect."""
    buf = bytearray()
    while len(buf) < count:
        chunk = sock.recv(count - len(buf))
        if not chunk:
            raise EOFError("audio link closed")
        buf += chunk
    return bytes(buf)


def stream_audio_connection(
    sock: socket.socket,
    which: Callable[[str], Optional[str]] = shutil.which,
    preferred_player: Optional[str] = None,
    popen=subprocess.Popen,
) -> None:
    """Read the IDAU format header and stream PCM frames into the host audio sink."""
    header = recv_exact(sock, HEADER_STRUCT.size)
    rate, channels, bits = parse_audio_header(header)
    cmd = build_player_command(
        rate, channels, bits, which=which, preferred_player=preferred_player
    )
    if not cmd:
        raise RuntimeError("no supported Linux audio player found (pw-play or aplay)")

    player = popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=sys.stderr,
        close_fds=True,
    )
    try:
        assert player.stdin is not None
        while True:
            chunk = sock.recv(16384)
            if not chunk:
                break
            player.stdin.write(chunk)
            player.stdin.flush()
    except (BrokenPipeError, EOFError, OSError):
        pass
    finally:
        try:
            if player.stdin is not None:
                player.stdin.close()
        except OSError:
            pass
        try:
            player.terminate()
            player.wait(timeout=1.5)
        except (OSError, subprocess.TimeoutExpired):
            try:
                player.kill()
                player.wait(timeout=1.0)
            except OSError:
                pass


def connect_and_serve(
    audio_socket: Optional[str],
    host: str,
    port: int,
    preferred_player: Optional[str] = None,
) -> int:
    """Continuously connect to ikernel's audio link and forward PCM to Linux audio."""
    stopping = False

    def _stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    while not stopping:
        sock: Optional[socket.socket] = None
        try:
            if audio_socket:
                if not os.path.exists(audio_socket):
                    time.sleep(0.25)
                    continue
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.connect(audio_socket)
            else:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.connect((host, port))
            stream_audio_connection(sock, preferred_player=preferred_player)
        except (FileNotFoundError, ConnectionRefusedError, ConnectionResetError, EOFError, OSError):
            if stopping:
                break
            time.sleep(0.25)
        except (ValueError, RuntimeError) as exc:
            print(f"host-audio: {exc}", file=sys.stderr, flush=True)
            if stopping:
                break
            time.sleep(1.0)
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Forward ikernel audio link to Linux PipeWire/ALSA")
    parser.add_argument("--audio-socket", default="", help="ikernel Unix audio socket path")
    parser.add_argument("--host", default="127.0.0.1", help="ikernel audio TCP host")
    parser.add_argument("--port", type=int, default=27043, help="ikernel audio TCP port")
    parser.add_argument("--player", default="", help="explicit player binary (pw-play or aplay)")
    args = parser.parse_args(argv)
    return connect_and_serve(
        audio_socket=args.audio_socket or None,
        host=args.host,
        port=args.port,
        preferred_player=args.player or None,
    )


if __name__ == "__main__":
    raise SystemExit(main())
