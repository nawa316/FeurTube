#!/usr/bin/env python3
"""Deterministic SemVer & release eligibility resolver for FeurTube CI/CD.

Uses Python 3 standard library only (zero external dependencies) so it can be
unit-tested deterministically in sandboxes and executed natively on GitHub Actions.

Implements docs/ARCHITECTURE.md ADR-005 (AC-01, AC-03, EC-01, EC-02, EC-04).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import pathlib
import re
import subprocess
import sys
from typing import Iterable, List, Optional, Tuple


SEMVER_RE = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>[0-9A-Za-z.-]+))?$"
)

VERSION_NAME_RE = re.compile(r'versionName\s*=\s*"([^"]+)"')


@dataclasses.dataclass(frozen=True)
class ReleaseDecision:
    should_release: bool
    version: str
    tag: str
    is_prerelease: bool
    target_ref: str
    skip_reason: str = ""


def parse_version_name(gradle_text: str) -> str:
    """Extract and validate `versionName = "X.Y.Z"` from app/build.gradle.kts."""
    match = VERSION_NAME_RE.search(gradle_text)
    if not match:
        raise ValueError("Could not find versionName in app/build.gradle.kts")
    raw = match.group(1)
    major, minor, patch, prerelease = parse_semver(raw)
    if prerelease:
        return f"{major}.{minor}.{patch}-{prerelease}"
    return f"{major}.{minor}.{patch}"


def parse_semver(raw: str) -> Tuple[int, int, int, str]:
    """Strictly parse a SemVer string (vX.Y.Z or X.Y.Z, optional -prerelease)."""
    if not isinstance(raw, str):
        raise ValueError(f"Invalid SemVer value: {raw!r}")
    match = SEMVER_RE.fullmatch(raw)
    if not match:
        raise ValueError(f"Invalid SemVer format: {raw!r}")
    major = int(match.group("major"))
    minor = int(match.group("minor"))
    patch = int(match.group("patch"))
    prerelease = match.group("prerelease") or ""
    return major, minor, patch, prerelease


def next_available_patch_tag(
    base_version: str,
    existing_tags: Iterable[str],
) -> Tuple[str, str]:
    """Return a collision-free (version, tag) tuple compatible with UpdateChecker.kt.

    If `v{base_version}` does not exist yet, uses it directly.
    Otherwise, increments patch strictly past the highest existing stable patch
    on the same (major, minor) track (EC-02).
    """
    base_major, base_minor, base_patch, _ = parse_semver(base_version)
    tag_set = {t.strip() for t in existing_tags if t and t.strip()}

    base_ver = f"{base_major}.{base_minor}.{base_patch}"
    base_tag = f"v{base_ver}"
    if base_tag not in tag_set:
        return base_ver, base_tag

    max_patch = base_patch
    for raw_tag in tag_set:
        try:
            t_major, t_minor, t_patch, t_pre = parse_semver(raw_tag)
        except ValueError:
            continue
        if t_major == base_major and t_minor == base_minor and not t_pre:
            if t_patch > max_patch:
                max_patch = t_patch

    next_patch = max_patch + 1
    while f"v{base_major}.{base_minor}.{next_patch}" in tag_set:
        next_patch += 1

    version = f"{base_major}.{base_minor}.{next_patch}"
    return version, f"v{version}"


def resolve_release(
    event_name: str,
    *,
    pr_merged: bool = False,
    ref_name: str = "",
    base_version: str = "",
    existing_tags: Iterable[str] = (),
    input_version: str = "",
    input_prerelease: bool = False,
    merge_commit_sha: str = "",
    base_ref: str = "",
    github_sha: str = "",
) -> ReleaseDecision:
    """Pure decision function for FeurTube release workflow."""
    tag_set = {t.strip() for t in existing_tags if t and t.strip()}

    if event_name == "pull_request":
        if not pr_merged:
            return ReleaseDecision(
                should_release=False,
                version="",
                tag="",
                is_prerelease=False,
                target_ref="",
                skip_reason="pull_request_not_merged",
            )
        version, tag = next_available_patch_tag(base_version, tag_set)
        target = merge_commit_sha.strip() or base_ref.strip() or github_sha.strip()
        return ReleaseDecision(
            should_release=True,
            version=version,
            tag=tag,
            is_prerelease=False,
            target_ref=target,
            skip_reason="",
        )

    if event_name == "push":
        major, minor, patch, prerelease = parse_semver(ref_name)
        version = f"{major}.{minor}.{patch}" + (f"-{prerelease}" if prerelease else "")
        tag = f"v{version}"
        return ReleaseDecision(
            should_release=True,
            version=version,
            tag=tag,
            is_prerelease=bool(prerelease),
            target_ref=github_sha.strip() or ref_name.strip(),
            skip_reason="",
        )

    if event_name == "workflow_dispatch":
        if input_version != "":
            major, minor, patch, prerelease = parse_semver(input_version)
            version = f"{major}.{minor}.{patch}" + (f"-{prerelease}" if prerelease else "")
            tag = f"v{version}"
            if tag in tag_set:
                raise ValueError(f"Release tag {tag!r} already exists in repository")
            return ReleaseDecision(
                should_release=True,
                version=version,
                tag=tag,
                is_prerelease=bool(input_prerelease or prerelease),
                target_ref=github_sha.strip() or base_ref.strip(),
                skip_reason="",
            )
        version, tag = next_available_patch_tag(base_version, tag_set)
        return ReleaseDecision(
            should_release=True,
            version=version,
            tag=tag,
            is_prerelease=bool(input_prerelease),
            target_ref=github_sha.strip() or base_ref.strip(),
            skip_reason="",
        )

    return ReleaseDecision(
        should_release=False,
        version="",
        tag="",
        is_prerelease=False,
        target_ref="",
        skip_reason=f"unsupported_event:{event_name}",
    )


def write_github_outputs(
    decision: ReleaseDecision,
    output_path: Optional[pathlib.Path],
) -> str:
    """Format and optionally append ReleaseDecision fields to $GITHUB_OUTPUT."""
    lines = [
        f"should_release={'true' if decision.should_release else 'false'}",
        f"version={decision.version}",
        f"tag={decision.tag}",
        f"is_prerelease={'true' if decision.is_prerelease else 'false'}",
        f"target_ref={decision.target_ref}",
        f"skip_reason={decision.skip_reason}",
    ]
    payload = "\n".join(lines) + "\n"
    if output_path is not None:
        with output_path.open("a", encoding="utf-8") as fh:
            fh.write(payload)
    return payload


def _list_git_tags() -> List[str]:
    result = subprocess.run(
        ["git", "tag", "--list"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve FeurTube release version and eligibility.")
    parser.add_argument("--event-name", default=os.environ.get("GITHUB_EVENT_NAME", ""))
    parser.add_argument("--pr-merged", default=os.environ.get("PR_MERGED", "false"))
    parser.add_argument("--ref-name", default=os.environ.get("GITHUB_REF_NAME", ""))
    parser.add_argument("--gradle-file", default="app/build.gradle.kts")
    parser.add_argument("--base-version", default="")
    parser.add_argument("--input-version", default=os.environ.get("INPUT_VERSION", ""))
    parser.add_argument("--input-prerelease", default=os.environ.get("INPUT_PRERELEASE", "false"))
    parser.add_argument("--merge-commit-sha", default=os.environ.get("PR_MERGE_COMMIT_SHA", ""))
    parser.add_argument("--base-ref", default=os.environ.get("PR_BASE_REF", ""))
    parser.add_argument("--github-sha", default=os.environ.get("GITHUB_SHA", ""))
    parser.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT", ""))
    args = parser.parse_args(argv)

    try:
        base_version = args.base_version
        if not base_version and args.event_name in {"pull_request", "workflow_dispatch"}:
            gradle_text = pathlib.Path(args.gradle_file).read_text(encoding="utf-8")
            base_version = parse_version_name(gradle_text)

        existing_tags = _list_git_tags()
        decision = resolve_release(
            args.event_name,
            pr_merged=_parse_bool(args.pr_merged),
            ref_name=args.ref_name,
            base_version=base_version,
            existing_tags=existing_tags,
            input_version=args.input_version,
            input_prerelease=_parse_bool(args.input_prerelease),
            merge_commit_sha=args.merge_commit_sha,
            base_ref=args.base_ref,
            github_sha=args.github_sha,
        )
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    output_path = pathlib.Path(args.github_output) if args.github_output else None
    write_github_outputs(decision, output_path)
    print(json.dumps(dataclasses.asdict(decision), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
