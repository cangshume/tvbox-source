#!/usr/bin/env python3
"""
Sync TVBox configuration and all referenced relative resources (./jar/*, ./FTY/*, etc.)
from upstream into this GitHub repository, and automatically inject `;md5;<hash>`
for synced .jar files so TVBox clients update immediately when upstream jars change.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UPSTREAM_URL = os.environ.get("UPSTREAM_URL", "https://tvbox-public.gaoops.top").rstrip("/")
USER_AGENT = "okhttp/3.15"
ROOT_DIR = Path(__file__).resolve().parent
CONFIG_FILE = ROOT_DIR / "config.json"


def fetch_bytes(url: str, max_retries: int = 5, timeout: int = 45) -> bytes:
    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "*/*",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status != 200:
                    raise RuntimeError(f"HTTP {status}")
                data = resp.read()
                if not data:
                    raise RuntimeError("Empty response body")
                return data
        except Exception as exc:
            last_err = exc
            print(f"[warn] attempt {attempt}/{max_retries} failed for {url}: {exc}", file=sys.stderr)
            if attempt < max_retries:
                time.sleep(2 * attempt)
    raise RuntimeError(f"Failed to download {url}: {last_err}")


def strip_md5(ref: str) -> str:
    return ref.split(";md5;", 1)[0].strip()


def normalize_relative_path(ref: str) -> str:
    """Return decoded POSIX relative path without leading './'."""
    clean = strip_md5(ref)
    if clean.startswith("./"):
        clean = clean[2:]
    return urllib.parse.unquote(clean).lstrip("/")


def local_storage_path(rel_posix: str) -> str:
    """Rename .jar -> .dat in repo so CDNs like jsDelivr don't block .jar with HTTP 403."""
    if rel_posix.lower().endswith(".jar"):
        return rel_posix[:-4] + ".dat"
    return rel_posix


def build_upstream_asset_url(rel_posix_path: str) -> str:
    encoded = urllib.parse.quote(rel_posix_path, safe="/-_.~")
    return f"{UPSTREAM_URL}/{encoded}"


def looks_like_html_error(data: bytes) -> bool:
    head = data[:256].lstrip().lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html")


def md5_hex(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def collect_relative_refs(raw_text: str) -> list[str]:
    # Capture all JSON string values starting with "./"
    matches = re.findall(r'"(\./[^"]+)"', raw_text)
    seen: set[str] = set()
    refs: list[str] = []
    for m in matches:
        base = strip_md5(m)
        if base not in seen:
            seen.add(base)
            refs.append(base)
    return sorted(refs)


def inject_jar_md5(config: dict, jar_meta_map: dict[str, tuple[str, str]]) -> None:
    def rewrite(val: object) -> object:
        if not isinstance(val, str):
            return val
        clean = strip_md5(val)
        if clean.startswith("./"):
            rel = normalize_relative_path(clean)
            if rel in jar_meta_map:
                stored_rel, digest = jar_meta_map[rel]
                return f"./{stored_rel};md5;{digest}"
        return val

    if "spider" in config:
        config["spider"] = rewrite(config["spider"])

    sites = config.get("sites")
    if isinstance(sites, list):
        for site in sites:
            if isinstance(site, dict) and "jar" in site:
                site["jar"] = rewrite(site["jar"])


def main() -> int:
    print(f"[info] Fetching upstream config from {UPSTREAM_URL} ...")
    raw_bytes = fetch_bytes(UPSTREAM_URL)
    raw_text = raw_bytes.decode("utf-8-sig")

    try:
        config = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Upstream config is not valid JSON: {exc}") from exc

    if not isinstance(config, dict) or not isinstance(config.get("sites"), list) or not config["sites"]:
        raise RuntimeError("Upstream config is missing a non-empty 'sites' list; aborting sync.")

    refs = collect_relative_refs(raw_text)
    print(f"[info] Found {len(refs)} relative asset(s): {refs}")

    jar_meta_map: dict[str, tuple[str, str]] = {}
    downloaded_paths: list[str] = []

    for ref in refs:
        rel_posix = normalize_relative_path(ref)
        stored_rel = local_storage_path(rel_posix)
        # Prevent path traversal outside repo root
        target = (ROOT_DIR / stored_rel).resolve()
        if ROOT_DIR not in target.parents:
            print(f"[warn] Skipping unsafe path: {ref}", file=sys.stderr)
            continue

        asset_url = build_upstream_asset_url(rel_posix)
        print(f"[info] Downloading {asset_url} -> {stored_rel}")
        try:
            data = fetch_bytes(asset_url)
        except Exception as exc:
            # Main spider jar is mandatory; optional side scripts warn and keep old file if present
            main_spider = normalize_relative_path(str(config.get("spider", "")))
            if rel_posix == main_spider:
                raise RuntimeError(f"Mandatory main spider failed to download: {exc}") from exc
            print(f"[warn] Optional asset {rel_posix} failed ({exc}); keeping existing file if any.", file=sys.stderr)
            if target.exists() and rel_posix.lower().endswith(".jar"):
                jar_meta_map[rel_posix] = (stored_rel, md5_hex(target.read_bytes()))
            continue

        if rel_posix.lower().endswith(".jar"):
            if len(data) < 1024 or looks_like_html_error(data):
                raise RuntimeError(f"Downloaded jar {rel_posix} looks invalid (size={len(data)})")
            jar_meta_map[rel_posix] = (stored_rel, md5_hex(data))
        elif rel_posix.lower().endswith((".js", ".json")):
            if looks_like_html_error(data) or data == raw_bytes:
                print(f"[warn] {rel_posix} returned error/fallback config page; skipping.", file=sys.stderr)
                continue

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        downloaded_paths.append(stored_rel)
        extra = f" md5={jar_meta_map[rel_posix][1]}" if rel_posix in jar_meta_map else ""
        print(f"[ok] Saved {stored_rel} ({len(data)} bytes{extra})")

    inject_jar_md5(config, jar_meta_map)

    formatted = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
    CONFIG_FILE.write_text(formatted, encoding="utf-8")
    print(f"[ok] Wrote {CONFIG_FILE.name} ({len(formatted.encode('utf-8'))} bytes), synced {len(downloaded_paths)} assets.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
