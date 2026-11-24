"""Bring the Gesture Control Console to the front from the handle (ring + top held for 1 s).

On macOS an existing console tab in a running Chrome or Safari is selected and raised, so holding
the chord never piles up duplicate tabs. Otherwise the console's mouse page opens in the default
browser. Opening runs on its own thread: the controller frame loop never waits for a browser.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import webbrowser

_RAISE_TAB = """
on run argv
  set prefixes to argv
  if application "Google Chrome" is running then
    tell application "Google Chrome"
      repeat with w in windows
        set i to 0
        repeat with t in tabs of w
          set i to i + 1
          repeat with p in prefixes
            if URL of t starts with (p as text) then
              set active tab index of w to i
              set index of w to 1
              activate
              return "chrome"
            end if
          end repeat
        end repeat
      end repeat
    end tell
  end if
  if application "Safari" is running then
    tell application "Safari"
      repeat with w in windows
        repeat with t in tabs of w
          repeat with p in prefixes
            if URL of t starts with (p as text) then
              set current tab of w to t
              set index of w to 1
              activate
              return "safari"
            end if
          end repeat
        end repeat
      end repeat
    end tell
  end if
  return ""
end run
"""


def console_origin(host: str, port: int) -> str:
    local = host in {"0.0.0.0", "::", "", "127.0.0.1", "localhost", "::1"}
    return f"http://{'127.0.0.1' if local else host}:{port}"


class ConsoleOpener:
    def __init__(self, origin: str, page: str = "/mouse") -> None:
        self.origin = origin.rstrip("/")
        self.url = self.origin + page
        prefixes = {self.origin}
        if "://127.0.0.1:" in self.origin:
            prefixes.add(self.origin.replace("://127.0.0.1:", "://localhost:"))
        self._prefixes = sorted(prefixes)
        self._busy = threading.Lock()

    def __call__(self) -> None:
        if not self._busy.acquire(blocking=False):
            return  # Already opening: one chord, one console.
        threading.Thread(target=self._run, name="open-console", daemon=True).start()

    def _run(self) -> None:
        try:
            if sys.platform == "darwin":
                if self._raise_existing():
                    return
                subprocess.run(["open", self.url], check=False, timeout=10)
            else:
                webbrowser.open(self.url)
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            self._busy.release()

    def _raise_existing(self) -> bool:
        try:
            result = subprocess.run(
                ["osascript", "-", *self._prefixes],
                input=_RAISE_TAB, capture_output=True, text=True, check=False, timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return result.returncode == 0 and bool(result.stdout.strip())
