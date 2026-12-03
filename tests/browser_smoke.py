"""Optional real-browser smoke test. Start the Go server before running this file."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from playwright.sync_api import sync_playwright, expect


class BrowserSmoke(unittest.TestCase):
    def test_timezone_rules(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(accept_downloads=True)
            page.goto(os.environ.get("TEAMS_URL", "http://127.0.0.1:8080"))
            page.locator("#toggle-paste").click()
            page.locator("#paste-input").fill("id,name,points,timezone\na,Anna,50,0\nb,Bob,50,0\nc,Carla,50,6\nd,Dan,50,6")
            page.locator("#import-text").click()
            expect(page.locator("#people tr")).to_have_count(4)
            expect(page.get_by_role("combobox", name="Часовой пояс: Anna", exact=True)).to_have_value("0")
            page.locator("#team-count").fill("2")
            page.locator("#timezone-mode").select_option("same")
            page.locator("#solve").click()
            expect(page.locator(".team")).to_have_count(2, timeout=30000)
            expect(page.locator("#report .bad")).to_have_count(0)
            with page.expect_download() as downloaded:
                page.locator("#export-json").click()
            result = json.loads(Path(downloaded.value.path()).read_text(encoding="utf-8"))
            self.assertTrue(all(len({p["timezone"] for p in t["members"]}) == 1 for t in result["teams"]))
            page.locator("#timezone-mode").select_option("different")
            with page.expect_response("**/api/solve") as response:
                page.locator("#solve").click()
            result = response.value.json()
            self.assertEqual(result["status"], "OPTIMAL")
            self.assertTrue(all(len({p["timezone"] for p in t["members"]}) == 2 for t in result["teams"]))
            page.get_by_role("combobox", name="Часовой пояс: Anna", exact=True).select_option("6")
            page.locator("#solve").click()
            expect(page.locator("#notice")).to_contain_text("INFEASIBLE", timeout=30000)
            page.locator("#timezone-severity").select_option("soft")
            page.locator("#timezone-weight").fill("7")
            with page.expect_response("**/api/solve") as response:
                page.locator("#solve").click()
            result = response.value.json()
            self.assertEqual(result["metrics"]["soft_penalty"], 7)
            with page.expect_download() as downloaded:
                page.locator("#save-scenario").click()
            scenario = json.loads(Path(downloaded.value.path()).read_text(encoding="utf-8"))
            self.assertEqual(scenario["config"]["timezone_mode"], "different")
            self.assertEqual(scenario["participants"][0]["timezone"], 6)
            browser.close()

    def test_user_journey(self):
        with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
            browser = pw.chromium.launch()
            page = browser.new_page(accept_downloads=True)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(os.environ.get("TEAMS_URL", "http://127.0.0.1:8080"))
            page.get_by_role("button", name="Пример", exact=True).click()
            expect(page.locator("#people tr")).to_have_count(12)
            page.locator("#solve").click()
            expect(page.locator(".team")).to_have_count(3, timeout=30000)
            expect(page.locator("#result-status")).to_contain_text("OPTIMAL")
            expect(page.locator("#report .bad")).to_have_count(0)
            with page.expect_download() as downloaded:
                page.locator("#export-json").click()
            output = json.loads(Path(downloaded.value.path()).read_text(encoding="utf-8"))
            self.assertEqual(len(output["teams"]), 3)
            self.assertNotIn("points", output["teams"][0]["members"][0])
            self.assertNotIn("rules_report", output)
            with page.expect_download() as downloaded:
                page.locator("#save-scenario").click()
            scenario_path = Path(tmp) / "scenario.json"
            downloaded.value.save_as(scenario_path)
            scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
            self.assertEqual(scenario["config"]["mentorship"], "hard")
            page.locator("#team-count").fill("4")
            expect(page.locator("#stale")).to_be_visible()
            page.locator("#scenario-file").set_input_files(scenario_path)
            expect(page.locator("#team-count")).to_have_value("3")
            page.locator("#toggle-paste").click()
            page.locator("#paste-input").fill("id\tname\tpoints\na\t<script>alert(1)</script>\t75\nb\tБорис\t25")
            page.locator("#import-text").click()
            expect(page.locator("#people tr")).to_have_count(2)
            page.locator("#team-count").fill("1")
            page.locator("#solve").click()
            expect(page.locator(".team")).to_have_count(1, timeout=30000)
            expect(page.locator(".team-members")).to_contain_text("<script>alert(1)</script>")
            # Two people in one team cannot satisfy a hard apart rule.
            page.locator("#add-rule").click()
            page.get_by_role("combobox", name="Тип правила", exact=True).select_option("apart")
            page.locator("#solve").click()
            expect(page.locator("#notice")).to_contain_text("INFEASIBLE", timeout=30000)
            expect(page.locator(".team")).to_have_count(1)  # Previous result is preserved.
            expect(page.locator("#stale")).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 844})
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
            self.assertEqual(errors, [])
            browser.close()


if __name__ == "__main__":
    unittest.main()
