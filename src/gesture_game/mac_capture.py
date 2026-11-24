"""Read macOS webcam frames with FFmpeg's AVFoundation input."""

import os
import select
import subprocess
import time

import numpy as np


class MacCapture:
    def __init__(self, name: str, width: int, height: int, fps: int):
        self.width = width
        self.height = height
        self.process = subprocess.Popen(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "avfoundation",
                "-probesize",
                "32",
                "-analyzeduration",
                "0",
                "-framerate",
                str(fps),
                "-i",
                f"{name}:none",
                "-vf",
                f"scale={width}:{height}",
                "-pix_fmt",
                "bgr24",
                "-threads",
                "1",
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "pipe:1",
            ],
            stdout=subprocess.PIPE,
        )

    def isOpened(self):
        return self.process.poll() is None

    def read(self):
        stream = self.process.stdout
        size = self.width * self.height * 3
        data = bytearray()
        deadline = time.monotonic() + 4
        while len(data) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([stream], [], [], remaining)[0]:
                self.release()
                return False, None
            chunk = os.read(stream.fileno(), size - len(data))
            if not chunk:
                return False, None
            data.extend(chunk)
        return True, np.frombuffer(data, dtype=np.uint8).reshape(self.height, self.width, 3)

    def release(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process.stdout.close()
