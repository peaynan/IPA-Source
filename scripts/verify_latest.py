"""Verify GitHub's /releases/latest/download/<asset> alias behaviour.

This script intentionally makes no GitHub API calls.  It records the redirect
chain, HTTP status, content type, cache headers, and a ranged read so the
behaviour can be documented with evidence.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

import requests

USER_AGENT = "KSign-IPA-Source/1.0"


def _first_hop(session: requests.Session, url: str, timeout: int = 60) -> dict[str, Any]:
    response = session.head(url, allow_redirects=False, timeout=timeout)
    return {
        "status": response.status_code,
        "location": response.headers.get("Location", ""),
        "cacheControl": response.headers.get("Cache-Control", ""),
        "age": response.headers.get("Age", ""),
        "etag": response.headers.get("ETag", ""),
        "requestId": response.headers.get("X-GitHub-Request-Id", ""),
    }


def _ranged_read(session: requests.Session, url: str, timeout: int = 120) -> dict[str, Any]:
    started = time.monotonic()
    response = session.get(
        url,
        headers={"Range": "bytes=0-0", "User-Agent": USER_AGENT},
        allow_redirects=True,
        timeout=timeout,
    )
    elapsed_ms = round((time.monotonic() - started) * 1000)
    body = response.content
    return {
        "status": response.status_code,
        "finalHost": response.url.split("/")[2] if "://" in response.url else "",
        "contentType": response.headers.get("Content-Type", ""),
        "contentRange": response.headers.get("Content-Range", ""),
        "contentLength": response.headers.get("Content-Length", ""),
        "cacheControl": response.headers.get("Cache-Control", ""),
        "age": response.headers.get("Age", ""),
        "etag": response.headers.get("ETag", ""),
        "bytes": len(body),
        "firstBytesHex": body[:8].hex(),
        "elapsedMs": elapsed_ms,
    }


def verify(repo: str, asset: str, *, label: str | None = None) -> dict[str, Any]:
    url = f"https://github.com/{repo}/releases/latest/download/{asset}"
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    first = _first_hop(session, url)
    final = _ranged_read(session, url) if first["status"] in {301, 302, 303, 307, 308} else {}
    works = final.get("status") in {200, 206}
    return {
        "label": label or asset,
        "repo": repo,
        "asset": asset,
        "url": url,
        "firstHop": first,
        "rangedRead": final,
        "works": works,
        "verdict": " resolves to a downloadable IPA"
        if works
        else " does not resolve to a downloadable asset",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--case",
        action="append",
        default=[],
        metavar="LABEL=OWNER/REPO:ASSET.ipa",
        help="Add a verification case; repeatable.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text")
    args = parser.parse_args(argv)

    cases: list[tuple[str, str, str]] = []
    for raw in args.case:
        label, rest = raw.split("=", 1)
        repo, asset = rest.split(":", 1)
        cases.append((label, repo, asset))
    if not cases:
        parser.error("provide at least one --case LABEL=OWNER/REPO:ASSET.ipa")

    results = [verify(repo, asset, label=label) for label, repo, asset in cases]
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for result in results:
            first = result["firstHop"]
            final = result["rangedRead"]
            print(f"[{result['label']}] {result['url']}")
            print(
                "  first hop: "
                f"HTTP {first['status']} -> {first['location'][:140] or '(none)'}"
            )
            print(
                "  cache: "
                f"Cache-Control={first['cacheControl']!r} Age={first['age']!r} ETag={first['etag']!r}"
            )
            if final:
                print(
                    "  read: "
                    f"HTTP {final['status']} host={final['finalHost']} "
                    f"type={final['contentType']!r} range={final['contentRange']!r} "
                    f"bytes={final['bytes']} first8={final['firstBytesHex']}"
                )
            print("  verdict: " + ("WORKS" if result["works"] else "FAILED") + result["verdict"])
            print()
    return 0 if all(result["works"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
