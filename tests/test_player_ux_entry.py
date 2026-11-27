"""Regression tests for player-facing entrypoint UX upgrades (Chinese prompts, archive-temp guard)."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"


class PlayerEntryUxTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows BAT entrypoints only")
    def test_client_entry_blocks_archive_temp_and_shows_chinese_guidance(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            # 1. Archive temp folder simulation
            rar_dir = tmp / "Temp" / "Rar$DIa0.123"
            rar_dir.mkdir(parents=True)
            entry = rar_dir / "更新mod-Windows端.bat"
            shutil.copyfile(TOOLS / "portable-client-entry.bat", entry)
            env = dict(os.environ, PORTABLE_ENTRY_NO_PAUSE="1")
            env.pop("PORTABLE_INSTANCE_DIR", None)
            proc = subprocess.run(["cmd.exe", "/d", "/c", str(entry)], cwd=str(rar_dir), env=env,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("压缩包", proc.stdout + proc.stderr)
            self.assertIn("全部解压", proc.stdout + proc.stderr)

            # 2. Normal empty folder -> Chinese not-found guidance
            empty = tmp / "empty"
            empty.mkdir()
            entry2 = empty / "更新mod-Windows端.bat"
            shutil.copyfile(TOOLS / "portable-client-entry.bat", entry2)
            proc2 = subprocess.run(["cmd.exe", "/d", "/c", str(entry2)], cwd=str(empty), env=env,
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            self.assertNotEqual(proc2.returncode, 0)
            self.assertIn("未找到可更新的客户端实例", proc2.stdout + proc2.stderr)

    @unittest.skipUnless(os.name == "nt", "Windows BAT entrypoints only")
    def test_windows_sync_blocks_archive_temp_directory(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            z7_dir = Path(tmp_str) / "Temp" / "7zO1234"
            z7_dir.mkdir(parents=True)
            bat = z7_dir / "Windows-sync.bat"
            shutil.copyfile(TOOLS / "portable-windows-sync.bat", bat)
            env = dict(os.environ, PORTABLE_ENTRY_NO_PAUSE="1", PORTABLE_SYNC_ONLY="1")
            proc = subprocess.run(["cmd.exe", "/d", "/c", str(bat)], cwd=str(z7_dir), env=env,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            self.assertEqual(proc.returncode, 9, proc.stdout + proc.stderr)
            self.assertIn("全部解压", proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
