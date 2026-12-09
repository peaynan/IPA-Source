"""CLI entry point for the KSign GitHub IPA source generator."""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:  # support `python scripts/main.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.github_api import (
    GitHubClient,
    GitHubError,
    NoIPAAsset,
    select_first_ipa,
)
from scripts.icon_extractor import (
    default_app_icon_png,
    fetch_repository_icon,
    normalize_icon,
)
from scripts.ipa_parser import IPAParseError, parse_ipa
from scripts.source_generator import (
    AppBuild,
    AppConfig,
    build_app_entry,
    build_full_source,
    build_source_metadata,
    build_state_entry,
    choose_fallback_icon,
    empty_state,
    icon_filename,
    icon_url_for,
    index_existing_apps,
    load_apps_config,
    load_existing_source,
    load_existing_state,
    publish,
    resolve_base_url,
    resolve_repo_url,
)
from scripts.source_validator import SourceValidationError, assert_valid_source

LOG = logging.getLogger("ksign-source")


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    root = _project_root()
    parser = argparse.ArgumentParser(
        description="Generate a KSign/AltStore source from the latest GitHub releases."
    )
    parser.add_argument("--config", default=str(root / "config" / "apps.json"))
    parser.add_argument("--output", default=str(root / "repo.json"))
    parser.add_argument("--public-output", default=str(root / "public" / "repo.json"))
    parser.add_argument("--icons-dir", default=str(root / "public" / "icons"))
    parser.add_argument("--state", default=str(root / "public" / "state.json"))
    parser.add_argument(
        "--work-dir",
        default=str(root / ".cache" / "tmp"),
        help="Directory for temporary IPA downloads (kept inside the project by default).",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Public raw URL prefix, e.g. https://raw.githubusercontent.com/owner/repo/main",
    )
    parser.add_argument("--token", default=None, help="GitHub token (defaults to GITHUB_TOKEN)")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return exit code 1 if any individual app failed (the source is still published).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build and validate but do not write repo.json or icons.",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Enable debug logging and tracebacks."
    )
    return parser.parse_args(argv)


def _existing_icon(
    bundle_identifier: str, icons_dir: Path
) -> tuple[bytes, str]:
    path = icons_dir / icon_filename(bundle_identifier)
    if path.is_file():
        try:
            content = path.read_bytes()
            if normalize_icon(content):
                return content, "preserved"
        except OSError:
            pass
    return default_app_icon_png(), "default"


def _preserve_existing(
    *,
    config: AppConfig,
    existing: dict[str, Any],
    icons_dir: Path,
) -> dict[str, Any]:
    app = dict(existing)
    app["repository"] = config.repository
    bundle = app.get("bundleIdentifier")
    if not isinstance(bundle, str) or not bundle:
        raise ValueError("existing entry has no bundleIdentifier")
    return app


def run(args: argparse.Namespace) -> int:
    root = _project_root()
    config_path = Path(args.config).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()
    public_output = Path(args.public_output).expanduser().resolve()
    icons_dir = Path(args.icons_dir).expanduser().resolve()
    state_path = Path(args.state).expanduser().resolve()
    work_dir = Path(args.work_dir).expanduser().resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    base_url = resolve_base_url(args.base_url)
    repo_url = resolve_repo_url(base_url)
    metadata = build_source_metadata(base_url, repo_url)

    configs = load_apps_config(config_path)
    enabled = [item for item in configs if item.enabled]
    LOG.info("Loaded %d app(s), %d enabled", len(configs), len(enabled))

    existing_source = load_existing_source(output_path)
    if existing_source is None and public_output != output_path:
        existing_source = load_existing_source(public_output)
    state = load_existing_state(state_path)
    old_state_apps = state.get("apps") if isinstance(state.get("apps"), dict) else {}
    existing_by_repo = index_existing_apps(existing_source, state)

    client = GitHubClient(token=args.token)
    if not client.token:
        LOG.warning(
            "GITHUB_TOKEN is not set; unauthenticated GitHub API is limited to 60 requests/hour"
        )

    apps_by_config: list[dict[str, Any]] = []
    state_out: dict[str, dict[str, Any]] = {}
    icons_out: dict[str, bytes] = {}
    failures: list[dict[str, str]] = []
    succeeded = 0
    preserved = 0

    # Create the directory with normal inherited permissions.  On Windows,
    # ``tempfile.mkdtemp`` applies a restricted DACL that can be unreadable to
    # the sandbox token, even though it is inside the workspace.
    temp_dir = work_dir / f"ksign-ipa-{uuid.uuid4().hex}"
    temp_dir.mkdir()
    try:
        for config in configs:
            if not config.enabled:
                LOG.info("%s: disabled, excluded from source", config.repository)
                continue

            LOG.info("%s: checking latest stable release", config.repository)
            destination = temp_dir / (config.repository.replace("/", "__") + ".ipa")
            try:
                release = client.get_latest_release(config.ref)
                asset = select_first_ipa(release.assets)
                LOG.info(
                    "%s: release %s, first IPA %s (%d bytes)",
                    config.repository,
                    release.tag_name,
                    asset.name,
                    asset.size,
                )
                download = client.download_asset(
                    asset,
                    destination,
                    expected_size=asset.size or None,
                )
                parsed = parse_ipa(download.path)
                LOG.info(
                    "%s: IPA says %s (%s) minOS %s, sha256 %s",
                    config.repository,
                    parsed.display_name,
                    parsed.short_version,
                    parsed.minimum_os_version,
                    download.sha256,
                )

                icon_png: bytes
                icon_source: str
                if parsed.icon and parsed.icon.png:
                    normalized = normalize_icon(parsed.icon.png)
                    if normalized:
                        icon_png, icon_source = normalized, "ipa"
                    else:  # pragma: no cover - extractor already normalizes
                        icon_png, icon_source = default_app_icon_png(), "default"
                else:
                    repo_icon = fetch_repository_icon(
                        config.ref.owner, session=client.session
                    )
                    icon_png, icon_source = choose_fallback_icon(
                        repo_icon, bundle_identifier=parsed.bundle_identifier
                    )
                filename = icon_filename(parsed.bundle_identifier)
                icons_out[filename] = icon_png
                app = build_app_entry(
                    config=config,
                    parsed=parsed,
                    release=release,
                    asset=asset,
                    icon_url=icon_url_for(base_url, parsed.bundle_identifier),
                    sha256_hex=download.sha256,
                    size=download.size,
                )
                state_entry = build_state_entry(
                    parsed=parsed,
                    release=release,
                    asset=asset,
                    sha256_hex=download.sha256,
                    size=download.size,
                    icon_source=icon_source,
                )
                apps_by_config.append(app)
                state_out[config.repository] = state_entry
                succeeded += 1
                LOG.info(
                    "%s: OK v%s (icon: %s)", config.repository, parsed.short_version, icon_source
                )
            except Exception as exc:  # noqa: BLE001 - one app must not stop the rest
                LOG.error("%s: FAILED: %s", config.repository, exc)
                if args.verbose:
                    LOG.debug("traceback", exc_info=True)
                failures.append(
                    {"repository": config.repository, "error": str(exc)}
                )
                existing = existing_by_repo.get(config.repository)
                if existing is not None:
                    try:
                        app = _preserve_existing(
                            config=config,
                            existing=existing,
                            icons_dir=icons_dir,
                        )
                        bundle = app["bundleIdentifier"]
                        icon_png, icon_source = _existing_icon(bundle, icons_dir)
                        icons_out[icon_filename(bundle)] = icon_png
                        apps_by_config.append(app)
                        if config.repository in old_state_apps:
                            state_out[config.repository] = old_state_apps[config.repository]
                        preserved += 1
                        LOG.info(
                            "%s: kept previously published v%s (icon: %s)",
                            config.repository,
                            app.get("version", "?"),
                            icon_source,
                        )
                    except Exception as preserve_exc:  # noqa: BLE001
                        LOG.error(
                            "%s: could not preserve old entry: %s",
                            config.repository,
                            preserve_exc,
                        )
                else:
                    LOG.warning(
                        "%s: no previous entry to preserve; app skipped",
                        config.repository,
                    )
            finally:
                try:
                    destination.unlink(missing_ok=True)
                except OSError:
                    pass
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # Duplicate Bundle IDs are an error, never a silent overwrite. Keep the
    # first app in config order and drop later collisions.
    unique_apps: list[dict[str, Any]] = []
    seen_bundles: dict[str, str] = {}
    dropped_repos: set[str] = set()
    for app in apps_by_config:
        bundle = app.get("bundleIdentifier")
        repo = app.get("repository", "")
        if not isinstance(bundle, str) or not bundle:
            LOG.error("%s: app has no bundleIdentifier; skipped", repo)
            failures.append({"repository": str(repo), "error": "missing bundleIdentifier"})
            continue
        if bundle in seen_bundles:
            LOG.error(
                "Duplicate bundleIdentifier %s: keeping %s, dropping %s",
                bundle,
                seen_bundles[bundle],
                repo,
            )
            failures.append(
                {
                    "repository": str(repo),
                    "error": f"duplicate bundleIdentifier {bundle} "
                    f"(already provided by {seen_bundles[bundle]})",
                }
            )
            dropped_repos.add(str(repo))
            continue
        seen_bundles[bundle] = str(repo)
        unique_apps.append(app)

    for repo in dropped_repos:
        state_out.pop(repo, None)

    if not unique_apps:
        LOG.error(
            "No valid apps would remain in the source. Existing repo.json was not modified."
        )
        print(
            json.dumps(
                {
                    "total": len(enabled),
                    "succeeded": succeeded,
                    "preserved": preserved,
                    "failed": len(failures),
                    "failures": failures,
                    "changed": False,
                },
                ensure_ascii=False,
            )
        )
        return 2

    try:
        source = build_full_source(metadata, unique_apps)
    except (SourceValidationError, ValueError) as exc:
        LOG.error("Generated source is invalid, nothing written: %s", exc)
        return 2

    state_final = empty_state()
    state_final["apps"] = {
        app["repository"]: state_out[app["repository"]]
        for app in unique_apps
        if app.get("repository") in state_out
    }

    changed: list[str] = []
    if args.dry_run:
        LOG.info("Dry run: source has %d app(s); nothing written", len(unique_apps))
    else:
        try:
            changed = publish(
                source,
                state_final,
                icons=icons_out,
                root_output=output_path,
                public_output=public_output,
                icons_dir=icons_dir,
                state_path=state_path,
            )
        except Exception as exc:  # noqa: BLE001
            LOG.error("Failed to publish source, nothing else modified: %s", exc)
            if args.verbose:
                LOG.debug("traceback", exc_info=True)
            return 2

    summary = {
        "total": len(enabled),
        "succeeded": succeeded,
        "preserved": preserved,
        "failed": len(failures),
        "failures": failures,
        "apps": len(unique_apps),
        "changed": bool(changed),
        "changedFiles": changed,
        "sourceURL": f"{base_url}/repo.json",
    }
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    if args.strict and failures:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%SZ",
    )
    logging.Formatter.converter = lambda *_: __import__("time").gmtime()  # type: ignore[method-assign]
    try:
        return run(args)
    except KeyboardInterrupt:
        LOG.error("Interrupted")
        return 130
    except Exception as exc:  # noqa: BLE001 - fatal errors are expected to be logged
        LOG.error("Fatal error: %s", exc)
        if args.verbose:
            LOG.debug("traceback", exc_info=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
