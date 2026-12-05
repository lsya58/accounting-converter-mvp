# PC-3 JDL: 共通Probe と freee→JDL の実機確認（2026-12-05、手順と記録）

[網羅表](../../../docs/development/evidence_coverage_matrix_20261205.md) §6 の PC-3。JDL のエビデンス用会社 **0002「エビデンス用テスト01」**（法人、R8/4/1〜R9/3/31、原則・一括比例・税抜・切捨て）だけで行う。すべて架空データ。

## 守ること

- **顧問先の会社は開かない・読まない・画面を撮らない。** JDL が 0002（またはテスト事務所）以外の会社で開いたら、何も見ずに止めて Reo に切り替えを頼む。
- 取込の前に 0002 を退避する（データ管理・選択 → 退避・復元・削除 → 退避）。
- Git に入れるのは 0002 の架空データだけ。`data/private/` は入れない。

## kit/（クラウドで作ったもの）

| ファイル | 内容 |
|---|---|
| `freee_source_synthetic.csv` | 架空の freee 新CSV（税抜経理、3仕訳: 売上10%・仕入10%・仕入10% 端数）。PR #20 のテストと同じ形 |
| `freee_to_jdl_sheet.csv` | 科目対応（合成現金→1111、合成売上→6111、合成仕入→7311） |
| `freee_to_jdl_import.csv` | PR #20 の書き出し器（`--probe-unverified-target`、一括比例配分・切捨て）の出力。CP932、SHA-256 `71b8b7b8100e2529913fcc4380b26e1a4741aeb5340d20135f86290e4fec9a97` |
| `jdl_accounts_0002.template.json` | 共通Probe 用の科目コード表。空欄 5 つは 0002 の科目設定で確かめて埋める |

## 手順（PC）

1. JDL を起動し、開いた会社が 0002 であることを確かめる（違えば止める）。0002 を退避する。
2. 0002 の科目コードを確かめる: 現金 1111・普通預金 1121・売掛金 1551・買掛金 3141・売上高 6111・消耗品費 7311・会議費 7312 が合っているか、支払手数料・租税公課・受取利息・支払利息・雑収入のコード。結果を `jdl_accounts_0002.json` に書く。
3. 共通Probe を作る:
   `python -m accounting_converter.tools.evidence_coverage_probes write --vendor jdl --jdl-accounts tests/evidence/coverage_jdl_pc3/jdl_accounts_0002.json --base-date 2026-12-14 --fy-start 2026-04-01 --fy-end 2027-03-31 --first-voucher 9801 --out <作業フォルダ>`
4. データ管理・選択 → 仕訳データ CSV 受入 で、まず `freee_to_jdl_import.csv`、次に共通Probe の `jdl_import_cp932.csv` を取り込む。エラー・警告・取り込まれた件数を画面の文言どおり記録する。
5. 2026-11-21 と、共通Probe の日付の範囲（2026-03-31〜2027-03-31 のうち仕訳がある日）の仕訳を30列CSVで書き出す。ほかの仕訳が混ざらないよう、日付で絞る。
6. 書き出したファイル（0002 の架空データだけ）をこのフォルダに置き、SHA-256 を記録する。

## 結果

（PC での確認後に記入）
