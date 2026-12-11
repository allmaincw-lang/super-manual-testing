"""Reading the key, model, addresses and logins from a .env file."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from super_tester import envfile
from super_tester import settings as settings_file


class EnvFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def test_parse_reads_comments_quotes_and_export(self):
        found = envfile.parse(
            "# a comment\n"
            "export OPENROUTER_API_KEY=abc123  # trailing comment\n"
            'SUPER_TESTER_READER_MODEL="vendor/model-1"\n'
            "SUPER_TESTER_ADMIN_PASSWORD='p#ss word'\n"
            "not a line\n"
            "EMPTY=\n"
        )
        self.assertEqual(found["OPENROUTER_API_KEY"], "abc123")
        self.assertEqual(found["SUPER_TESTER_READER_MODEL"], "vendor/model-1")
        self.assertEqual(found["SUPER_TESTER_ADMIN_PASSWORD"], "p#ss word")
        self.assertEqual(found["EMPTY"], "")

    def test_the_shell_wins_over_the_file(self):
        path = self.folder / ".env"
        path.write_text("OPENROUTER_API_KEY=from-file\nSUPER_TESTER_ADMIN_USER=tester\n")
        env = envfile.merged(path, {"OPENROUTER_API_KEY": "from-shell"})
        self.assertEqual((env["OPENROUTER_API_KEY"], env["SUPER_TESTER_ADMIN_USER"]), ("from-shell", "tester"))

    def test_it_finds_every_env_file_itself_and_the_earlier_one_wins(self):
        given = self.folder / "mine.env"
        given.write_text("A=given\n")
        project = Path(tempfile.mkdtemp())
        (project / ".env").write_text("A=project\nB=project\n")
        home = Path(tempfile.mkdtemp())
        (home / ".env").write_text("B=home\nC=home\n")
        found = envfile.find_all(given, project, {}, cwd=self.folder, home=home)
        self.assertEqual(found[0], given)
        self.assertIn(project / ".env", found)
        self.assertEqual(found[-1], home / ".env")
        env = envfile.merged(found, {})
        self.assertEqual((env["A"], env["B"], env["C"]), ("given", "project", "home"))
        self.assertEqual(envfile.find_all(None, project, {"SUPER_TESTER_ENV_FILE": str(given)}, cwd=self.folder, home=home)[0], given)
        self.assertNotIn(given, envfile.find_all(None, project, {}, cwd=self.folder, home=home))

    def test_the_file_fills_the_settings_and_confirms_what_it_lists(self):
        env = {
            "SUPER_TESTER_CLOSER_OS_URL": "https://app.example.test",
            "SUPER_TESTER_CONFIRMED": "closer_os, admin",
            "SUPER_TESTER_BUILD_URL": "/version.json",
            "SUPER_TESTER_BUILD_JSON_KEY": "build_id",
        }
        settings = settings_file.load(None, env)
        self.assertEqual(settings.targets["closer_os"].base_url, "https://app.example.test")
        self.assertEqual(settings.targets["crm"].base_url, "https://crm.genads.org", "an address the file leaves out keeps its setting")
        self.assertTrue(settings.targets["closer_os"].confirmed and settings.roles["admin"].confirmed)
        self.assertFalse(settings.targets["crm"].confirmed)
        self.assertTrue(settings.build_check.configured)

    def test_the_names_the_example_lists_are_the_ones_the_tester_expects(self):
        example = envfile.parse((envfile.REPO_ROOT / ".env.example").read_text())
        self.assertTrue(set(envfile.EXPECTED + envfile.MODEL_KEYS + envfile.OPTIONAL) <= set(example))
        self.assertTrue(all(value == "" for value in example.values()), "the example holds no values")
        self.assertEqual(envfile.missing({"SUPER_TESTER_ADMIN_USER": "x"}), ["SUPER_TESTER_ADMIN_PASSWORD"])


class ModelChoiceTests(unittest.TestCase):
    def test_the_first_key_found_picks_the_model(self):
        from super_tester.models import choose

        self.assertIsNone(choose({}))
        self.assertEqual((choose({"OPENAI_API_KEY": "x"}).provider, choose({"OPENAI_API_KEY": "x"}).mode), ("openai", "pure"))
        both = choose({"OPENAI_API_KEY": "x", "ANTHROPIC_API_KEY": "y"})
        self.assertEqual((both.provider, both.model, both.key_env), ("anthropic", "claude-sonnet-5-5", "ANTHROPIC_API_KEY"))
        router = choose({"OPENROUTER_API_KEY": "z", "ANTHROPIC_API_KEY": "y"})
        self.assertEqual((router.provider, router.mode), ("openrouter", "hybrid"))
        forced = choose({"OPENROUTER_API_KEY": "z", "ANTHROPIC_API_KEY": "y", "SUPER_TESTER_PROVIDER": "anthropic", "SUPER_TESTER_READER_MODEL": "claude-opus-5-5"})
        self.assertEqual((forced.provider, forced.model), ("anthropic", "claude-opus-5-5"))
        self.assertIsNone(choose({"SUPER_TESTER_PROVIDER": "openai"}), "the forced provider's key is missing")
        with self.assertRaises(ValueError):
            choose({"SUPER_TESTER_PROVIDER": "somebody"})


if __name__ == "__main__":
    unittest.main()
