"""Browser platform matrix and the code that opens a browser for one platform.

A platform is one row of e2e/platforms.yaml. Each test agent runs every scenario
on exactly one platform, so the matrix size is the number of parallel agents.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

import yaml

MATRIX_FILE = Path(__file__).with_name("platforms.yaml")
BROWSERSTACK_WS = "wss://cdp.browserstack.com/playwright"
BROWSERSTACK_HOST = "bs-local.com"  # resolves to the tunnel's localhost on every BrowserStack browser, Safari included

# BrowserStack Playwright `browser` capability -> Playwright engine used to connect.
BS_ENGINES = {
    "chrome": "chromium", "edge": "chromium", "playwright-chromium": "chromium",
    "playwright-firefox": "firefox", "playwright-webkit": "webkit",
}
LOCAL_ENGINES = ("chromium", "firefox", "webkit")


class MatrixError(ValueError):
    pass


@dataclass(frozen=True)
class Platform:
    id: str
    provider: str                  # "local" | "browserstack"
    browser: str                   # local: chromium/firefox/webkit; BrowserStack: see BS_ENGINES
    os: str = ""
    os_version: str = ""
    browser_version: str = ""
    viewport: tuple[int, int] = (1366, 900)
    mobile: bool = False           # emulate a phone (touch + small viewport) in the chosen browser
    tags: tuple[str, ...] = field(default_factory=tuple)

    @property
    def engine(self) -> str:
        return BS_ENGINES[self.browser] if self.provider == "browserstack" else self.browser

    @property
    def label(self) -> str:
        bits = [self.browser, self.browser_version, self.os, self.os_version, "mobile" if self.mobile else ""]
        return " ".join(b for b in bits if b)


def _platform(raw: dict, provider: str) -> Platform:
    pid = str(raw.get("id") or "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", pid):
        raise MatrixError(f"Platform id {pid!r} must be lowercase letters, digits and dashes.")
    browser = str(raw.get("browser") or "")
    allowed = BS_ENGINES if provider == "browserstack" else LOCAL_ENGINES
    if browser not in allowed:
        raise MatrixError(f"{pid}: browser {browser!r} is not one of {sorted(allowed)} for {provider}.")
    if provider == "browserstack" and not (raw.get("os") and raw.get("os_version")):
        raise MatrixError(f"{pid}: BrowserStack platforms need os and os_version.")
    vp = raw.get("viewport") or ([390, 844] if raw.get("mobile") else [1366, 900])
    if not (isinstance(vp, list) and len(vp) == 2 and all(isinstance(n, int) and 200 <= n <= 4000 for n in vp)):
        raise MatrixError(f"{pid}: viewport must be [width, height].")
    return Platform(id=pid, provider=provider, browser=browser, os=str(raw.get("os") or ""),
                    os_version=str(raw.get("os_version") or ""), browser_version=str(raw.get("browser_version") or ""),
                    viewport=(vp[0], vp[1]), mobile=bool(raw.get("mobile")), tags=tuple(raw.get("tags") or ()))


def load_matrix(provider: str, path: Path = MATRIX_FILE) -> list[Platform]:
    data = yaml.safe_load(path.read_text()) or {}
    rows = data.get(provider)
    if not isinstance(rows, list) or not rows:
        raise MatrixError(f"No '{provider}' platforms in {path}.")
    platforms = [_platform(r, provider) for r in rows]
    ids = [p.id for p in platforms]
    if len(ids) != len(set(ids)):
        raise MatrixError(f"Duplicate platform ids in {path}: {ids}")
    return platforms


def select(platforms: list[Platform], wanted: str | None) -> list[Platform]:
    if not wanted:
        return platforms
    names = [w.strip() for w in wanted.split(",") if w.strip()]
    unknown = [n for n in names if n not in {p.id for p in platforms}]
    if unknown:
        raise MatrixError(f"Unknown platform(s): {', '.join(unknown)}. Known: {', '.join(p.id for p in platforms)}")
    return [p for p in platforms if p.id in names]


@dataclass(frozen=True)
class BrowserStackCredentials:
    username: str
    access_key: str

    @classmethod
    def from_env(cls) -> "BrowserStackCredentials":
        user, key = os.getenv("BROWSERSTACK_USERNAME", ""), os.getenv("BROWSERSTACK_ACCESS_KEY", "")
        if not (user and key):
            raise MatrixError("Set BROWSERSTACK_USERNAME and BROWSERSTACK_ACCESS_KEY (shell env or e2e/.env.browserstack).")
        return cls(user, key)


def browserstack_caps(platform: Platform, creds: BrowserStackCredentials, *, build: str, session_name: str,
                      local_identifier: str, playwright_version: str) -> dict:
    caps = {
        "browser": platform.browser,
        "os": platform.os,
        "os_version": platform.os_version,
        "project": "RELAY console",
        "build": build,
        "name": session_name,
        "browserstack.username": creds.username,
        "browserstack.accessKey": creds.access_key,
        "browserstack.local": "true",
        "browserstack.localIdentifier": local_identifier,
        "browserstack.console": "errors",
        "browserstack.networkLogs": "false",   # logs would capture every API body; not needed
        "client.playwrightVersion": playwright_version,
    }
    if platform.browser_version:
        caps["browser_version"] = platform.browser_version
    return caps


def browserstack_endpoint(caps: dict) -> str:
    return f"{BROWSERSTACK_WS}?caps={urllib.parse.quote(json.dumps(caps, separators=(',', ':')))}"


def redact(text: str, creds: BrowserStackCredentials | None) -> str:
    """Strip the access key from anything we log or write to a report."""
    if creds and creds.access_key:
        text = text.replace(creds.access_key, "***").replace(urllib.parse.quote(creds.access_key), "***")
    return text


def context_options(platform: Platform) -> dict:
    opts = {"viewport": {"width": platform.viewport[0], "height": platform.viewport[1]},
            "locale": "en-IN", "timezone_id": "Asia/Kolkata"}
    if platform.mobile:
        opts.update(has_touch=True, device_scale_factor=3)
        if platform.engine != "firefox":  # Firefox has no mobile emulation in Playwright
            opts["is_mobile"] = True
    return opts


def set_browserstack_status(page, passed: bool, reason: str) -> None:
    payload = {"action": "setSessionStatus", "arguments": {"status": "passed" if passed else "failed", "reason": reason[:250]}}
    try:
        page.evaluate("_ => {}", "browserstack_executor: " + json.dumps(payload))
    except Exception:
        pass  # status is cosmetic on the dashboard; never fail a run over it
