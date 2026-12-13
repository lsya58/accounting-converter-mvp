"""アプリ内の更新（infrastructure/app_update.py）: 案内の検査・版の比較・ダウンロードの指紋照合. ネットにはつながない."""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import hashlib
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from accounting_converter.infrastructure import app_update as au

PAYLOAD = b"fake installer bytes " * 100
SHA = hashlib.sha256(PAYLOAD).hexdigest()
URL = "https://github.com/lsya58/accounting-converter-mvp/releases/download/v0.2.0/ShiwakeConverter-Setup-0.2.0.exe"


def feed(**overrides) -> dict:
    data = {
        "schema_version": "1", "product": "ShiwakeConverter", "version": "0.2.0",
        "installer_url": URL, "sha256": SHA, "size_bytes": len(PAYLOAD),
        "notes": ["MF→JDL の止まる理由を分かりやすくしました"], "published": "2026-12-13",
    }
    data.update(overrides)
    return data


def opener_for(responses: dict):
    """URL → bytes（または例外）を返す偽の取得. 送られた要求を記録する."""
    sent = []

    def _open(request, timeout):
        sent.append(request)
        value = responses[request.full_url]
        if isinstance(value, Exception):
            raise value
        return io.BytesIO(value)

    _open.sent = sent
    return _open


class VersionTest(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(au.is_newer("0.2.0", "0.1.0"))
        self.assertTrue(au.is_newer("0.10.0", "0.9.9"))
        self.assertTrue(au.is_newer("1.0.1", "1.0"))
        self.assertFalse(au.is_newer("0.1.0", "0.1.0"))
        self.assertFalse(au.is_newer("0.1.0", "0.2.0"))

    def test_bad_version(self):
        for text in ("", "1", "v1.0", "1.0-beta", "1..0", None):
            with self.subTest(text=text), self.assertRaises(ValueError):
                au.parse_version(text)


class FeedTest(unittest.TestCase):
    def parse(self, **overrides):
        return au.parse_feed(json.dumps(feed(**overrides)).encode("utf-8"))

    def test_good_feed(self):
        info = self.parse()
        self.assertEqual(info.version, "0.2.0")
        self.assertEqual(info.sha256, SHA)
        self.assertEqual(info.installer_name, "ShiwakeConverter-Setup-0.2.0.exe")
        self.assertEqual(info.notes, ("MF→JDL の止まる理由を分かりやすくしました",))

    def test_rejects_other_places_and_shapes(self):
        bad = [
            {"installer_url": URL.replace("https://", "http://")},
            {"installer_url": URL.replace("github.com", "evil.example.com")},
            {"installer_url": "https://github.com/someone/else/releases/download/v0.2.0/ShiwakeConverter-Setup-0.2.0.exe"},
            {"installer_url": URL.replace("Setup-0.2.0", "Setup-0.3.0")},        # 版と名前が合わない
            {"installer_url": "https://user:pw@github.com/lsya58/accounting-converter-mvp/releases/download/v/ShiwakeConverter-Setup-0.2.0.exe"},
            {"sha256": "abc"}, {"sha256": SHA.upper()},
            {"size_bytes": 0}, {"size_bytes": True}, {"size_bytes": au.MAX_INSTALLER_BYTES + 1}, {"size_bytes": "10"},
            {"version": "latest"}, {"product": "Other"}, {"schema_version": "2"},
        ]
        for overrides in bad:
            with self.subTest(overrides=overrides), self.assertRaises(au.UpdateError):
                self.parse(**overrides)

    def test_not_json(self):
        with self.assertRaises(au.UpdateError):
            au.parse_feed(b"<html>")

    def test_odd_notes_are_dropped_not_fatal(self):
        self.assertEqual(self.parse(notes="text").notes, ())
        self.assertEqual(len(self.parse(notes=["x" * 500] * 20).notes), 10)
        self.assertEqual(len(self.parse(notes=["x" * 500]).notes[0]), 200)


class CheckTest(unittest.TestCase):
    def test_newer_older_and_nothing_sent(self):
        opener = opener_for({au.FEED_URL: json.dumps(feed()).encode()})
        self.assertEqual(au.check_for_update("0.1.0", opener).version, "0.2.0")
        self.assertIsNone(au.check_for_update("0.2.0", opener))
        for request in opener.sent:
            self.assertEqual(request.get_method(), "GET")
            self.assertIsNone(request.data)                                # 何も送らない
            self.assertEqual(request.get_header("User-agent"), au.USER_AGENT)  # 版番号・PC の情報は入れない
            self.assertNotIn("0.1.0", request.full_url)

    def test_offline_and_missing_release_are_plain_messages(self):
        offline = opener_for({au.FEED_URL: urllib.error.URLError("no network")})
        with self.assertRaisesRegex(au.UpdateError, "インターネットにつながらない"):
            au.check_for_update("0.1.0", offline)
        missing = opener_for({au.FEED_URL: urllib.error.HTTPError(au.FEED_URL, 404, "nf", {}, None)})
        with self.assertRaisesRegex(au.UpdateError, "まだありません"):
            au.check_for_update("0.1.0", missing)

    def test_feed_too_large(self):
        opener = opener_for({au.FEED_URL: b" " * (au.MAX_FEED_BYTES + 1)})
        with self.assertRaises(au.UpdateError):
            au.check_for_update("0.1.0", opener)

    def test_redirect_only_to_github_hosts(self):
        handler = au._GitHubOnlyRedirect()
        with self.assertRaises(au.UpdateError):
            handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example.com/x.exe")
        with self.assertRaises(au.UpdateError):
            handler.redirect_request(None, None, 302, "Found", {}, "http://objects.githubusercontent.com/x")


class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name) / "updates"
        self.info = au.parse_feed(json.dumps(feed()).encode())

    def tearDown(self):
        self.temp.cleanup()

    def test_good_download_is_kept_and_old_ones_removed(self):
        self.directory.mkdir()
        (self.directory / "ShiwakeConverter-Setup-0.1.5.exe").write_bytes(b"old")
        (self.directory / "keep-me.txt").write_text("not ours")
        seen = []
        path = au.download_installer(self.info, self.directory, lambda r, t: seen.append((r, t)),
                                     opener_for({URL: PAYLOAD}))
        self.assertEqual(path.read_bytes(), PAYLOAD)
        self.assertEqual(seen[-1], (len(PAYLOAD), len(PAYLOAD)))
        self.assertEqual(sorted(p.name for p in self.directory.iterdir()),
                         ["ShiwakeConverter-Setup-0.2.0.exe", "keep-me.txt"])

    def test_wrong_hash_short_or_long_is_refused_and_deleted(self):
        for body, message in ((b"x" * len(PAYLOAD), "指紋"), (PAYLOAD[:-5], "途中で切れ"), (PAYLOAD + b"!", "大きい")):
            with self.subTest(message=message):
                with self.assertRaisesRegex(au.UpdateError, message):
                    au.download_installer(self.info, self.directory, None, opener_for({URL: body}))
                self.assertEqual(list(self.directory.iterdir()), [])   # 途中のファイルも残さない

    def test_existing_good_file_is_reused(self):
        self.directory.mkdir()
        (self.directory / self.info.installer_name).write_bytes(PAYLOAD)
        path = au.download_installer(self.info, self.directory, None, opener_for({}))   # 取りに行かない
        self.assertEqual(path.read_bytes(), PAYLOAD)

    def test_launch_rechecks_the_hash(self):
        self.directory.mkdir()
        installer = self.directory / self.info.installer_name
        installer.write_bytes(b"tampered")
        with self.assertRaisesRegex(au.UpdateError, "指紋"):
            au.launch_installer(installer, SHA)

    def test_can_self_update_is_false_outside_the_installed_windows_app(self):
        self.assertFalse(au.can_self_update())


class FeedScriptTest(unittest.TestCase):
    """scripts/make_update_feed.py: 作った案内を、アプリの parse_feed がそのまま読める."""

    def test_feed_from_a_fake_installer(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("make_update_feed", Path("scripts/make_update_feed.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            installer = root / "ShiwakeConverter-Setup-0.2.0.exe"
            installer.write_bytes(PAYLOAD)
            notes = root / "0.2.0.md"
            notes.write_text("# 0.2.0\n\n- 更新できるようになりました\n説明の行は出さない\n", encoding="utf-8")
            output = root / "latest.json"
            module.main(["--installer", str(installer), "--version", "0.2.0", "--notes", str(notes),
                         "--output", str(output)])
            info = au.parse_feed(output.read_bytes())
            self.assertEqual((info.version, info.sha256, info.size_bytes), ("0.2.0", SHA, len(PAYLOAD)))
            self.assertEqual(info.notes, ("更新できるようになりました",))
            self.assertEqual(info.installer_url, URL)
            with self.assertRaises(SystemExit):
                module.main(["--installer", str(installer), "--version", "0.3.0", "--notes", str(notes),
                             "--output", str(output)])

    def test_every_release_note_file_is_readable(self):
        import accounting_converter

        self.assertTrue(Path(f"docs/release_notes/{accounting_converter.__version__}.md").is_file(),
                        "今の版の docs/release_notes/<版>.md がありません")

    def test_pyproject_version_matches(self):
        import accounting_converter

        text = Path("pyproject.toml").read_text(encoding="utf-8")
        self.assertIn(f'version = "{accounting_converter.__version__}"', text)


if __name__ == "__main__":
    unittest.main()
