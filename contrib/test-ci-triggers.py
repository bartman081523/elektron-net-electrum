#!/usr/bin/env python3
"""Contract test: every workflow that is meant to run on a push must also run
on a push to the *default* branch.

Background
----------
This fork's default branch is ``main``, but three upstream workflows
(``tests.yml``, ``regtest.yml``, ``locale.yml``) were copied from a tree whose
default branch is ``master``. They carried a hard ``branches: [master]``
filter, so after every merge into ``main`` no CI ran at all. A merge that
silently triggers nothing looks green because nothing reports.

The default branch name is read from ``DEFAULT_BRANCH`` (set by CI from
``github.event.repository.default_branch``) and falls back to ``main``.
"""

import os
import sys
import pathlib

import yaml

WORKFLOW_DIR = pathlib.Path(__file__).resolve().parent.parent / ".github" / "workflows"

# Workflows that must react to a push on the default branch. These carry the
# test suites; if they do not fire, a broken merge is invisible.
MUST_RUN_ON_PUSH = ("tests.yml", "regtest.yml")

# Workflows that are release-only and legitimately push-triggered by tags.
TAG_ONLY_ALLOWED = ("builds.yml", "submodules.yml")

# Workflows that need a credential this fork does not have. A push trigger can
# only produce a red run, so they must stay manual.
MANUAL_ONLY = {
    "locale.yml": "pushes strings to the upstream Crowdin project, needs CROWDIN_API_KEY",
}

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))


def load(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def triggers(doc):
    # PyYAML reads the bare key `on` as the boolean True.
    raw = doc.get(True)
    if raw is None:
        raw = doc.get("on")
    if raw is None:
        return {}
    if isinstance(raw, str):
        return {raw: {}}
    if isinstance(raw, list):
        return {k: {} for k in raw}
    return raw or {}


def branch_filter(push_cfg):
    """Return the explicit branch list of a push trigger, or None if unfiltered."""
    if not isinstance(push_cfg, dict):
        return None
    branches = push_cfg.get("branches")
    if branches is None:
        return None
    if isinstance(branches, str):
        return [branches]
    return list(branches)


def tag_filter(push_cfg):
    if not isinstance(push_cfg, dict):
        return []
    tags = push_cfg.get("tags")
    if tags is None:
        return []
    if isinstance(tags, str):
        return [tags]
    return list(tags)


def runs_on_push_to(cfg, branch):
    """Would a push to `branch` start this workflow?"""
    branches = branch_filter(cfg)
    if branches is None:
        # No branch filter: runs on every branch, or only on tags. A tag-only
        # trigger does not fire for a plain branch push.
        return not tag_filter(cfg)
    return branch in branches


def main():
    default_branch = os.environ.get("DEFAULT_BRANCH") or "main"

    check(
        "workflow directory exists",
        WORKFLOW_DIR.is_dir(),
        str(WORKFLOW_DIR),
    )
    if not WORKFLOW_DIR.is_dir():
        return report()

    docs = {}
    parse_failures = []
    for path in sorted(WORKFLOW_DIR.glob("*.yml")):
        try:
            docs[path.name] = load(path)
        except Exception as exc:  # noqa: BLE001 - report, do not crash
            parse_failures.append(f"{path.name}: {exc}")
    check(
        "every workflow parses as YAML",
        not parse_failures,
        "; ".join(parse_failures),
    )

    push_workflows = {}
    for name, doc in docs.items():
        cfg = triggers(doc)
        if "push" not in cfg:
            continue
        push_workflows[name] = cfg["push"]

    check(
        "at least one workflow triggers on push",
        bool(push_workflows),
        ", ".join(sorted(push_workflows)),
    )

    for name in MUST_RUN_ON_PUSH:
        if name not in docs:
            check(f"{name} exists", False, "missing")
            continue
        cfg = triggers(docs[name])
        if "push" not in cfg:
            check(f"{name} triggers on push", False, "no push trigger")
            continue
        check(
            f"{name} triggers on a push to {default_branch}",
            runs_on_push_to(cfg["push"], default_branch),
            f"branches={branch_filter(cfg['push'])} tags={tag_filter(cfg['push'])}",
        )

    # A branch filter that names only branches the repo does not use as default
    # is the exact bug this test exists for. Flag it explicitly.
    for name, cfg in push_workflows.items():
        branches = branch_filter(cfg)
        if branches is None:
            continue
        if default_branch in branches:
            continue
        check(
            f"{name} does not filter away the default branch",
            False,
            f"branches={branches}, default={default_branch}",
        )

    # Release builds stay tag-triggered; that is intentional, not a gap.
    for name in TAG_ONLY_ALLOWED:
        if name not in docs:
            continue
        cfg = triggers(docs[name])
        push = cfg.get("push")
        if push is None:
            continue
        check(
            f"{name} stays release-only (tags, no branch filter)",
            branch_filter(push) is None and bool(tag_filter(push)),
            f"branches={branch_filter(push)} tags={tag_filter(push)}",
        )

    # A workflow that needs a credential this fork does not hold must not be
    # push-triggered: every push would paint the branch red for a missing
    # secret, which trains people to ignore red.
    for name, why in MANUAL_ONLY.items():
        if name not in docs:
            continue
        cfg = triggers(docs[name])
        check(
            f"{name} stays manual ({why})",
            "push" not in cfg and "workflow_dispatch" in cfg,
            f"triggers={sorted(cfg)}",
        )

    # The default branch must be discoverable, otherwise the whole check is
    # vacuous: an empty name would never match a filter and every test above
    # would pass for the wrong reason.
    check(
        "default branch is a non-empty name",
        bool(default_branch.strip()),
        repr(default_branch),
    )

    # A leftover `master` reference is the same bug in a place the branch
    # filters above do not cover (concurrency groups, env fallbacks).
    stale = []
    for path in sorted(WORKFLOW_DIR.glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if "master" in line:
                stale.append(f"{path.name}:{lineno}")
    check(
        "no workflow mentions master",
        not stale,
        ", ".join(stale),
    )

    return report()


def report():
    failures = 0
    for name, ok, detail in results:
        mark = "ok  " if ok else "FAIL"
        if not ok:
            failures += 1
        line = f"[{mark}] {name}"
        if detail:
            line += f"  ({detail})"
        print(line)
    print(f"\n{len(results) - failures}/{len(results)} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

# throwaway: verify that security-review starts on pull_request_target
# retrigger 2
