"""Best-effort identification of the device app behind a request, from its User-Agent.

The User-Agent is set by the app and can be anything, so the result is a label for filtering,
not proof of origin. Unknown agents return (None, platform-or-None).
"""
from __future__ import annotations

import re
from urllib.parse import unquote

# iOS native apps using URLSession: "MyApp/5.1.2 CFNetwork/1494.0.7 Darwin/23.4.0"
_CFNETWORK = re.compile(r"^(?P<name>[^/\s]+)/\S+\s+CFNetwork/")
_PRODUCT = re.compile(r"^(?P<name>[A-Za-z][\w.\-%]*)/[\w.\-]+")


def _platform(agent: str) -> str | None:
    if "Android" in agent or "Dalvik" in agent or agent.startswith("okhttp"):
        return "android"
    if re.search(r"iPhone|iPad|iPod|iOS|CFNetwork|Darwin", agent):
        return "ios"
    return None


def classify(agent: str | None) -> tuple[str | None, str | None]:
    if not agent:
        return None, None
    platform = _platform(agent)
    match = _CFNETWORK.match(agent)
    if match:
        return f"{unquote(match.group('name'))} (iOS app)", "ios"
    if agent.startswith("Dalvik/"):
        return "Android app (Dalvik)", "android"
    if agent.startswith("okhttp/"):
        return "Android app (okhttp)", "android"
    if "CriOS/" in agent:
        return "Chrome (iOS)", "ios"
    if platform == "ios" and "Safari/" in agent:
        return "Safari (iOS)", "ios"
    if platform == "android" and "; wv)" in agent:
        return "Android WebView", "android"
    if platform == "android" and "Chrome/" in agent:
        return "Chrome (Android)", "android"
    match = _PRODUCT.match(agent)
    if match and match.group("name") != "Mozilla":
        suffix = {"ios": " (iOS)", "android": " (Android)"}.get(platform or "", "")
        return f"{unquote(match.group('name'))}{suffix}", platform
    return None, platform
