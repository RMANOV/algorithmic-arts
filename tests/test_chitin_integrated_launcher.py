import subprocess
import unittest
from pathlib import Path


class IntegratedLauncherTests(unittest.TestCase):
    def test_windows_launcher_starts_integrated_mode_from_other_directory(self):
        root = Path(__file__).resolve().parents[1]
        launcher = root / "CHITIN" / "START_LOCAL_INTEGRATED_EXPERIMENT.cmd"
        self.assertTrue(launcher.is_file(), "integrated Windows launcher is missing")
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", str(launcher), "--steps", "2"],
            cwd=Path.home() / "Downloads",
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)
        self.assertIn("tick 2", result.stdout)
        self.assertIn("ooda_evaluations", result.stdout)
        self.assertIn("changed_imperial_action", result.stdout)

    def test_windows_launcher_reports_invalid_configuration(self):
        root = Path(__file__).resolve().parents[1]
        launcher = root / "CHITIN" / "START_LOCAL_INTEGRATED_EXPERIMENT.cmd"
        result = subprocess.run(
            [
                "cmd.exe",
                "/d",
                "/c",
                str(launcher),
                "--steps",
                "1",
                "--ooda-faction",
                "0",
            ],
            cwd=Path.home() / "Downloads",
            capture_output=True,
            text=True,
            input="",
            timeout=30,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must be distinct", result.stderr)


if __name__ == "__main__":
    unittest.main()
