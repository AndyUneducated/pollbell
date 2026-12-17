"""The loud alarm: turn the Mac's volume to 100%, loop a siren, then restore the volume.

The previous volume is also written to a file before it is raised, so if pollbell is killed
hard (power loss, kill -9) it is restored the next time pollbell starts.
On Linux the siren plays through paplay/aplay at the current volume; elsewhere no sound.
"""
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

IS_MAC = sys.platform == "darwin"
HOME = Path.home() / ".pollbell"


def osascript(*args):
    return subprocess.run(["osascript", "-e", *args], check=True, capture_output=True,
                          text=True, timeout=15).stdout


def make_siren(directory=None):
    """Write a full-scale two-tone siren WAV; far louder than system alert sounds."""
    path = Path(directory or tempfile.mkdtemp(prefix="pollbell-")) / "siren.wav"
    if path.exists() and path.stat().st_size > 100000:
        return path
    rate, frames, phase = 44100, bytearray(), 0.0
    for i in range(rate * 2):
        phase += 2 * math.pi * (950 if (i // (rate // 4)) % 2 else 1400) / rate
        frames += struct.pack("<h", int(32000 * max(-1, min(1, 3 * math.sin(phase)))))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return path


def player_command():
    if IS_MAC:
        return ["afplay"]
    for cmd in ("paplay", "aplay"):
        if shutil.which(cmd):
            return [cmd]
    return None


class Alarm:
    def __init__(self, log, home=None):
        self.log = log
        home = Path(home or HOME)
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Shared by every pollbell on this computer, so two alarms cannot leave the volume at 100%.
        self.saved_volume = home / "volume-before-alarm.txt"
        self.player = player_command()
        self.siren = make_siren(home) if self.player else None
        self.lock, self.stop_event, self.thread = threading.Lock(), threading.Event(), None
        if self.saved_volume.exists():  # last run was killed while ringing
            restore_volume(self.saved_volume.read_text(), log)
            self.saved_volume.unlink()

    @property
    def available(self):
        return self.player is not None

    @property
    def ringing(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self, seconds):
        if not self.player or seconds <= 0:
            return
        with self.lock:
            if self.ringing:
                return
            self.stop_event.clear()
            self.thread = threading.Thread(target=self._ring, args=(seconds,), daemon=True)
            self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)

    def _ring(self, seconds):
        old = None
        if IS_MAC:
            try:
                if self.saved_volume.exists():  # another alarm is ringing: keep its "before"
                    old = self.saved_volume.read_text()
                else:
                    old = osascript("get volume settings")
                    fd = os.open(self.saved_volume, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "w") as f:
                        f.write(old)
                osascript("set volume output volume 100 without output muted")
            except (OSError, subprocess.SubprocessError) as e:
                self.log("error", "volume_up_failed", error=str(e))
        end = time.time() + seconds
        try:
            while time.time() < end and not self.stop_event.is_set():
                proc = subprocess.Popen([*self.player, str(self.siren)],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                while proc.poll() is None:
                    if self.stop_event.wait(0.1) or time.time() >= end:
                        proc.terminate()
                        proc.wait()
                if proc.returncode > 0:
                    self.log("error", "siren_failed")
                    self.stop_event.wait(2)
        except OSError:
            self.log("error", "siren_failed")
        finally:
            restore_volume(old, self.log)
            try:
                self.saved_volume.unlink()
            except OSError:
                pass


def restore_volume(old, log):
    volume = re.search(r"output volume:(\d+)", old or "")
    if volume:  # some external displays have no volume control, so no value
        muted = "with" if "output muted:true" in old else "without"
        try:
            osascript(f"set volume output volume {volume[1]} {muted} output muted")
        except (OSError, subprocess.SubprocessError) as e:
            log("error", "volume_restore_failed", error=str(e))
