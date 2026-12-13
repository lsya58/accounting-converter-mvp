# インストーラー（無料・管理者権限なし）

作成 2026-12-07（製品化）。導入支援の配布の案（[pilot_ux_and_distribution_review.md](pilot_ux_and_distribution_review.md) の B 案「無料のインストーラー、署名なし」）を形にしたものです。お金はかかりません。署名（C 案）は Reo さんの判断で、ここには含めません。

## 何を使うか: NSIS（Inno Setup ではなく）

- **NSIS**（https://nsis.sourceforge.io/）: zlib/libpng ライセンス。商用でも無料で、条件はありません。Linux でも `makensis` で同じ台本をコンパイルできるので、クラウドのテストで台本が壊れていないかを毎回確かめられます（`tests/test_installer_script.py`）。
- Inno Setup は、作者が「商用の利用者（年間売上 5,000 米ドル超の営利団体・個人）にはライセンスの購入をお願いする」としています（https://jrsoftware.org/ishelp/topic_purchase.htm 、https://jrsoftware.org/isorder.php 。法的な強制ではなく「お願い」）。販売を始めるとお金の判断になるので、使っていません。

## 入れ方（事務所の PC）

- `ShiwakeConverter-Setup-<版>.exe` を開いて「次へ」→「インストール」→「完了」。**管理者の権限は要りません**（そのアカウントの `%LOCALAPPDATA%\Programs\ShiwakeConverter` に入ります）。
- デスクトップとスタートメニューに「仕訳コンバーター」ができます。
- 新しい版は、同じように上から入れるだけです。前の版の部品は消してから入れます。0.2.0 からは、アプリの「更新する」でも入れ替えられます（[app_update.md](app_update.md)）。
- **設定・会社設定・顧問先の記憶・作業の記録（`%LOCALAPPDATA%\AccountingConverter`）は、入れ直しても、アンインストールしても消えません。**
- アンインストール: Windows の「設定 → アプリ」から「仕訳コンバーター」、またはスタートメニューの「仕訳コンバーター をアンインストール」。入れたフォルダだけを消します。
- **変換したファイルの保存先に、入れたフォルダ（`%LOCALAPPDATA%\Programs\ShiwakeConverter`）を選ばないでください。** アンインストールや入れ直しで一緒に消えます。保存はいつもどおり「ドキュメント」などに。

署名していないので、**インターネットからダウンロードして開くと** Windows の「PC が保護されました」が出ます（「詳細情報」→「実行」で進めます）。USB で渡したファイルは、通常この警告は出ません。パイロット1号はこれまでどおり ZIP を USB で手渡しし、このインストーラーは2〜3件目の事務所の前から使います（2026-12-07 の会議の結論）。

## 作り方（Reo さんの PC。所要 約5分）

2026-12-13 から、配る版は GitHub が自動で作ります（[app_update.md](app_update.md) の「新しい版を出す手順」）。下の手順は、手元で試しに作るとき用です。

1. NSIS を用意する（初回だけ、無料）。管理者権限の要らない ZIP 版がおすすめです: https://nsis.sourceforge.io/Download の「zip」を好きなフォルダ（例 `C:\Tools\nsis`）に展開し、3 で `-MakeNsis C:\Tools\nsis\makensis.exe` を付けます。インストーラー版を入れた場合は付けなくても見つけます。
2. いつもどおり `scripts\build_windows.ps1` → `scripts\verify_trial_package.ps1`。
3. `scripts\build_installer.ps1` を実行（Windows PowerShell 5.1 でも動きます）。`dist\ShiwakeConverter-Setup-<版>.exe` と SHA-256 が出ます（既にあれば上書きせずに止まります）。
4. 出来たファイルを Defender で検査。

## 入れて確かめる表（配る前に1回。架空データだけ）

**Reo さんの PC で試すときは、本物の設定に触れないように2つとも別の場所へ向けてください。** `LOCALAPPDATA` を変えても、利用条件の同意・画面の設定は `HKCU\Software\AccountingConverter`（レジストリ）に残ります。PowerShell で `$env:LOCALAPPDATA="C:\ShiwakeTest\appdata"` と `$env:ACCOUNTING_CONVERTER_SETTINGS_FILE="C:\ShiwakeTest\settings.ini"` を設定してから、そのウィンドウでアプリを起動します（後者があると、レジストリの代わりにその INI ファイルを使います）。お父様の事務所の PC では設定不要です。

| # | 確かめること | 結果 |
|---|---|---|
| 1 | 管理者の確認（UAC）が出ずに入る | |
| 2 | デスクトップとスタートメニューに「仕訳コンバーター」ができ、開ける | |
| 3 | ホームの「サンプルで最後まで試す（架空データ・MF→JDL）」が最後まで動く | |
| 4 | 「診断情報をコピー」の Build identifier が、作った版と同じ | |
| 5 | もう一度同じインストーラーを入れても、会社設定・顧問先の記憶が残っている | |
| 6 | アンインストールで、デスクトップ・スタートメニュー・`%LOCALAPPDATA%\Programs\ShiwakeConverter` が消え、`%LOCALAPPDATA%\AccountingConverter` は残る | |
| 7 | 「設定 → アプリ」に「仕訳コンバーター」と版・発行元・サイズが出る（入れている間） | |

2026-12-07 に Windows の実機（develop 3ba1711、PowerShell 5.1、NSIS 3.13 ZIP 版）で7項目とも OK でした（UAC なし、設定は入れ直し・アンインストール後も残る）。発行元とサイズはその後に足したので、次に作ったときに7で確かめてください。

確かめるときの注意:

- インストーラーは**エクスプローラーからダブルクリックして**起動してください。Claude アプリの中の PowerShell などから起動すると、登録情報が別の場所に入り（仮想化）、「設定 → アプリ」に出ません。
- デスクトップを OneDrive に置いている PC では、デスクトップのショートカットは OneDrive のデスクトップにできます（正常です）。
- 完了画面の「仕訳コンバーターを開く」は、最初からチェックが付いています（入れてすぐ開けるように）。
