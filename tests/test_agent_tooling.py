"""Tests for agent-friendly tooling: agent-check.py, gen-codebase-map.py, and CLI --json outputs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
ENV = dict(os.environ, PYTHONUTF8="1")


class AgentToolingTests(unittest.TestCase):
    def test_agent_check_json_passes_cleanly(self):
        proc = subprocess.run(
            [sys.executable, str(TOOLS / "agent-check.py"), "--json"],
            cwd=str(ROOT), env=ENV, capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"], data)
        names = {c["name"] for c in data["checks"]}
        self.assertTrue({"py_syntax", "ps_syntax", "line_endings", "engine_versions", "av_quiet_v1", "secret_leaks", "codebase_map"}.issubset(names))

    def test_codebase_map_is_up_to_date_and_json_works(self):
        proc = subprocess.run(
            [sys.executable, str(TOOLS / "gen-codebase-map.py"), "--check"],
            cwd=str(ROOT), env=ENV, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        proc_json = subprocess.run(
            [sys.executable, str(TOOLS / "gen-codebase-map.py"), "--json"],
            cwd=str(ROOT), env=ENV, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(proc_json.returncode, 0)
        payload = json.loads(proc_json.stdout)
        self.assertIn("URL_RULES_V1", payload["markers"])
        self.assertTrue(any(row["topic"].startswith("servers.dat") for row in payload["dualEngine"]))
        for row in payload["dualEngine"]:
            self.assertIn("(L", row["python"], row)
            if row["powershell"] != "-":
                self.assertIn("(L", row["powershell"], row)

    def test_bump_check_json_and_adoption_json(self):
        bump = subprocess.run(
            [sys.executable, str(TOOLS / "bump-updater-version.py"), "--check", "--json"],
            cwd=str(ROOT), env=ENV, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(bump.returncode, 0, bump.stdout + bump.stderr)
        bdata = json.loads(bump.stdout)
        self.assertTrue(bdata["ok"])
        self.assertEqual(bdata["count"], 8)

        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp) / "logs"
            logs.mkdir()
            (logs / "update-access-20261127.log").write_text(
                "2026-11-27T10:00:00\t200\tv1\tSCEX-updater/2.27.53 (python 3.12; win32)\n",
                encoding="utf-8",
            )
            pub = Path(tmp) / "pub"
            (pub / "_updater").mkdir(parents=True)
            (pub / "_updater" / "player-update-generic.py").write_text('UPDATER_VERSION = "2.27.53"\n', encoding="utf-8")
            (pub / "server-manifest.json").write_text('{"version": "2.27.117", "files": []}\n', encoding="utf-8")
            adopt = subprocess.run(
                [sys.executable, str(TOOLS / "update-adoption.py"), "--folder", str(logs), "--public", str(pub), "--json"],
                cwd=str(ROOT), env=ENV, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(adopt.returncode, 0, adopt.stdout + adopt.stderr)
            adata = json.loads(adopt.stdout)
            self.assertTrue(adata["ok"])
            self.assertEqual(adata["currentUpdaterVersion"], "2.27.53")
            self.assertEqual(adata["manifestVersion"], "2.27.117")
            self.assertEqual(adata["days"][0]["playerCount"], 1)


if __name__ == "__main__":
    unittest.main()
