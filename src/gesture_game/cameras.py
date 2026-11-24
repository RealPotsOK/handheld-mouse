"""Discover camera names in the same order as the capture backend."""

import json
import platform
import subprocess
from pathlib import Path

_AVFOUNDATION_DEVICES = """
import AVFoundation
import Foundation
// Match OpenCV's AVFoundation camera index ordering.
let devices = (AVCaptureDevice.devices(for: .video) + AVCaptureDevice.devices(for: .muxed))
    .sorted { $0.uniqueID.compare($1.uniqueID) == .orderedAscending }
let names = devices.map { $0.localizedName }
print(String(decoding: try JSONEncoder().encode(names), as: UTF8.self))
"""


def list_cameras() -> list[dict]:
    if platform.system() == "Darwin":
        result = subprocess.run(
            ["/usr/bin/swift", "-e", _AVFOUNDATION_DEVICES],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        return [{"index": i, "name": name} for i, name in enumerate(json.loads(result.stdout))]
    if platform.system() == "Linux":
        return [
            {
                "index": int(device.parent.name.removeprefix("video")),
                "name": device.read_text().strip(),
            }
            for device in sorted(Path("/sys/class/video4linux").glob("video*/name"))
        ]
    return []
