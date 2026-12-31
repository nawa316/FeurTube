#!/usr/bin/env python3
"""Deterministic Markdown release-notes generator for FeurTube GitHub Releases.

Uses Python 3 standard library only (zero external dependencies).
Places the Merged PR highlight at line 1 so it fits within UpdateChecker.kt's
400-character preview window (`release.notes.trim().take(400)`).

Implements docs/ARCHITECTURE.md ADR-006 (AC-04, EC-05).
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import subprocess
import sys
from typing import Dict, Iterable, List, Optional


CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
WHITESPACE_RE = re.compile(r"\s+")
CONVENTIONAL_PREFIX_RE = re.compile(r"^(?P<type>[a-zA-Z]+)(?:\([^)]*\))?!?:\s*(?P<rest>.+)$")


def sanitize_inline(text: str) -> str:
    """Sanitize untrusted PR/commit strings for safe single-line Markdown."""
    if not text:
        return ""
    cleaned = CONTROL_CHARS_RE.sub("", text)
    cleaned = WHITESPACE_RE.sub(" ", cleaned).strip()
    cleaned = cleaned.replace("`", "'")
    cleaned = cleaned.replace("<", "&lt;").replace(">", "&gt;")
    return cleaned


def categorize_commits(commits: Iterable[str]) -> Dict[str, List[str]]:
    """Group sanitized, deduplicated commit subjects into structured categories."""
    categories: Dict[str, List[str]] = {
        "Features": [],
        "Fixes": [],
        "CI & Maintenance": [],
        "Other": [],
    }
    seen = set()

    for raw in commits:
        cleaned = sanitize_inline(raw)
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)

        match = CONVENTIONAL_PREFIX_RE.match(cleaned)
        if match:
            ctype = match.group("type").lower()
            if ctype == "feat":
                categories["Features"].append(cleaned)
            elif ctype == "fix":
                categories["Fixes"].append(cleaned)
            elif ctype in {"ci", "build", "chore", "refactor", "docs", "test", "perf", "style"}:
                categories["CI & Maintenance"].append(cleaned)
            else:
                categories["Other"].append(cleaned)
        else:
            categories["Other"].append(cleaned)

    return categories


def build_changelog(
    *,
    tag: str,
    pr_number: str = "",
    pr_title: str = "",
    pr_author: str = "",
    commits: Iterable[str] = (),
    apk_filename: str = "",
    sha256: str = "",
    is_prerelease: bool = False,
) -> str:
    """Build structured Markdown release notes with top-of-file PR highlight."""
    lines: List[str] = []

    clean_tag = sanitize_inline(tag)
    clean_num = sanitize_inline(pr_number).lstrip("#")
    clean_title = sanitize_inline(pr_title)
    clean_author = sanitize_inline(pr_author).lstrip("@")

    if clean_num or clean_title:
        prefix = f"**Merged PR #{clean_num}:** " if clean_num else "**Merged PR:** "
        author_suffix = f" (@{clean_author})" if clean_author else ""
        max_title_len = max(40, 380 - len(prefix) - len(author_suffix))
        if len(clean_title) > max_title_len:
            clean_title = clean_title[: max_title_len - 3].rstrip() + "..."
        highlight = f"{prefix}{clean_title or clean_tag}{author_suffix}"
        lines.append(highlight)
        lines.append("")

    if is_prerelease:
        lines.append(f"_Pre-release build `{clean_tag}`._")
        lines.append("")

    lines.append(f"## FeurTube {clean_tag}")
    lines.append("")

    categorized = categorize_commits(commits)
    has_commits = any(categorized.values())
    if has_commits:
        for heading in ("Features", "Fixes", "CI & Maintenance", "Other"):
            entries = categorized[heading]
            if not entries:
                continue
            lines.append(f"### {heading}")
            for entry in entries:
                lines.append(f"- {entry}")
            lines.append("")
    else:
        lines.append("### Changes")
        lines.append("- Maintenance release")
        lines.append("")

    clean_apk = sanitize_inline(apk_filename)
    clean_sha = sanitize_inline(sha256)
    if clean_sha:
        lines.append("### Checksum (SHA-256)")
        lines.append("```text")
        if clean_apk:
            lines.append(f"{clean_sha}  {clean_apk}")
        else:
            lines.append(clean_sha)
        lines.append("```")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _collect_git_commits(limit: int = 25) -> List[str]:
    prev_tag_proc = subprocess.run(
        ["git", "describe", "--tags", "--abbrev=0", "HEAD~1"],
        check=False,
        capture_output=True,
        text=True,
    )
    rev_range = f"{prev_tag_proc.stdout.strip()}..HEAD" if prev_tag_proc.returncode == 0 and prev_tag_proc.stdout.strip() else f"-n {limit}"
    cmd = ["git", "log", "--pretty=format:%s"]
    if rev_range.startswith("-n "):
        cmd.extend(["-n", str(limit)])
    else:
        cmd.append(rev_range)
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0:
        return []
    return [line.strip() for line in res.stdout.splitlines() if line.strip()]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate FeurTube GitHub Release notes.")
    parser.add_argument("--tag", default=os.environ.get("RELEASE_TAG", ""))
    parser.add_argument("--pr-number", default=os.environ.get("PR_NUMBER", ""))
    parser.add_argument("--pr-title", default=os.environ.get("PR_TITLE", ""))
    parser.add_argument("--pr-author", default=os.environ.get("PR_AUTHOR", ""))
    parser.add_argument("--apk-filename", default=os.environ.get("APK_FILENAME", ""))
    parser.add_argument("--sha256", default=os.environ.get("APK_SHA256", ""))
    parser.add_argument("--is-prerelease", default=os.environ.get("IS_PRERELEASE", "false"))
    parser.add_argument("--output", default="release-notes.md")
    args = parser.parse_args(argv)

    commits = _collect_git_commits()
    notes = build_changelog(
        tag=args.tag,
        pr_number=args.pr_number,
        pr_title=args.pr_title,
        pr_author=args.pr_author,
        commits=commits,
        apk_filename=args.apk_filename,
        sha256=args.sha256,
        is_prerelease=args.is_prerelease.strip().lower() in {"1", "true", "yes"},
    )
    pathlib.Path(args.output).write_text(notes, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
