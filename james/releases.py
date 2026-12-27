"""Explicit anonymous check. No local metadata, credentials or automatic installation."""
import http.client
import json
import re


def select(rows, current):
    if not isinstance(rows, list):
        raise ValueError()
    matches = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("draft") is not False:
            continue
        tag = row.get("tag_name")
        if not isinstance(tag, str):
            continue
        m = re.fullmatch(r"v(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-beta([1-9]\d{0,5}))?", tag)
        if not m or ("-beta" not in current and (m[4] or row.get("prerelease"))):
            continue
        key = tuple(map(int, m.groups()[:3])) + (int(m[4] or 1000000),)
        matches[key] = tag
    return matches[max(matches)] if matches else None


def check(current):
    conn = http.client.HTTPSConnection("api.github.com", timeout=6)
    try:
        conn.request("GET", "/repos/DasBo1975/James-Cortex/releases?per_page=30",
                     headers={"User-Agent": "James-Cortex", "Accept": "application/vnd.github+json"})
        response = conn.getresponse()
        if response.status != 200:
            return {"problem": "releaseUnavailable"}
        data = response.read(1048577)
        if len(data) > 1048576:
            raise ValueError()
        tag = select(json.loads(data), current)
        return {"tag": tag} if tag else {"problem": "noRelease"}
    except (ValueError, RecursionError, OSError, http.client.HTTPException):
        return {"problem": "releaseUnavailable"}
    finally:
        conn.close()
