import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The one list of gates; README, CONTRIBUTING, and CI must all run exactly these, in this order.
GATES = [
    "python3 -m unittest discover -s tests -v",
    "python3 -m py_compile server.py agent_monitor/*.py tests/*.py",
    "node --check frontend/app.js",
    "npx eslint frontend/app.js",
    "ruff check .",
    "mypy --strict agent_monitor",
    "bash -n install.sh",
    "shellcheck install.sh",
    'git diff --check "$(git hash-object -t tree /dev/null)"',
]
# CI steps that install the gates' tools rather than check anything.
SETUP_COMMANDS = {"python3 -m pip install -r requirements-dev.txt", "npm ci"}


def documented_gates(relative, heading):
    text = (ROOT / relative).read_text(encoding="utf-8")
    section = text.split(f"\n{heading}\n", 1)[1]
    return section.split("```bash\n", 1)[1].split("\n```", 1)[0].splitlines()


class PublicRepositoryContractTests(unittest.TestCase):
    def test_public_repository_files_and_generic_names_are_present(self):
        for relative in (
            "LICENSE",
            "SECURITY.md",
            "CONTRIBUTING.md",
            ".github/workflows/ci.yml",
            "deploy/agent-monitor.service",
            "agent_monitor/__init__.py",
        ):
            self.assertTrue((ROOT / relative).is_file(), relative)
        legacy_package = "codex" + "_monitor"
        legacy_service = "codex" + "-monitor.service"
        self.assertFalse((ROOT / legacy_package).exists())
        self.assertFalse((ROOT / "deploy" / legacy_service).exists())
        self.assertFalse((ROOT / "docs/superpowers").exists())

    def test_readme_covers_install_access_privacy_api_and_operations(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for required in (
            "# Agent Monitor",
            "## Quick start",
            "## Direct run",
            "## Install as a user service",
            "## Tailscale access",
            "## Uninstall",
            "## Provider requirements",
            "## Privacy guarantees",
            "## API endpoints",
            "## Troubleshooting",
            "mode=ro",
            "127.0.0.1",
            "./install.sh --tailscale",
        ):
            self.assertIn(required, readme)

    def test_documented_gates_match_ci_steps(self):
        self.assertEqual(documented_gates("README.md", "## Development"), GATES)
        self.assertEqual(documented_gates("CONTRIBUTING.md", "## Verify changes"), GATES)
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        # One single-line command per step keeps this parse exact; any other form ("|", or a
        # command on the next line) yields a value that is not a gate, so the test fails.
        commands = [value.strip() for value in re.findall(r"^\s*(?:- )?run:(.*)$", workflow, re.MULTILINE)]
        self.assertEqual([command for command in commands if command not in SETUP_COMMANDS], GATES)
        for version in ("3.11", "3.12", "3.13"):
            self.assertIn(f'"{version}"', workflow)


if __name__ == "__main__":
    unittest.main()
