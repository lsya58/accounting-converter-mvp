# 弥生 → freee 変換の使い方（試行版）

弥生の「仕訳日記帳」（汎用形式）を、freee の「仕訳の一括インポート（汎用）」で取り込める CSV にします。
元ファイルは読むだけで変更しません。1件でも止まった仕訳があればファイルを作りません（一部だけの取込を防ぐため）。

## 準備

- 弥生: 仕訳日記帳を **汎用形式** で出力（期間全体・決算仕訳を含む）
- freee の勘定科目名を1行に1つ書いたテキスト（例: `freee科目一覧.txt`）

## 手順

1. 科目対応の確認シートを作る

   ```
   python -m accounting_converter.tools.yayoi_to_freee sheet 弥生.txt --freee-accounts freee科目一覧.txt --out 科目対応シート.csv
   ```

   Excel で開き、「確定する科目」（必要なら「確定する補助科目」）を記入して保存します。
   候補1〜3 は提案です。確定は必ず人が書きます。freee の一覧にない科目を新規作成してよい場合だけ、最後の列に「はい」と書きます。
   次回は `--previous 前回のシート.csv` で確定済みの行を引き継げます。

2. 変換する

   ```
   python -m accounting_converter.tools.yayoi_to_freee convert 弥生.txt --freee-accounts freee科目一覧.txt --sheet 科目対応シート.csv --out freee取込.csv --report 変換結果.txt
   ```

   止まった場合は、理由・担当・次にやることが日本語で表示されます。

3. freee で取り込む: 「税額自動計算なし」「税込（内税）」を選びます。

## 今の対応範囲（Evidence に基づく）

| 項目 | 状態 |
| --- | --- |
| 税区分 | 対象外・課税売上10%・課対仕入10%（適格100%）・課対仕入8%（軽）（適格100%）。それ以外（経過措置80%、区分記載、非課税など）は止まる |
| 税額 | 弥生の税額をそのまま書く（freee の「自動計算なし」で保持されることを実機確認済み） |
| 外税・別記の行 | 止まる（未対応） |
| 部門・取引先・決算整理仕訳 | 止まる（freee 側の取込結果が未確認） |
| 摘要 | 1,024 文字を超えると止まる（切り詰めない） |

根拠: `tests/evidence/freee_target_import_t1/`, `tests/evidence/freee_target_writer_t2/`, `docs/design/canonical_tax_hub.md`。
弥生側の税区分名は弥生の出力（OBSERVED_EXPORT）、freee 側は取込の実機確認（OBSERVED_IMPORT）が根拠です。
税理士の判断が必要な税区分は、ツールが決めずに止めます。
