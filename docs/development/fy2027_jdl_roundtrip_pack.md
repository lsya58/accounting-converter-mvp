# FY2027-05 JDL翌期 往復パック（MF 104仕訳）

作成: 2026-12-05。対象: [Current Evidence Status](current_evidence_status.md) の「Remaining critical path」（MF→JDL 482件のうち FY2027-05 の104仕訳）。件数・状態の正本は Current Evidence Status。この文書は手順だけを持ちます。

**Humanの作業は「バックアップ → 翌期を開く → 1ファイル取込 → 期全体を再Export → はい／いいえを記入」だけです。** ファイルの確認、比較、合否判定、Evidence文書の更新はコマンドが行います（Human・AIどちらが実行してもよい）。

- 変換エンジン・会社設定・registry・会計判断は一切変更しません。FAILは結果をそのまま残し、許容・書き換え・再試行はしません。
- 顧客の値は `data/private/` の作業フォルダにだけ置きます（Git追跡しない）。

## 0. 前提（すでに済んでいること・やり直さないこと）

- FY2026-05（378仕訳）の実機往復は 0878 で VERIFIED。**再実施しない**（[JDL実機検証履歴](jdl_real_evidence_log.md)）。
- FY2027-05 の正式CSV `data/private/mf_482_formal_output/mf_formal_jdl_FY2027-05.csv` は生成・静的検証済み（SHA-256 `090f3633…`、104仕訳・160行、2026-06-01〜2026-10-30、借方=貸方=4,053,397）。作り直さない。
- 対象JDL: JDL IBEX 出納帳35.5、FY2026-05 と同じ会社（0878 の会社、令和8年5月期）の**翌期（令和9年5月期: 2026-06-01〜2027-05-31）**。

## 1. 準備コマンド（AI可）

Windows（リポジトリのフォルダで、PowerShell）:

```powershell
$env:PYTHONPATH = "src"
python -m accounting_converter.tools.mf_fy2027_roundtrip_pack prepare --work data/private/fy2027_roundtrip_pack
```

- 正式CSVのSHA-256・仕訳数・行数・日付・借方貸方合計を確認し、一致したときだけ作業フォルダを作ります。
- 作業フォルダの中身: `01_JDL取込用_mf_formal_jdl_FY2027-05.csv`（正式CSVのバイトコピー）、`record.json`（記入欄）、`チェックリスト.md`。
- 既にファイルがあるフォルダには書きません（上書きしない）。

### 正式CSVが見つからないとき

既定の場所（`data/private/mf_482_formal_output/`）は、そのPCのこのクローンに無いことがあります（`data/private/` はGitで共有されない）。

1. PC内を探す（ファイル名だけを表示）:

   ```powershell
   Get-ChildItem -Path $env:USERPROFILE -Recurse -Filter "mf_formal_jdl_FY2027-05.csv" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName; (Get-FileHash $_.FullName).Hash }
   ```

   ハッシュが `090F3633…` で始まるものを `--candidate "<そのパス>"` で prepare に渡す。

2. 無ければ作り直す。元のMF CSV（`仕訳帳_20261009_1130.csv`）を同じように探し、会社設定は**コピー**を使う（本物のAppDataは書き換えない）:

   ```powershell
   New-Item -ItemType Directory -Force data\private\store_copy | Out-Null
   Copy-Item -Recurse "$env:LOCALAPPDATA\AccountingConverter\profiles","$env:LOCALAPPDATA\AccountingConverter\companies" data\private\store_copy
   Get-ChildItem data\private\store_copy\companies -Directory | Select-Object Name
   python -m accounting_converter.tools.mf_formal_output_by_period --source "<仕訳帳_20261009_1130.csv のパス>" --company-store data\private\store_copy --company-id <MF会社のフォルダ名> --output-dir data\private\mf_482_formal_output_regen
   ```

   その後 `--candidate data\private\mf_482_formal_output_regen\mf_formal_jdl_FY2027-05.csv` で prepare。会社設定が当時から変わっていればハッシュが一致せず prepare が止まる（その場合はAIに相談）。

## 2. JDLでの作業（Humanだけ）

| # | 作業 | チェックポイント（record.json） | 止める条件 |
|---|---|---|---|
| 1 | JDLのバックアップを取る | `backup_taken` | — |
| 2 | 翌期（2026-06-01〜2027-05-31）の仕訳を入力できる状態にする。**使った操作名を画面の表記のまま** `how_next_period_was_opened` に書く（例を推測で書かない） | `next_period_open` | 翌期を開く操作が分からない、または元に戻せない操作だけが表示される → 実行せず、画面の写真を残してAIに相談 |
| 3 | 翌期に仕訳が1件もないことを確認する（期全体を書き出して0件、または画面で0件） | `no_journals_before_import` | 1件でもある → 削除せず止める |
| 4 | 科目・補助が前期と同じか確認する（下の「科目一覧の確認」） | `master_same_as_fy2026` | 差分がある → その内容を `notes` に書き、AIに相談 |
| 5 | `01_JDL取込用_…csv` を取り込む。完了画面の表示をそのまま `import_screen_message` に書く | `import_success` | エラー → 取込をやり直さず、エラー表示・ログを保存してAIに渡す |
| 6 | **2026-06-01〜2027-05-31（期全体）** を再Exportし、作業フォルダに保存。JDLが付けたファイル名を `reexport_file_name` に書く | `reexport_whole_fiscal_year` | — |
| 7 | `jdl_company_code`、`jdl_period_label`（画面の表記）、`operation_date`（YYYY-MM-DD）を書き、checkpoints を `true` / `false` で埋める | — | — |

期全体を再Exportするのは、取込前に他の仕訳がなかったこと（clean target）も同時に確かめるためです。余分な仕訳が1件でもあれば verify は EXTRA で FAIL になります。

### 科目一覧の確認（手順4）

JDLで前期（令和8年5月期）と翌期の科目一覧をPDFで出せる場合（AI可）:

```powershell
python -m accounting_converter.tools.mf_fy2027_roundtrip_pack master-check --old-pdf <前期の科目一覧.pdf> --new-pdf <翌期の科目一覧.pdf> --work data/private/fy2027_roundtrip_pack
```

`difference_total` が 0 なら `master_same_as_fy2026` を true にしてよい。0でなければ、差分が104仕訳の科目・補助に関係しないことをHumanが確認し、その内容を `notes` に書く（verify は notes が空だと PASS にしない）。PDFが出せない場合は画面で確認し、確認した方法を `notes` に書く。

## 3. 判定コマンド（AI可、これ1つ）

```powershell
python -m accounting_converter.tools.mf_fy2027_roundtrip_pack verify --work data/private/fy2027_roundtrip_pack --reexport "data/private/fy2027_roundtrip_pack/<再Exportしたファイル>"
```

| 結果 | 意味 | 次 |
|---|---|---|
| `PASS`（終了コード0） | strict比較PASS（104/104・160/160・missing 0・extra 0・unexpected 0・silent loss 0・再Exportの借方=貸方=4,053,397）かつ checkpoints がすべて true | 同じコマンドに `--apply-docs` を付けて実行 |
| `PASS_RECORD_INCOMPLETE`（3） | 比較はPASS、record.json が未記入 | `record_problems` の項目を埋めて再実行（JDL再操作は不要） |
| `FAIL`（1） | 比較・件数・合計のどれかが不一致 | 何も書き換えない。`verify_result.json` をAIに渡す |
| エラー（2） | 準備不足・作業フォルダの位置など | 表示のとおり |

`--apply-docs` は PASS のときだけ、次の3か所を書きます（それ以外は書かない。2回目は拒否）:

- `tests/evidence/e2e/mf_482_full_roundtrip/README.md` の FY2027-05 節（`EVID-MF-JDL-35-5-REAL-482-FY2027-05-FULL-ROUNDTRIP-001`）と Full 482 節
- `docs/development/jdl_real_evidence_log.md`（0878 の行の直後に1行）
- `docs/development/current_evidence_status.md` の Canonical current state 2行（FY2027-05 VERIFIED、`FULL 482 REAL E2E COMPLETE`）と最終更新

書いた後の残り（手作業、AI可）: `application/mf_roundtrip_review.py` の `RECORDED_ROUNDTRIPS` に画面表示用の記録を足す、AGENTS.md・workflow の「唯一のcritical path」の文言を見直す。commit はHumanの依頼で。

画面で確かめたい場合は、JDL往復照合GUI Phase 2（MF、パイロット有効時）でも同じ比較ができます（任意。判定は同じ `mf_full_e2e_compare`）。

## 4. 同じ機会に済ませられる小項目（任意・本体の後）

**本体（手順2〜3）の verify が終わるまで、翌期の会社に他の仕訳を入れないでください。** 以下はどれも会社A（弥生 Buddies）の話で、MF本体とは別の会社・別のEvidenceです。

| 項目 | JDL操作 | 内容 |
|---|---|---|
| 70%経過措置（2026-10-01〜） | (a) 画面を見るだけ（保存しない）／(b) 会社Aの検証用複製で手入力・自己Export | 下の「70%経過措置」 |
| 中間決算（仕訳3605） | 会社Aの検証用複製で画面調査と手入力2件 | 既存の手順書どおり（下） |
| 税額0円（伝票1240） | **不要** | 税理士の判断待ち（下） |

### 70%経過措置

現状: 80%は「仕　入／10%免80」で観測済み。70%はJDLの税区も弥生のCSV表記も未確認で、70%の行は `HUMAN:TRANSITIONAL_CREDIT_PERIOD` で止まる（推測で「10%免70」と書かない）。

- (a) **画面を見るだけ（翌期を開いたついで）**: 振替伝票入力で課区「仕入」の税区の選択肢に70%の項目があるかを見て、表記をそのまま写真かメモで残す。**保存せずに閉じる**（MFの翌期に仕訳を残さない）。選択肢がなければ「35.5 に70%の税区なし」を記録。
- (b) (a) で選択肢があった場合だけ: 会社Aの検証用複製（バックアップから作成）で 2026-10-01 以降を入力できる状態にし、2件を手入力 → その範囲を自己Export:
  - `T70-OBS`: 2026-10-01、課税仕入10%・70%経過措置（金額は任意の整数、例 11,000）
  - `T80-CTL`: 2026-09-30、同じ金額で80%経過措置（対照）
  - 判定（AI可）: `python -m accounting_converter.tools.jdl_rate70_observation judge --export <自己Export>` → `RATE70_LITERAL_OBSERVED` なら表記の候補が取れた（観測のみ。取込往復と税理士確認は別）。

### 中間決算（仕訳3605）

既存の手順（2026-11-08 作成）をそのまま使う。新しいProbeは作らない。会社Aの今期（2026-01-31）の話なので翌期環境は不要。

```powershell
python -m accounting_converter.tools.yayoi_interim_closing_probe sheet --interim-day 20260131 --year-end-day 20260731 --output-dir data/private/yayoi_buddies/interim_closing_probe_20261108
```

手順書 `JDL操作手順_中間決算_20260131.md` に沿って画面調査と手入力2件・自己Export2回（決算整理を含む／含まない）→ `judge-export`。手順書がすでにあればsheetは再実行しない。

### 税額0円（伝票1240）

JDL操作は不要。2026-11-11 の実機で、端数のある売上10%に書いた税額0が再Exportで1になった（[記録](ready_only_windows_trial.md)）。CSVで0を保てる見込みは低く、安全のためのProbeは不要（BLOCKで足りる）。税理士に次のどちらかを決めてもらう:

1. JDLが計算した1円を受け入れる（変換は書き換えない。承認の記録方法は別途）
2. この1件はJDLで手入力する（変換対象から外したまま）

## 5. Remote Control で AI が実行する場合

AIができるのは `prepare` / `master-check` / `verify` / `--apply-docs` と record.json の機械的な確認まで。JDLの画面操作（翌期を開く・取込・再Export）と checkpoints の true / false は、Humanが画面で確かめた事実だけを書く（AIが推測で true にしない）。
