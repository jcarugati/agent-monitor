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
# Labels are built from lowercase words, so an uppercase secret showing up in one is a leak. Secrets
# are longer than any word, so no word can contain one even case-folded.
SECRETS = st.text(string.ascii_uppercase, min_size=13, max_size=24)
# Quoted values with spaces are where a naive whitespace split would leak part of a value.
SPACED_SECRETS = st.text(string.ascii_uppercase + " ", min_size=1, max_size=24).filter(str.strip)
WORDS = st.text(string.ascii_lowercase + string.digits + "-_.", min_size=1, max_size=12)
# env takes any name before "=" (a.b, MY-TOKEN), and bash also has NAME+=value.
NAMES = st.from_regex(r"[A-Za-z_.][A-Za-z0-9_.-]{0,11}\+?", fullmatch=True)
# A shell or env executable reinterprets the next argument as the command, so keep it out.
# An option-like word would be read as an env option, so keep those out too.
EXECUTABLES = WORDS.filter(lambda word: word not in {"bash", "sh", "zsh", "env"} and not word.startswith("-"))
NOT_STRINGS = st.one_of(st.none(), st.integers(), st.binary(), st.lists(st.text(max_size=3), max_size=3))
# env option forms, with {} standing for a secret value: separate, bundled, attached, long, and prefixed.
ENV_OPTIONS = st.lists(
    st.sampled_from([
        ["-u", "{}"], ["-iu", "{}"], ["-u{}"], ["--unset", "{}"], ["--un", "{}"], ["--unset={}"],
        ["-C", "/{}"], ["-iC", "/{}"], ["--chdir", "/{}"], ["-a", "{}"], ["--argv0", "{}"],
        ["-S", "{}"], ["-f", "/{}"], ["-i"], ["-"], ["-0"], ["-v"],
    ]),
    max_size=3,
)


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
    @given(st.lists(WORDS, min_size=1, max_size=8), st.integers(min_value=0, max_value=50))
    def test_clean_text_keeps_clean_text_that_fits(self, words, room):
        value = " ".join(words)
        self.assertEqual(clean_text(value, len(value) + room), value)

    @PROPERTY
    @given(NOT_STRINGS, st.integers(min_value=-5, max_value=200), st.text(), st.integers(max_value=0))
    def test_clean_text_rejects_non_strings_and_empty_limits(self, not_string, limit, text, empty_limit):
        self.assertEqual(clean_text(not_string, limit), "")
        self.assertEqual(clean_text(text, empty_limit), "")

    @PROPERTY
    @given(st.one_of(NOT_STRINGS, st.text()), st.one_of(NOT_STRINGS, st.text()), st.integers(min_value=1, max_value=200))
    def test_title_is_one_clean_bounded_line_or_the_generic_title(self, title, preview, limit):
        result = title_from(title, preview, limit)
        if result != "Untitled session":
            self.assert_clean(result, limit)

    @PROPERTY
    @given(WORDS, SECRETS, st.sampled_from(["\n", "\r\n", "\u2028"]))
    def test_title_projects_only_the_first_meaningful_line(self, first, secret, separator):
        self.assertEqual(title_from(f"{first}{separator}{secret}", secret, 200), first)
        self.assertEqual(title_from(None, f"{separator}{first}{separator}{secret}", 200), first)

    @PROPERTY
    @given(st.one_of(NOT_STRINGS, st.text()))
    def test_command_label_never_fails_and_is_short_and_clean(self, command):
        self.assert_clean(command_label(command), 48)

    @PROPERTY
    @given(
        secret=SPACED_SECRETS,
        assignments=st.lists(NAMES, max_size=3),
        use_env=st.booleans(),
        env_names=st.tuples(NAMES, NAMES),
        executable=EXECUTABLES,
        first_argument=WORDS,
        arguments=st.lists(WORDS, max_size=3),
        env_options=ENV_OPTIONS,
        env_separator=st.sampled_from([[], ["--"], ["-i", "--"]]),
        dangling_quote=st.sampled_from(["", "'", '"']),
        wrap_in_shell=st.booleans(),
    )
    def test_command_label_never_projects_environment_values_or_later_arguments(
        self, secret, assignments, use_env, env_names, executable, first_argument, arguments, env_options, env_separator,
        dangling_quote, wrap_in_shell,
    ):
        def label_for(prefix):
            command = shlex.join([*prefix, executable, first_argument, secret, *arguments])
            # An unbalanced quote later in the command (say, an apostrophe in a heredoc) makes shlex fail.
            if dangling_quote:
                command += f" {dangling_quote}tail"
            if wrap_in_shell:
                command = shlex.join(["/bin/bash", "-lc", command])
            return command_label(command)

        prefix = [f"{name}={secret}" for name in assignments]
        if use_env:
            options = [word.format(secret) for option in env_options for word in option]
            before, after = env_names
            prefix += ["env", *options, f"{before}={secret}", *env_separator, f"{after}={secret}"]
        label = label_for(prefix)
        # Everything except the secrets and the variable names is lowercase, so any uppercase letter is a leak.
        self.assertFalse([char for char in label if char.isupper()], label)
        self.assertEqual(label, label_for([]), "an environment prefix must not change the label")

    @PROPERTY
    @given(
        name=NAMES,
        secret=SECRETS,
        words=st.lists(WORDS, max_size=2),
        # Includes an "=" inside the value, which must not hide the opening $( or ${.
        form=st.sampled_from(["$({})", "${{X:-{}}}", "${{X:={}}}", "$(X=1 {})", "`{}`", "`X=1 {}`", "({})", "$(({}))"]),
        template=st.sampled_from(["{name}={value}", "env {name}={value}", "env -u {value}", "env -C {value}"]),
        executable=EXECUTABLES,
        arguments=st.lists(WORDS, max_size=2),
    )
    def test_command_label_never_projects_part_of_an_unquoted_multi_word_value(
        self, name, secret, words, form, template, executable, arguments
    ):
        # Unquoted, so the word split cuts the value apart: the label must not be any piece of it.
        value = form.format(" ".join([*words, f"/{secret}/{secret}", secret]))
        command = f"{template.format(name=name, value=value)} {shlex.join([executable, *arguments])}"
        label = command_label(command)
        self.assertFalse([char for char in label if char.isupper()], label)

    @PROPERTY
    @given(
        directories=st.lists(SECRETS, min_size=1, max_size=2),
        executable=EXECUTABLES,
        script=WORDS,
        secret=SECRETS,
        arguments=st.lists(st.one_of(WORDS, SPACED_SECRETS), max_size=3),
        # "=" inside a path does not make the executable an assignment.
        equals_folder=st.sampled_from(["", "/mode=prod"]),
    )
    def test_command_label_projects_only_the_executable_and_script_basenames(
        self, directories, executable, script, secret, arguments, equals_folder
    ):
        folder = "/" + "/".join(directories) + equals_folder
        # Every example also runs each executable that has its own label, so no branch depends on the draw.
        for name in (executable, "python", "python3", "node", "git", "npm", "pnpm", "yarn", "cargo", "go", "pytest"):
            # Interpreters project their script's basename; any other first argument (a git subcommand
            # outside the allowlist, say) must not appear at all, even lowercased.
            first_argument = f"{folder}/{script}" if name in {"python", "python3", "node"} else secret
            label = command_label(shlex.join([f"{folder}/{name}", first_argument, *arguments]))
            self.assertFalse([char for char in label if char.isupper()], label)
            for hidden in [*directories, secret]:
                self.assertNotIn(hidden.lower(), label.lower())

    @PROPERTY
    @given(
        command=st.one_of(st.sampled_from(["pytest -q", "npm test", "python3 -m unittest", "cargo test"]), WORDS, st.text(), NOT_STRINGS),
        status=st.one_of(NOT_STRINGS, st.text()),
        output=st.one_of(NOT_STRINGS, st.text()),
    )
    def test_command_activity_projects_only_fixed_fields_and_never_output(self, command, status, output):
        activity = command_activity({"command": command, "status": status, "aggregatedOutput": output})
        # Every field is pinned, so none can carry output: the label ignores it and the rest are fixed values.
        self.assertLessEqual(set(activity), {"type", "label", "status", "result"})
        self.assertEqual(activity["type"], "command")
        self.assertEqual(activity["label"], command_label(command), "the label must not depend on output")
        self.assertIn(activity["status"], SAFE_STATUSES | {"unknown"})
        self.assertIn(activity.get("result"), {None, "failed", "passed", "completed"})

    @PROPERTY
    @given(
        changes=st.lists(
            st.one_of(
                st.fixed_dictionaries({"path": st.one_of(st.text(), NOT_STRINGS)}),
                st.fixed_dictionaries({"file": st.one_of(st.text(), NOT_STRINGS)}),
                NOT_STRINGS,
            ),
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
    def test_file_activity_projects_exactly_the_first_distinct_basenames(self, paths):
        changes = [{key: "/" + "/".join([*directories, name])} for directories, name, key in paths]
        expected = list(dict.fromkeys(name for _, name, _ in paths))[:MAX_ACTIVITY_FILES]
        self.assertEqual(file_activity({"changes": changes})["files"], expected)

    @PROPERTY
    @given(st.one_of(st.none(), st.integers(), st.binary(), st.text(), st.dictionaries(st.text(max_size=3), st.text(max_size=3), max_size=3)))
    def test_file_activity_without_a_change_list_projects_nothing(self, changes):
        activity = file_activity({"changes": changes})
        self.assertEqual((activity["count"], activity["files"]), (0, []))


if __name__ == "__main__":
    unittest.main()
