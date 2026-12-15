#!/usr/bin/env python3
"""Run me when: you change test-levels.toml or the hosted workflow, to check that the full level matches CI.

The test reads `test-levels.toml` and the workflow that it names. It uses only the
standard library and no code of the runner. The Docker image does not copy
`test-levels.toml`, so the checks of the declaration skip there.

Known differences between the workflow and the full level:
  1. A command that runs in more than one job of the workflow is one command of the level.
  2. A command in `ci_only` runs only in hosted CI. The level lists it in `ci_only`, not in `commands`.
"""
from __future__ import annotations

import glob
import re
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DECLARATION = ROOT / "test-levels.toml"


def workflow_commands(text: str) -> list[str]:
    """The `run:` commands of a workflow, also the lines of a `run: |` block, in order."""
    found = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", lines[i])
        i += 1
        if not m:
            continue
        indent, rest = len(m[1]), m[2].strip()
        if rest in ("|", "|-", ">", ">-"):
            while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > indent):
                if lines[i].strip():
                    found.append(lines[i].strip())
                i += 1
        elif rest:
            found.append(rest)
    return found


def is_ci_only(command: str, prefixes: list[str]) -> bool:
    return any(command.startswith(p) for p in prefixes)


def compare(workflow: list[str], level: dict) -> list[str]:
    """Problems between the workflow commands and the full level. Empty list: they match."""
    ci_only = level.get("ci_only", [])
    expected = set(level["commands"])
    problems = []
    for cmd in level["commands"]:
        if is_ci_only(cmd, ci_only):
            problems.append(f"command of the level is ci_only: {cmd}")
    seen = set()  # difference 1: duplicates across jobs collapse
    for cmd in workflow:
        if cmd in seen:
            continue
        seen.add(cmd)
        if is_ci_only(cmd, ci_only):  # difference 2: ci_only commands are not in `commands`
            continue
        if cmd not in expected:
            problems.append(f"workflow command missing from the level: {cmd}")
    for cmd in level["commands"]:
        if cmd not in seen:
            problems.append(f"level command missing from the workflow: {cmd}")
    for prefix in ci_only:
        if not any(c.startswith(prefix) for c in workflow):
            problems.append(f"ci_only prefix matches no workflow command: {prefix}")
    return problems


def missing_escalate_paths(rules: list[dict], root: Path) -> list[str]:
    """Each path of an `escalate` rule must name a file, or a glob that matches a file."""
    missing = []
    for rule in rules:
        for pattern in rule["paths"]:
            if not any(Path(p).is_file() for p in glob.glob(str(root / pattern), recursive=True)):
                missing.append(pattern)
    return missing


class ComparisonTests(unittest.TestCase):
    """The comparison, tested on copies in memory. These need no declaration file."""

    LEVEL = {"commands": ["a one", "b two"], "ci_only": ["c range"]}
    WORKFLOW = ["a one", "c range --x", "a one", "b two"]

    def test_matching_copy_has_no_problem(self):
        self.assertEqual(compare(self.WORKFLOW, self.LEVEL), [])

    def test_changed_workflow_command(self):
        problems = compare(["a one", "b TWO", "c range"], self.LEVEL)
        self.assertIn("workflow command missing from the level: b TWO", problems)
        self.assertIn("level command missing from the workflow: b two", problems)

    def test_new_workflow_command(self):
        problems = compare(self.WORKFLOW + ["d new"], self.LEVEL)
        self.assertEqual(problems, ["workflow command missing from the level: d new"])

    def test_removed_workflow_command(self):
        problems = compare(["a one", "c range"], self.LEVEL)
        self.assertEqual(problems, ["level command missing from the workflow: b two"])

    def test_ci_only_command_in_commands(self):
        level = {"commands": ["a one", "c range"], "ci_only": ["c range"]}
        self.assertIn("command of the level is ci_only: c range", compare(["a one", "c range"], level))

    def test_block_commands_are_read(self):
        text = "steps:\n  - run: |\n      one\n      two\n  - run: three\n"
        self.assertEqual(workflow_commands(text), ["one", "two", "three"])


@unittest.skipUnless(DECLARATION.is_file(), "test-levels.toml is not in this tree (the Docker image omits it)")
class DeclarationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tomllib.loads(DECLARATION.read_text(encoding="utf-8"))

    def test_keys_that_the_test_uses(self):
        full = self.data["levels"]["full"]
        for key in ("commands", "ci_workflow", "ci_only", "exclusive"):
            self.assertIn(key, full)
        self.assertIs(full["exclusive"], True)

    def test_full_level_matches_the_workflow(self):
        full = self.data["levels"]["full"]
        text = (ROOT / full["ci_workflow"]).read_text(encoding="utf-8")
        self.assertEqual(compare(workflow_commands(text), full), [])

    def test_escalate_paths_exist(self):
        rules = self.data.get("escalate", [])
        self.assertTrue(rules)
        self.assertEqual(missing_escalate_paths(rules, ROOT), [])


if __name__ == "__main__":
    sys.exit(unittest.main())
