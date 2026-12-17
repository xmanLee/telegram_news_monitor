from __future__ import annotations

import asyncio
import logging
import math
import struct
import sys
import wave
from pathlib import Path

log = logging.getLogger("telegram_news_monitor.music")

RATE = 22050
# 一段自写的短旋律，用来在私聊超时后提醒，不依赖外部曲库。
PHRASE = [
    (659.25, 0.32),
    (0, 0.08),
    (783.99, 0.32),
    (0, 0.08),
    (523.25, 0.48),
    (659.25, 0.28),
    (587.33, 0.42),
    (523.25, 0.7),
    (0, 0.16),
    (392.00, 0.28),
    (523.25, 0.36),
    (659.25, 0.9),
]


def ensure_track(path: Path) -> Path:
    if path.exists() and path.stat().st_size > 1000:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    samples = _render(PHRASE + [(0, 0.22)] + PHRASE)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(b"".join(samples))
    return path


def _render(notes: list[tuple[float, float]]) -> list[bytes]:
    frames: list[bytes] = []
    for freq, seconds in notes:
        count = int(RATE * seconds)
        for index in range(count):
            if freq <= 0:
                frames.append(struct.pack("<h", 0))
                continue
            progress = index / count
            attack = min(1.0, index / (RATE * 0.03))
            release = min(1.0, (count - index) / (RATE * 0.08))
            envelope = attack * release * (1 - 0.25 * progress)
            t = index / RATE
            wave_value = math.sin(2 * math.pi * freq * t)
            wave_value += 0.25 * math.sin(2 * math.pi * freq * 2 * t)
            sample = int(max(-1, min(1, wave_value * envelope * 0.32)) * 32767)
            frames.append(struct.pack("<h", sample))
    return frames


class MusicPlayer:
    def __init__(self) -> None:
        self._proc: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    def looping(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self, path: Path) -> None:
        if self.looping():
            return
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._loop(path))

    async def _loop(self, path: Path) -> None:
        log.info("私聊超时，开始循环播放提醒音乐")
        while not self._stop.is_set():
            if sys.platform != "darwin":
                log.info("应循环播放提醒音乐：%s", path.name)
                await asyncio.sleep(5)
                continue
            started = asyncio.get_running_loop().time()
            self._proc = await asyncio.create_subprocess_exec(
                "afplay",
                str(path),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            finished = asyncio.create_task(self._proc.wait())
            stopped = asyncio.create_task(self._stop.wait())
            done, pending = await asyncio.wait(
                {finished, stopped},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if self._stop.is_set():
                if self._proc.returncode is None:
                    self._proc.terminate()
                break
            if asyncio.get_running_loop().time() - started < 0.5:
                await asyncio.sleep(1)

    def stop(self) -> None:
        playing = self.looping() or (self._proc is not None and self._proc.returncode is None)
        self._stop.set()
        if self._proc is not None and self._proc.returncode is None:
            self._proc.kill()
        if playing:
            log.info("私聊已处理，停止提醒音乐")
