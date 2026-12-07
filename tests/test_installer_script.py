"""インストーラーの台本（NSIS）: 管理者権限なし・入れる場所は固定・設定のフォルダは消さない。

makensis があれば（クラウド: apt の nsis、Windows: NSIS）、架空の dist で実際にコンパイルする。
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path("installer/accounting_converter.nsi")


class InstallerScriptTest(unittest.TestCase):
    def test_policy_is_in_the_script(self):
        text = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertIn("RequestExecutionLevel user", text)                 # 管理者の権限を求めない
        self.assertIn('InstallDir "$LOCALAPPDATA\\Programs\\${APP_DIR_NAME}"', text)
        self.assertNotIn("MUI_PAGE_DIRECTORY", text)                      # 入れる場所は選ばせない（消す範囲を固定）
        self.assertNotIn("$LOCALAPPDATA\\AccountingConverter", text.split("Section \"Uninstall\"")[1])  # 設定は消さない
        self.assertTrue(SCRIPT.read_bytes().startswith(b"\xef\xbb\xbf"))  # UTF-8 の BOM（日本語の Windows でも文字化けしない）
        self.assertIn("HKCU", text)
        self.assertNotIn("HKLM", text)

    @unittest.skipUnless(shutil.which("makensis"), "makensis (NSIS) is not installed")
    def test_powershell_scripts_with_japanese_have_a_bom(self):
        """Windows PowerShell 5.1 は BOM のない UTF-8 を Shift_JIS として読み、日本語で構文エラーになる（実機 2026-12-07）."""
        from pathlib import Path

        for script in sorted(Path("scripts").glob("*.ps1")):
            data = script.read_bytes()
            if any(byte > 0x7F for byte in data):
                with self.subTest(script=script.name):
                    self.assertTrue(data.startswith(b"\xef\xbb\xbf"), f"{script.name} に BOM がありません")

    def test_script_compiles_with_a_fake_dist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "dist" / "AccountingConverter" / "_internal").mkdir(parents=True)
            (root / "dist" / "AccountingConverter" / "AccountingConverter.exe").write_bytes(b"fake")
            (root / "dist" / "AccountingConverter" / "_internal" / "part.dll").write_bytes(b"fake")
            (root / "installer").mkdir()
            shutil.copyfile(SCRIPT, root / "installer" / SCRIPT.name)
            done = subprocess.run(["makensis", "-V2", "-WX", "-DVERSION=0.1.0", SCRIPT.name],
                                  cwd=root / "installer", capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertTrue((root / "dist" / "ShiwakeConverter-Setup-0.1.0.exe").exists())


if __name__ == "__main__":
    unittest.main()
