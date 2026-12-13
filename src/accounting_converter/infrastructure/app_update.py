"""アプリ内の更新: 新しい版があるかを確かめ、押されたときだけインストーラーを取ってきて開く.

方針（Reo 2026-12-13、docs/operator/app_update.md）:
- 仕訳・会社設定・顧問先の情報は送らない（GitHub には通常の接続と同じく接続元の IP などは届く）。公開されている「最新版の案内」（latest.json）を読むだけ。仕訳・会社設定・顧問先名・版番号・
  PC の名前などは一切送らない（User-Agent も固定の文字列）
- 勝手に更新しない。利用者が「更新する」を押したときだけダウンロードし、インストーラーを開く
- 取ってきたインストーラーは、案内に書かれた大きさと SHA-256 が一致したときだけ開く。違えば消して止まる
- 取りに行く先は https の GitHub（このアプリのリポジトリのリリース）だけ。転送先も GitHub の配布用ホストだけ
- 設定・会社設定・顧問先の記憶は %LOCALAPPDATA%\\AccountingConverter にあり、インストーラーは触らない

ライセンスキー（後で）: 更新の前後でキーを確かめる処理を足せるよう、案内の解析（parse_feed）とダウンロードを分けてある。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

REPOSITORY = "lsya58/accounting-converter-mvp"
FEED_URL = f"https://github.com/{REPOSITORY}/releases/latest/download/latest.json"
INSTALLER_PATH_PREFIX = f"/{REPOSITORY}/releases/download/"
# github.com のダウンロードは、配布用のホストへ転送される。それ以外へは行かない
ALLOWED_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})
USER_AGENT = "ShiwakeConverter-UpdateCheck"   # 版番号・PC の情報は入れない
FEED_SCHEMA = "1"
FEED_PRODUCT = "ShiwakeConverter"
MAX_FEED_BYTES = 64 * 1024
MAX_INSTALLER_BYTES = 500 * 1024 * 1024
CHECK_TIMEOUT_SECONDS = 8
DOWNLOAD_TIMEOUT_SECONDS = 60
_VERSION = re.compile(r"^\d{1,4}(\.\d{1,4}){1,3}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(Exception):
    """更新を確かめられない・入れられない. message は事務所の人に見せる日本語."""


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    installer_url: str
    sha256: str
    size_bytes: int
    notes: tuple[str, ...] = ()
    published: str = ""

    @property
    def installer_name(self) -> str:
        return f"ShiwakeConverter-Setup-{self.version}.exe"


def parse_version(text: str) -> tuple[int, ...]:
    if not isinstance(text, str) or not _VERSION.match(text):
        raise ValueError(f"版番号の形が違います: {text!r}")
    parts = tuple(int(part) for part in text.split("."))
    return parts + (0,) * (4 - len(parts))


def is_newer(candidate: str, current: str) -> bool:
    return parse_version(candidate) > parse_version(current)


def _allowed_url(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme == "https" and parsed.hostname in ALLOWED_HOSTS and parsed.port in (None, 443) \
        and not parsed.username and not parsed.password


def parse_feed(data: bytes) -> UpdateInfo:
    """latest.json を確かめて読む. 少しでも想定と違えば UpdateError（その版は案内しない）."""
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise UpdateError("最新版の案内を読み取れませんでした。") from error
    if not isinstance(payload, dict) or payload.get("schema_version") != FEED_SCHEMA \
            or payload.get("product") != FEED_PRODUCT:
        raise UpdateError("最新版の案内の形が想定と違います。")
    version, url, sha256, size = (payload.get(key) for key in ("version", "installer_url", "sha256", "size_bytes"))
    try:
        parse_version(version)
    except ValueError as error:
        raise UpdateError("最新版の案内の版番号が読めません。") from error
    if not isinstance(url, str) or not _allowed_url(url) or urllib.parse.urlsplit(url).hostname != "github.com" \
            or not urllib.parse.urlsplit(url).path.startswith(INSTALLER_PATH_PREFIX) \
            or not urllib.parse.urlsplit(url).path.endswith(f"/ShiwakeConverter-Setup-{version}.exe"):
        raise UpdateError("最新版の案内のダウンロード先が、このアプリの配布場所ではありません。")
    if not isinstance(sha256, str) or not _SHA256.match(sha256):
        raise UpdateError("最新版の案内に、ファイルの指紋（SHA-256）がありません。")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_INSTALLER_BYTES:
        raise UpdateError("最新版の案内のファイルの大きさが想定外です。")
    notes = payload.get("notes", [])
    if not isinstance(notes, list) or not all(isinstance(note, str) for note in notes):
        notes = []
    published = payload.get("published", "")
    return UpdateInfo(
        version=version, installer_url=url, sha256=sha256, size_bytes=size,
        notes=tuple(note.strip()[:200] for note in notes[:10] if note.strip()),
        published=published[:40] if isinstance(published, str) else "",
    )


class _GitHubOnlyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib hook
        if not _allowed_url(newurl):
            raise UpdateError("更新の取得先が GitHub 以外へ転送されたので止めました。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener() -> urllib.request.OpenerDirector:
    # ProxyHandler は既定で入る（事務所のプロキシ設定に従う）。Cookie は使わない
    return urllib.request.build_opener(_GitHubOnlyRedirect())


Opener = Callable[[urllib.request.Request, float], object]


def _open(url: str, timeout: float, opener: Opener | None):
    if not _allowed_url(url):
        raise UpdateError("更新の取得先が GitHub ではありません。")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        if opener is not None:
            return opener(request, timeout)
        return _opener().open(request, timeout=timeout)
    except UpdateError:
        raise
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise UpdateError("公開されている版がまだありません。") from error
        raise UpdateError(f"更新の確認先が応答しませんでした（HTTP {error.code}）。") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise UpdateError("インターネットにつながらないため、更新を確かめられませんでした。") from error


def _read_limited(response, limit: int) -> bytes:
    data = response.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("最新版の案内が大きすぎます。")
    return data


def fetch_latest(opener: Opener | None = None) -> UpdateInfo:
    response = _open(FEED_URL, CHECK_TIMEOUT_SECONDS, opener)
    try:
        return parse_feed(_read_limited(response, MAX_FEED_BYTES))
    finally:
        close = getattr(response, "close", None)
        if close:
            close()


def check_for_update(current_version: str, opener: Opener | None = None) -> UpdateInfo | None:
    """新しい版があれば UpdateInfo、今が最新なら None. 確かめられなければ UpdateError."""
    latest = fetch_latest(opener)
    return latest if is_newer(latest.version, current_version) else None


def default_updates_dir() -> Path:
    from accounting_converter.infrastructure.conversion_profile_store import default_profile_store_dir

    return default_profile_store_dir().parent / "updates"


def download_installer(
    info: UpdateInfo,
    destination_dir: Path,
    progress: Callable[[int, int], None] | None = None,
    opener: Opener | None = None,
) -> Path:
    """インストーラーを取ってきて、大きさと SHA-256 が案内と同じときだけ返す. 違えば消して UpdateError."""
    destination_dir.mkdir(parents=True, exist_ok=True)
    target = destination_dir / info.installer_name
    partial = destination_dir / f"{info.installer_name}.part"
    if target.exists() and target.stat().st_size == info.size_bytes and _sha256(target) == info.sha256:
        return target                                     # 前に取ってきた分がそのまま使える
    digest = hashlib.sha256()
    received = 0
    response = _open(info.installer_url, DOWNLOAD_TIMEOUT_SECONDS, opener)
    try:
        with partial.open("wb") as output:
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                received += len(chunk)
                if received > info.size_bytes:
                    raise UpdateError("ダウンロードしたファイルが案内より大きいので、入れずに止めました。")
                digest.update(chunk)
                output.write(chunk)
                if progress:
                    progress(received, info.size_bytes)
        if received != info.size_bytes:
            raise UpdateError("ダウンロードが途中で切れました。もう一度「更新する」を押してください。")
        if digest.hexdigest() != info.sha256:
            raise UpdateError("ダウンロードしたファイルの指紋（SHA-256）が案内と違うので、入れずに止めました。")
        os.replace(partial, target)
    except OSError as error:
        raise UpdateError("ダウンロードしたファイルを保存できませんでした。") from error
    finally:
        close = getattr(response, "close", None)
        if close:
            close()
        if partial.exists():
            partial.unlink()
    remove_old_installers(destination_dir, keep=target.name)
    return target


def remove_old_installers(directory: Path, keep: str = "") -> None:
    """更新用フォルダの古いインストーラーだけを消す（このアプリの名前のファイルだけ）."""
    if not directory.is_dir():
        return
    for path in directory.glob("ShiwakeConverter-Setup-*.exe*"):
        if path.name != keep and path.is_file():
            try:
                path.unlink()
            except OSError:
                pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def can_self_update() -> bool:
    """インストーラーで入れた Windows の版だけが自分で更新できる（開発中の実行や ZIP 版はできない）."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return False
    installed = Path(local) / "Programs" / "ShiwakeConverter"
    try:
        return Path(sys.executable).resolve().parent == installed.resolve()
    except OSError:
        return False


def launch_installer(installer: Path, expected_sha256: str) -> None:
    """もう一度指紋を確かめてから、インストーラーを開く（アプリはこのあと自分で閉じる）."""
    if _sha256(installer) != expected_sha256:
        raise UpdateError("インストーラーの指紋（SHA-256）が変わっていたので、開かずに止めました。")
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    subprocess.Popen([str(installer), "/UPDATE"], close_fds=True, creationflags=flags)  # noqa: S603 - fixed path, verified
