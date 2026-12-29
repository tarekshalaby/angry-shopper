import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scraper"))

import health

READING = datetime(2026, 12, 29, 21, 41, 33, tzinfo=timezone.utc)


def site(hidden: tuple[str, ...] = (), **ages: float) -> dict[str, object]:
    """What /api/health says if the given stores were last read that many hours after the reading began; the rest 1 h."""
    stores = {slug: (READING + timedelta(hours=ages.get(slug, 1))).isoformat() for slug in health.STORES}
    return {"built_at": stores["oscar"], "stores": stores, "hidden": {slug: stores[slug] for slug in hidden}}


class Missed(unittest.TestCase):
    def test_stores_read_before_the_reading_began_were_missed(self) -> None:
        self.assertEqual(health.missed(site(metro=-9, breadfast=-11), READING), ["metro", "breadfast"])
        self.assertEqual(health.missed(site(), READING), [])

    def test_a_store_that_has_failed_for_days_waits_for_the_regular_readings(self) -> None:
        self.assertEqual(health.missed(site(hidden=("talabat",), talabat=-360, metro=-9), READING), ["metro"])

    def test_a_store_never_read_is_not_missed(self) -> None:
        data = site()
        data["stores"]["oscar"] = None
        self.assertEqual(health.missed(data, READING), [])


class Stale(unittest.TestCase):
    def problems(self, hours: float, **kw: object) -> list[str]:
        return health.check(site(**kw), READING + timedelta(hours=hours))

    def test_only_stale_stores_are_problems(self) -> None:
        self.assertEqual(self.problems(6, metro=-9), [])
        self.assertEqual([p.split(":")[0] for p in self.problems(12, metro=-30)], ["metro"])
        self.assertIn("Hidden from the site", self.problems(12, metro=-90, hidden=("metro",))[0])

    def test_an_old_or_empty_site_is_a_problem(self) -> None:
        self.assertIn("last rebuilt 29 h ago", self.problems(30)[0])
        self.assertIn("no data", health.check({}, READING)[0])


def step(workflow: str, name: str) -> str:
    """The shell script of one step of a workflow."""
    text = (ROOT / ".github/workflows" / workflow).read_text()
    body = re.search(rf"- name: {re.escape(name)}.*?\n        run: \|\n(.*?)(?=\n\n?      - |\Z)", text, re.S)[1]
    return re.sub(r"^ {10}", "", body, flags=re.M)


class Workflows(unittest.TestCase):
    """The workflows' own shell scripts, with pretend programs in place of python and gh."""

    def run_step(self, script: str, programs: dict[str, str], **env: str) -> tuple[int, str, list[str]]:
        with tempfile.TemporaryDirectory() as folder:
            for name, body in programs.items():
                program = Path(folder, name)
                program.write_text(f'#!/bin/bash\necho "{name} $*" >> "$CALLS"\n{body}\n')
                program.chmod(0o755)
            calls = Path(folder, "calls")
            calls.touch()
            done = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True, timeout=30, env={
                "PATH": f"{folder}:{os.environ['PATH']}", "CALLS": str(calls), **env})
            return done.returncode, done.stdout, calls.read_text().splitlines()

    ALL = ["breadfast.py", "magento.py gourmet hyperone seoudi spinneys", "metro.py", "oscar.py", "talabat.py",
           "talabat.py --store carrefour"]

    def scrape(self, stores: str = "", failing: str = "") -> tuple[int, list[str]]:
        code, _, calls = self.run_step(step("scrape.yml", "Scrape stores"),
                                       {"python": f'[ "$*" != "scraper/{failing}" ]'}, STORES=stores)
        return code, sorted(call.removeprefix("python scraper/") for call in calls)

    def test_a_reading_covers_every_store(self) -> None:
        self.assertEqual(self.scrape(), (0, self.ALL))

    def test_a_second_reading_covers_only_the_missed_stores(self) -> None:
        self.assertEqual(self.scrape("metro breadfast"), (0, ["breadfast.py", "metro.py"]))
        self.assertEqual(self.scrape("seoudi,gourmet"), (0, ["magento.py gourmet seoudi"]))
        self.assertEqual(self.scrape("carrefour"), (0, ["talabat.py --store carrefour"]))
        self.assertEqual(self.scrape("nonsense"), (1, []))

    def test_one_failing_store_fails_the_step_but_not_the_others(self) -> None:
        for failing in self.ALL:
            self.assertEqual(self.scrape(failing=failing), (1, self.ALL), failing)

    def second_try(self, busy: bool, missed: str, health_fails: bool = False) -> tuple[int, list[str]]:
        gh = f'''case "$*" in
            *"--json status"*) echo {json.dumps(busy)};;
            *"--event schedule"*) echo 2026-12-29T21:41:33Z;;
        esac'''
        python = "exit 1" if health_fails else f'echo "{missed}"'
        code, _, calls = self.run_step(step("health.yml", "Read the stores again that the last reading missed"),
                                       {"gh": gh, "python": python})
        return code, [call for call in calls if "workflow run" in call or call.startswith("python")]

    def test_missed_stores_are_read_again(self) -> None:
        asked = "python scraper/health.py --missed-since 2026-12-29T21:41:33Z"
        self.assertEqual(self.second_try(False, "metro breadfast"),
                         (0, [asked, "gh workflow run scrape.yml -f stores=metro breadfast"]))
        self.assertEqual(self.second_try(False, ""), (0, [asked]))

    def test_no_second_reading_while_one_is_on_its_way_or_the_site_does_not_answer(self) -> None:
        self.assertEqual(self.second_try(True, "metro"), (0, []))
        code, calls = self.second_try(False, "", health_fails=True)
        self.assertEqual((code, len(calls)), (1, 1))


if __name__ == "__main__":
    unittest.main()
