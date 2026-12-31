"""Shared Dual-Mode GitHub Actions YAML & DAG Validation Utilities (ADR-012).

Supports both PyYAML (when installed) and a Python 3 stdlib line-based fallback
with verified structural parity for `needs`, `permissions`, `steps`, `step_names`,
`step_runs`, and `needs_refs`.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover - stdlib fallback
    yaml = None


NEEDS_EXPR_RE = re.compile(r"needs\.([A-Za-z0-9_-]+)\.")


def _normalize_needs(raw_needs: object) -> List[str]:
    if raw_needs is None:
        return []
    if isinstance(raw_needs, str):
        return [raw_needs]
    if isinstance(raw_needs, list):
        return [str(x) for x in raw_needs]
    return []


def _collect_strings(obj: Any) -> List[str]:
    """Recursively collects all string values from a parsed YAML structure."""
    out: List[str] = []
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            out.extend(_collect_strings(v))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_collect_strings(item))
    return out


def _extract_needs_refs_from_strings(strings: List[str]) -> List[str]:
    refs: Set[str] = set()
    for s in strings:
        for match in NEEDS_EXPR_RE.findall(s):
            refs.add(match)
    return sorted(refs)


def _parse_workflow_jobs_pyyaml(text: str) -> Dict[str, Dict[str, Any]]:
    data = yaml.safe_load(text) or {}
    jobs_raw = data.get("jobs", {}) if isinstance(data, dict) else {}
    jobs: Dict[str, Dict[str, Any]] = {}
    for job_id, job_body in jobs_raw.items():
        if not isinstance(job_body, dict):
            continue

        raw_perms = job_body.get("permissions")
        permissions: Dict[str, str] = {}
        if isinstance(raw_perms, dict):
            permissions = {str(k): str(v) for k, v in raw_perms.items()}
        elif isinstance(raw_perms, str):
            permissions = {"_shorthand": raw_perms}

        steps: List[Dict[str, str]] = []
        step_names: List[str] = []
        step_runs: List[str] = []
        for step in job_body.get("steps", []) or []:
            if isinstance(step, dict):
                entry: Dict[str, str] = {}
                if "name" in step:
                    name_val = str(step["name"])
                    entry["name"] = name_val
                    step_names.append(name_val)
                if "run" in step:
                    run_val = str(step["run"])
                    entry["run"] = run_val
                    step_runs.append(run_val)
                if "uses" in step:
                    entry["uses"] = str(step["uses"])
                steps.append(entry)

        all_strings = _collect_strings(job_body)
        jobs[str(job_id)] = {
            "needs": _normalize_needs(job_body.get("needs")),
            "permissions": permissions,
            "steps": steps,
            "step_names": step_names,
            "step_runs": step_runs,
            "needs_refs": _extract_needs_refs_from_strings(all_strings),
            "raw_block": "\n".join(all_strings),
        }
    return jobs


def _parse_workflow_jobs_stdlib(text: str) -> Dict[str, Dict[str, Any]]:
    jobs: Dict[str, Dict[str, Any]] = {}
    lines = text.splitlines()
    in_jobs = False
    current_job: Optional[str] = None
    in_needs_list = False
    in_permissions = False
    perm_indent: Optional[int] = None
    job_indent: Optional[int] = None
    current_step: Optional[Dict[str, str]] = None
    in_multiline_run = False
    multiline_run_indent: Optional[int] = None

    for line in lines:
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))

        if in_multiline_run and current_job is not None and current_step is not None:
            if stripped and multiline_run_indent is not None and indent <= multiline_run_indent:
                in_multiline_run = False
                multiline_run_indent = None
            else:
                if stripped:
                    prev = current_step.get("run", "")
                    current_step["run"] = f"{prev}\n{stripped}" if prev else stripped
                    jobs[current_job]["step_runs"][-1] = current_step["run"]
                    jobs[current_job]["raw_block"] = f"{jobs[current_job]['raw_block']}\n{line}"
                continue

        if not stripped or stripped.startswith("#"):
            continue

        if indent == 0 and stripped.startswith("jobs:"):
            in_jobs = True
            current_job = None
            in_needs_list = False
            in_permissions = False
            current_step = None
            continue
        if in_jobs and indent == 0 and not stripped.startswith("jobs:"):
            in_jobs = False
            current_job = None
            in_needs_list = False
            in_permissions = False
            current_step = None
            continue
        if not in_jobs:
            continue

        if job_indent is None and re.match(r"^[A-Za-z0-9_-]+:\s*$", stripped):
            job_indent = indent

        if job_indent is not None and indent == job_indent and re.match(r"^[A-Za-z0-9_-]+:\s*$", stripped):
            current_job = stripped[:-1].strip()
            in_needs_list = False
            in_permissions = False
            perm_indent = None
            current_step = None
            jobs[current_job] = {
                "needs": [],
                "permissions": {},
                "steps": [],
                "step_names": [],
                "step_runs": [],
                "needs_refs": [],
                "raw_block": "",
            }
            continue

        if current_job is None:
            continue

        jobs[current_job]["raw_block"] = f"{jobs[current_job]['raw_block']}\n{line}"

        if in_permissions:
            if perm_indent is not None and indent > perm_indent and ":" in stripped:
                k, v = stripped.split(":", 1)
                jobs[current_job]["permissions"][k.strip()] = v.strip().strip("'\"")
                continue
            in_permissions = False
            perm_indent = None

        if in_needs_list:
            if stripped.startswith("- "):
                jobs[current_job]["needs"].append(stripped[2:].strip().strip("'\""))
                continue
            in_needs_list = False

        if job_indent is not None and indent == job_indent + 2:
            if stripped.startswith("needs:"):
                val = stripped[len("needs:") :].strip()
                if val.startswith("[") and val.endswith("]"):
                    items = [x.strip().strip("'\"") for x in val[1:-1].split(",") if x.strip()]
                    jobs[current_job]["needs"].extend(items)
                elif val:
                    jobs[current_job]["needs"].append(val.strip("'\""))
                else:
                    in_needs_list = True
                continue
            if stripped.startswith("permissions:"):
                val = stripped[len("permissions:") :].strip()
                if val:
                    jobs[current_job]["permissions"]["_shorthand"] = val.strip("'\"")
                else:
                    in_permissions = True
                    perm_indent = indent
                continue

        if stripped.startswith("- name:"):
            name_val = stripped[len("- name:") :].strip().strip("'\"")
            current_step = {"name": name_val}
            jobs[current_job]["steps"].append(current_step)
            jobs[current_job]["step_names"].append(name_val)
        elif stripped.startswith("uses:") and current_step is not None:
            current_step["uses"] = stripped[len("uses:") :].strip().strip("'\"")
        elif stripped.startswith("run:") and current_step is not None:
            run_val = stripped[len("run:") :].strip()
            if run_val in ("|", ">", "|-", ">-"):
                current_step["run"] = ""
                jobs[current_job]["step_runs"].append("")
                in_multiline_run = True
                multiline_run_indent = indent
            else:
                clean_run = run_val.strip("'\"")
                current_step["run"] = clean_run
                jobs[current_job]["step_runs"].append(clean_run)

    for meta in jobs.values():
        meta["needs_refs"] = _extract_needs_refs_from_strings([str(meta["raw_block"])])

    return jobs


def parse_workflow_jobs(text: str, *, force_stdlib: bool = False) -> Dict[str, Dict[str, Any]]:
    """Dual-mode GitHub Actions parser (PyYAML + Python 3 stdlib fallback)."""
    if yaml is not None and not force_stdlib:
        return _parse_workflow_jobs_pyyaml(text)
    return _parse_workflow_jobs_stdlib(text)


def validate_needs_dag(jobs: Dict[str, Dict[str, Any]]) -> List[str]:
    """Validates `needs` graph: anti-dangling, anti-self-loop, anti-cycle, and `needs.<job>.*` refs."""
    errors: List[str] = []
    job_ids = set(jobs.keys())

    # 1. Dangling & self-loop checks
    for job_id, meta in jobs.items():
        deps = list(meta.get("needs", []))
        for dep in deps:
            if dep == job_id:
                errors.append(f"Self-loop detected in job '{job_id}'")
            elif dep not in job_ids:
                errors.append(f"Dangling needs dependency '{dep}' in job '{job_id}'")

        # Check needs.<job>.* expression references
        if "needs_refs" in meta:
            refs = list(meta["needs_refs"])
        else:
            raw_block = str(meta.get("raw_block", ""))
            refs = sorted(set(NEEDS_EXPR_RE.findall(raw_block)))

        for ref in refs:
            if ref not in job_ids:
                errors.append(f"Dangling expression reference 'needs.{ref}.*' in job '{job_id}'")
            elif ref not in deps:
                errors.append(
                    f"Expression 'needs.{ref}.*' used in job '{job_id}' without declaring needs: {ref}"
                )

    # 2. Cycle detection via DFS 3-color marking
    state: Dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited

    def dfs(node: str, trail: List[str]) -> None:
        state[node] = 1
        for dep in jobs.get(node, {}).get("needs", []):
            if dep not in job_ids:
                continue
            if state.get(dep, 0) == 1:
                errors.append(f"Cycle detected: {' -> '.join(trail + [dep])}")
            elif state.get(dep, 0) == 0:
                dfs(dep, trail + [dep])
        state[node] = 2

    for jid in sorted(job_ids):
        if state.get(jid, 0) == 0:
            dfs(jid, [jid])

    return errors
