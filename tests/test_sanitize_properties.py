"""Property-based tests for the privacy boundary in agent_monitor.sanitize."""

import shlex
import string
import unicodedata
import unittest

from hypothesis import given, settings
from hypothesis import strategies as st

from agent_monitor.sanitize import (
    MAX_ACTIVITY_FILES,
    SAFE_STATUSES,
    clean_text,
    command_activity,
    command_label,
    file_activity,
    title_from,
)

# Same examples on every run and machine: fixed seed, no example database, no timing deadline.
PROPERTY = settings(derandomize=True, database=None, deadline=None)
# Labels are built from lowercase words, so an uppercase secret showing up in one is a leak.
SECRETS = st.text(string.ascii_uppercase, min_size=12, max_size=24)
WORDS = st.text(string.ascii_lowercase + string.digits + "-_.", min_size=1, max_size=12)
NAMES = st.from_regex(r"[a-z_][a-z0-9_]{0,11}", fullmatch=True)
# A shell or env executable reinterprets the next argument as the command, so keep it out.
EXECUTABLES = WORDS.filter(lambda word: word not in {"bash", "sh", "zsh", "env"})
NOT_STRINGS = st.one_of(st.none(), st.integers(), st.binary(), st.lists(st.text(max_size=3), max_size=3))


class SanitizePropertyTests(unittest.TestCase):
    def assert_clean(self, text, limit):
        self.assertLessEqual(len(text), limit)
        self.assertEqual(" ".join(text.split()), text, "single spaces only, no other whitespace")
        self.assertFalse([char for char in text if unicodedata.category(char).startswith("C")])

    @PROPERTY
    @given(st.text(), st.integers(min_value=1, max_value=200))
    def test_clean_text_is_single_line_printable_bounded_and_idempotent(self, value, limit):
        cleaned = clean_text(value, limit)
        self.assert_clean(cleaned, limit)
        self.assertEqual(clean_text(cleaned, limit), cleaned)

    @PROPERTY
    @given(st.lists(WORDS, min_size=1, max_size=8), st.integers(min_value=1, max_value=200))
    def test_clean_text_keeps_clean_text_that_fits(self, words, limit):
        value = " ".join(words)
        if len(value) <= limit:
            self.assertEqual(clean_text(value, limit), value)

    @PROPERTY
    @given(st.one_of(NOT_STRINGS, st.text()), st.integers(min_value=-5, max_value=200))
    def test_clean_text_rejects_non_strings_and_empty_limits(self, value, limit):
        if not isinstance(value, str) or limit <= 0:
            self.assertEqual(clean_text(value, limit), "")

    @PROPERTY
    @given(st.one_of(NOT_STRINGS, st.text()), st.one_of(NOT_STRINGS, st.text()), st.integers(min_value=1, max_value=200))
    def test_title_is_one_clean_bounded_line_or_the_generic_title(self, title, preview, limit):
        result = title_from(title, preview, limit)
        if result != "Untitled session":
            self.assert_clean(result, limit)

    @PROPERTY
    @given(st.one_of(NOT_STRINGS, st.text()))
    def test_command_label_never_fails_and_is_short_and_clean(self, command):
        self.assert_clean(command_label(command), 48)

    @PROPERTY
    @given(
        secret=SECRETS,
        assignments=st.lists(NAMES, max_size=3),
        use_env=st.booleans(),
        executable=EXECUTABLES,
        first_argument=WORDS,
        arguments=st.lists(WORDS, max_size=3),
        wrap_in_shell=st.booleans(),
    )
    def test_command_label_never_projects_environment_values_or_later_arguments(
        self, secret, assignments, use_env, executable, first_argument, arguments, wrap_in_shell
    ):
        parts = [f"{name}={secret}" for name in assignments]
        if use_env:
            parts += ["env", "-u", secret, f"SETTING={secret}"]
        parts += [executable, first_argument, secret, *arguments]
        command = shlex.join(parts)
        if wrap_in_shell:
            command = shlex.join(["/bin/bash", "-lc", command])
        self.assertNotIn(secret, command_label(command))

    @PROPERTY
    @given(
        command=st.one_of(st.sampled_from(["pytest -q", "npm test", "python3 -m unittest", "cargo test"]), WORDS),
        status=st.one_of(NOT_STRINGS, st.text()),
        output=st.one_of(st.none(), st.text()),
        secret=SECRETS,
    )
    def test_command_activity_projects_only_fixed_fields_and_never_output(self, command, status, output, secret):
        activity = command_activity({"command": command, "status": status, "aggregatedOutput": f"{output or ''} {secret}"})
        self.assertLessEqual(set(activity), {"type", "label", "status", "result"})
        self.assertEqual(activity["type"], "command")
        self.assertIn(activity["status"], SAFE_STATUSES | {"unknown"})
        self.assertIn(activity.get("result"), {None, "failed", "passed", "completed"})
        self.assertNotIn(secret, repr(activity))

    @PROPERTY
    @given(
        changes=st.lists(
            st.one_of(st.fixed_dictionaries({"path": st.text()}), st.fixed_dictionaries({"file": st.text()}), NOT_STRINGS),
            max_size=12,
        ),
        status=st.one_of(NOT_STRINGS, st.text()),
    )
    def test_file_activity_projects_only_bounded_unique_basenames(self, changes, status):
        activity = file_activity({"changes": changes, "status": status})
        self.assertEqual(set(activity), {"type", "count", "files", "status"})
        self.assertEqual(activity["count"], min(len(changes), 999))
        self.assertIn(activity["status"], SAFE_STATUSES | {"unknown"})
        files = activity["files"]
        self.assertLessEqual(len(files), MAX_ACTIVITY_FILES)
        self.assertEqual(len(set(files)), len(files))
        for name in files:
            self.assertNotIn("/", name)
            self.assert_clean(name, 64)

    @PROPERTY
    @given(st.lists(st.tuples(st.lists(SECRETS, min_size=1, max_size=3), WORDS, st.sampled_from(["path", "file"])), max_size=12))
    def test_file_activity_never_projects_directories(self, paths):
        changes = [{key: "/" + "/".join([*directories, name])} for directories, name, key in paths]
        files = repr(file_activity({"changes": changes})["files"])
        for directories, _, _ in paths:
            for directory in directories:
                self.assertNotIn(directory, files)

    @PROPERTY
    @given(st.one_of(NOT_STRINGS, st.text(), st.dictionaries(st.text(max_size=3), st.text(max_size=3), max_size=3)))
    def test_file_activity_without_a_change_list_projects_nothing(self, changes):
        self.assertEqual(file_activity({"changes": changes})["files"], [])


if __name__ == "__main__":
    unittest.main()
