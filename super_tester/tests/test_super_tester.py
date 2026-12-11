"""The super manual tester, with fake runs: settings, batch file, cases, build check, stamp, fix loop and runner."""

from __future__ import annotations

import json
import tempfile
import tomllib
import unittest
from pathlib import Path

from super_tester import batch as batch_file
from super_tester import fixloop
from super_tester import settings as settings_file
from super_tester.buildcheck import check_build
from super_tester.cases import build_case
from super_tester.runner import browser_did_not_start, preflight, run_batch
from super_tester.settings import BuildCheck, SettingsError
from super_tester.stamp import GREEN, GREY, RED, ItemRun, stamp_batch, stamp_item

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"


def template_settings(**changes):
    data = tomllib.loads((TEMPLATES / "super-tester.toml").read_text())
    for dotted, value in changes.items():
        node = data
        *parents, last = dotted.split(".")
        for part in parents:
            node = node[part]
        node[last] = value
    return settings_file.parse(data)


def example_batch(**changes):
    data = json.loads((TEMPLATES / "batch-example.json").read_text())
    data.update(changes)
    return batch_file.parse(data)


def ready_settings():
    return template_settings(
        **{
            "targets.closer_os.confirmed": True,
            "roles.admin.confirmed": True,
            "roles.admin.signed_in_check": 'I should see "Admin"',
            "build_check.url": "/version.json",
            "build_check.json_key": "build_id",
        }
    )


def write_run(root: Path, run_id: str, *, status="passed", step_status="passed", criteria="passed", coverage=True, video=True, gaps=()):
    run_dir = root / ".hercules" / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "status": status,
                "case_id": "c",
                "steps": [{"index": 1, "action": "verify", "expected": 'I should see "Saved"', "status": step_status, "actual": "the page shows Cancelled"}],
                "evidence": {"video": "video.webm" if video else None},
            }
        )
    )
    (run_dir / "plan.json").write_text(
        json.dumps(
            {
                "results": [{"criterion": "1.1.c1", "text": "Saved is shown", "status": criteria, "actual": "x"}],
                "coverage": {"checked": coverage, "gaps": [{"step": step, "probability": 0.5, "repaired": False, "answered": False} for step in gaps]},
            }
        )
    )
    if video:
        (run_dir / "video.webm").write_bytes(b"\x1aE\xdf\xa3 fake webm data")
    (run_dir / "step-1.jpg").write_bytes(b"\xff\xd8 fake")
    return run_dir


class SettingsTests(unittest.TestCase):
    def test_the_template_loads_with_both_addresses_unconfirmed(self):
        settings = template_settings()
        self.assertEqual(settings.targets["closer_os"].base_url, "https://genads.org")
        self.assertEqual(settings.targets["crm"].base_url, "https://crm.genads.org")
        self.assertFalse(settings.targets["closer_os"].confirmed or settings.targets["crm"].confirmed)
        self.assertEqual((settings.parallel_runs, settings.headless, settings.video, settings.browser_main, settings.browser_backup), (1, True, True, "chromium", "webkit"))
        self.assertFalse(settings.explore or settings.telemetry)

    def test_a_password_or_key_in_the_file_is_refused(self):
        with self.assertRaises(SettingsError):
            template_settings(**{"roles.admin.password": "hunter2"})
        with self.assertRaises(SettingsError):
            template_settings(**{"jev.api_key_env": "sk-or-v1-0123456789abcdef0123456789abcdef"})
        with self.assertRaises(SettingsError):
            template_settings(**{"targets.crm.base_url": "https://me:pw@crm.genads.org"})

    def test_parallel_runs_and_another_hercules_version_are_refused(self):
        with self.assertRaises(SettingsError):
            template_settings(**{"run.parallel_runs": 2})
        with self.assertRaises(SettingsError):
            template_settings(hercules_version="2.1.0")


class BatchTests(unittest.TestCase):
    def test_the_example_batch_loads(self):
        batch = example_batch()
        self.assertEqual(len(batch.items), 1)
        self.assertEqual(batch.items[0].expected[0].spec_version, "v3")

    def test_fixers_notes_and_expectations_without_a_spec_are_refused(self):
        data = json.loads((TEMPLATES / "batch-example.json").read_text())
        data["items"][0]["fixer_notes"] = "it works now"
        with self.assertRaises(batch_file.BatchError):
            batch_file.parse(data)
        data = json.loads((TEMPLATES / "batch-example.json").read_text())
        data["items"][0]["expected"] = ['I should see "Saved"']
        with self.assertRaises(batch_file.BatchError):
            batch_file.parse(data)

    def test_more_than_ten_items_or_a_repeated_item_is_refused(self):
        data = json.loads((TEMPLATES / "batch-example.json").read_text())
        item = data["items"][0]
        data["items"] = [dict(item, item_id=f"CO-{n}") for n in range(11)]
        with self.assertRaises(batch_file.BatchError):
            batch_file.parse(data)
        data["items"] = [item, item]
        with self.assertRaises(batch_file.BatchError):
            batch_file.parse(data)


class CaseTests(unittest.TestCase):
    def test_a_case_signs_in_proves_the_role_does_the_item_and_rechecks_after_reopening(self):
        settings, batch = ready_settings(), example_batch()
        case = build_case(batch, batch.items[0], settings)
        actions = [step["action"] for step in case["steps"]]
        self.assertEqual(actions[0], 'Open "/"')
        self.assertIn('Fill "{{password}}" in "Password"', actions)
        self.assertIn({"action": "verify", "expected": 'I should see "Admin"'}, case["steps"])
        checks = [step["expected"] for step in case["steps"] if step["action"] == "verify"]
        self.assertEqual(checks.count('I should see "Test {{tag}}"'), 2, "checked, then checked again after opening the page again")
        self.assertEqual(case["test_data"]["password"], {"secret": "SUPER_TESTER_ADMIN_PASSWORD"})
        self.assertEqual(case["environment"]["browser_options"], {"headless": True, "record_video": True})
        self.assertEqual(case["environment"]["base_url"], "https://genads.org")
        self.assertEqual(case["priority"], "critical")
        self.assertNotIn("hunter", json.dumps(case))


class BuildCheckTests(unittest.TestCase):
    def test_the_build_must_match(self):
        check = BuildCheck(url="/version.json", json_key="meta.build")
        fetch = lambda url: ({}, json.dumps({"meta": {"build": "abc"}}).encode())
        self.assertTrue(check_build(check, "https://genads.org", "abc", fetch=fetch).ok)
        wrong = check_build(check, "https://genads.org", "xyz", fetch=fetch)
        self.assertFalse(wrong.ok)
        self.assertIn("abc", wrong.reason)
        self.assertFalse(check_build(BuildCheck(), "https://genads.org", "abc", fetch=fetch).ok, "not set up yet")
        header = BuildCheck(url="https://genads.org/", header="X-Build-Id")
        self.assertTrue(check_build(header, "https://genads.org", "abc", fetch=lambda url: ({"x-build-id": "abc"}, b"")).ok)


class StampTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def item(self, run_dir, **changes):
        values = dict(item_id="CO-101", run_id=run_dir.name if run_dir else None, run_dir=run_dir, exit_code=0, browser="chromium", build_id="abc", role_confirmed=True, target_confirmed=True)
        values.update(changes)
        return ItemRun(**values)

    def test_green_needs_every_proof(self):
        self.assertEqual(stamp_item(self.item(write_run(self.tmp, "r1")), "abc").verdict, GREEN)

    def test_grey_when_any_proof_is_missing(self):
        cases = {
            "unconfirmed role": (write_run(self.tmp, "r2"), {"role_confirmed": False}),
            "other build": (write_run(self.tmp, "r3"), {"build_id": "old"}),
            "no video": (write_run(self.tmp, "r4", video=False), {}),
            "criterion unverified": (write_run(self.tmp, "r5", criteria="unverified"), {}),
            "no coverage audit": (write_run(self.tmp, "r6", coverage=False), {}),
            "unanswered audit gap": (write_run(self.tmp, "r7", gaps=(2,)), {}),
        }
        for name, (run_dir, changes) in cases.items():
            with self.subTest(name):
                self.assertEqual(stamp_item(self.item(run_dir, **changes), "abc").verdict, GREY)
        missing_plan = write_run(self.tmp, "r8")
        (missing_plan / "plan.json").unlink()
        self.assertEqual(stamp_item(self.item(missing_plan), "abc").verdict, GREY)

    def test_red_carries_the_failed_check_and_the_video(self):
        stamp = stamp_item(self.item(write_run(self.tmp, "r9", status="failed", step_status="failed")), "abc")
        self.assertEqual(stamp.verdict, RED)
        self.assertIn("Cancelled", stamp.failed_check)
        self.assertTrue(stamp.video.endswith("video.webm"))

    def test_the_batch_counts_every_required_item(self):
        stamp = stamp_batch("B1", "abc", ["CO-101", "CO-102"], [self.item(write_run(self.tmp, "r10"))])
        self.assertEqual((stamp.verdict, stamp.required, stamp.started, stamp.finished, stamp.green), (GREY, 2, 1, 1, 1))
        self.assertEqual(stamp.not_run, ["CO-102"])


class FixLoopTests(unittest.TestCase):
    def test_a_red_item_turns_green_only_on_a_fresh_run_of_a_new_build(self):
        from super_tester.stamp import ItemStamp

        history = fixloop.ItemHistory("CO-101")
        fixloop.record(history, ItemStamp("CO-101", RED, run_id="r1", build_id="b1"), max_rounds=2)
        self.assertEqual(history.state, "fix_needed")
        fixloop.record(history, ItemStamp("CO-101", GREEN, run_id="r2", build_id="b1"), max_rounds=2)
        self.assertEqual((history.rounds[-1].verdict, history.state), (GREY, "fix_needed"))
        fixloop.record(history, ItemStamp("CO-101", GREEN, run_id="r3", build_id="b2"), max_rounds=2)
        self.assertEqual(history.state, GREEN)

    def test_two_red_rounds_go_to_chase(self):
        from super_tester.stamp import ItemStamp

        history = fixloop.ItemHistory("CO-101")
        fixloop.record(history, ItemStamp("CO-101", RED, run_id="r1", build_id="b1"), max_rounds=2)
        fixloop.record(history, ItemStamp("CO-101", RED, run_id="r2", build_id="b2"), max_rounds=2)
        self.assertEqual(history.state, "to_chase")


class RunnerTests(unittest.TestCase):
    ENV = {"OPENROUTER_API_KEY": "x", "SUPER_TESTER_ADMIN_USER": "u", "SUPER_TESTER_ADMIN_PASSWORD": "p"}

    def test_preflight_lists_what_is_missing(self):
        run = lambda command, env, timeout: (0, "2.0.3\n", "")
        problems = preflight(template_settings(), example_batch(), {}, run)
        text = "\n".join(problems)
        self.assertIn("no model key found", text)
        self.assertIn("ANTHROPIC_API_KEY", text)
        self.assertIn("SUPER_TESTER_ADMIN_PASSWORD", text)
        self.assertEqual(preflight(ready_settings(), example_batch(), self.ENV, run), [])

    def test_a_wrong_build_stops_before_any_browser(self):
        calls = []

        def run(command, env, timeout):
            calls.append(command)
            return 0, "hercules 2.0.3", ""

        project = Path(tempfile.mkdtemp())
        outcome = run_batch(example_batch(build_id="new"), ready_settings(), project, env=self.ENV, run=run, fetch=lambda url: ({}, b'{"build_id": "old"}'))
        self.assertIsNone(outcome.stamp)
        self.assertTrue(all(command[1] == "version" for command in calls), "no item ran")

    def test_one_item_at_a_time_with_the_backup_browser_only_when_chromium_cannot_start(self):
        project = Path(tempfile.mkdtemp())
        browsers = []

        def run(command, env, timeout):
            if command[1] == "version":
                return 0, "2.0.3", ""
            case = json.loads(Path(command[2]).read_text())
            browser = case["environment"]["browser"]
            browsers.append(browser)
            self.assertEqual(env["HERCULES_TELEMETRY"], "false")
            self.assertEqual((env["HERCULES_DECIDER_BACKEND"], env["HERCULES_LLM_PROVIDER"]), ("jev", "openrouter"))
            self.assertIn("--strict", command)
            self.assertEqual(command[command.index("--mode") + 1], "hybrid")
            if browser == "chromium":
                return 2, "", "BrowserType.launch: Executable doesn't exist"
            write_run(project, "run-webkit")
            return 0, json.dumps({"run_id": "run-webkit", "status": "passed"}), ""

        outcome = run_batch(example_batch(build_id="abc"), ready_settings(), project, env=self.ENV, run=run, fetch=lambda url: ({}, b'{"build_id": "abc"}'))
        self.assertEqual(browsers, ["chromium", "webkit"])
        self.assertEqual(outcome.stamp.verdict, GREEN)
        kept = sorted(path.name for path in (outcome.folder / "CO-101" / "run-webkit").iterdir())
        self.assertEqual(kept, ["final-screenshot.jpg", "plan.json", "run.json", "video.webm"])
        self.assertTrue((outcome.folder / "stamp.json").is_file())

    def test_an_anthropic_key_alone_runs_claude_for_everything(self):
        project = Path(tempfile.mkdtemp())
        seen = {}

        def run(command, env, timeout):
            if command[1] == "version":
                return 0, "2.0.3", ""
            seen.update(
                mode=command[command.index("--mode") + 1],
                jev="--jev-key-env" in command,
                backend=env["HERCULES_DECIDER_BACKEND"],
                provider=env["HERCULES_LLM_PROVIDER"],
                model=env["HERCULES_LLM_MODEL"],
            )
            write_run(project, "run-1")
            return 0, json.dumps({"run_id": "run-1", "status": "passed"}), ""

        env = {"ANTHROPIC_API_KEY": "x", "SUPER_TESTER_ADMIN_USER": "u", "SUPER_TESTER_ADMIN_PASSWORD": "p"}
        outcome = run_batch(example_batch(build_id="abc"), ready_settings(), project, env=env, run=run, fetch=lambda url: ({}, b'{"build_id": "abc"}'))
        self.assertEqual(seen, {"mode": "pure", "jev": False, "backend": "local", "provider": "anthropic", "model": "claude-sonnet-5-5"})
        self.assertEqual(outcome.stamp.verdict, GREEN)

    def test_a_failed_check_is_never_retried_in_the_backup_browser(self):
        self.assertFalse(browser_did_not_start(1, {"steps": [{"status": "passed"}, {"status": "failed"}]}, ""))
        self.assertTrue(browser_did_not_start(2, None, "Failed to launch chromium"))


if __name__ == "__main__":
    unittest.main()
