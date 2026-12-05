# 会計ソフト間の仕訳変換（freee・MF 向け、試行版）

`accounting_converter.tools.convert_journals` は、入力元と変換先を選んで、変換先の取込用CSVを作ります。
元ファイルは読むだけで変更しません。1件でも止まった仕訳があればファイルを作りません（一部だけの取込を防ぐため）。
弥生→freee は従来の `yayoi_to_freee` と同じ結果です（[yayoi_to_freee.md](yayoi_to_freee.md)）。

## 対応している矢印（2026-12-05）

| 入力元 → 変換先 | 状態 | 根拠 |
| --- | --- | --- |
| 弥生（仕訳日記帳 汎用形式）→ freee | 試行版。書き出し器の実機往復 一致 | `tests/evidence/freee_target_writer_t2/` |
| **JDL（IBEX 出納帳 30列）→ freee** | 試行版。**このツールの出力を freee に取り込んで一致**（4仕訳・5行） | `tests/evidence/jdl_to_freee_t3/` |
| **JDL → MF** | 試行版。**このツールの出力を MF に取り込み、仕訳と MF が計算した税額が一致**（4仕訳5行） | `tests/evidence/mf_target_writer_t2/` |
| **弥生 → MF** | 試行版。書き出し器は JDL→MF と同じ（弥生の税区分は canonical_tax で同じ MF の名前になる）。弥生のファイルからの実機取込は未実施 | `tests/evidence/mf_target_writer_t2/`、`mf_target_import_t1/` |
| MF → freee | 止まる。MF のエクスポートに税額の列がなく、freee は税額空欄を 0 円で登録するため | `freee_target_import_t1` O5 |
| freee → 各ソフト | 止まる。freee の読み取りは診断のみ（正式な対応前） | current_evidence_status.md |

## 手順

1. 科目対応の確認シートを作る

   ```
   python -m accounting_converter.tools.convert_journals sheet --from jdl --to freee JDL.csv \
       --target-accounts 変換先科目一覧.txt --jdl-tax-method 一括比例配分 --out 科目対応シート.csv
   ```

   Excel で開き、「確定する科目」を記入して保存します。候補は提案です。確定は必ず人が書きます。
   JDL の科目は「コード 名称」で表示されます。

2. 変換する

   ```
   python -m accounting_converter.tools.convert_journals convert --from jdl --to freee JDL.csv \
       --target-accounts 変換先科目一覧.txt --jdl-tax-method 一括比例配分 \
       --sheet 科目対応シート.csv --out 取込用.csv --report 変換結果.txt
   ```

   変換先が MF のときは `--to mf --mf-rounding 切り捨て` を付けます。止まった場合は、理由・担当・次にやることが日本語で表示されます。

3. 取り込む
   - freee: 振替伝票 → インポート → 他社会計ソフト仕訳のインポート。税額の扱いは「全ての金額が内税(税込) ※税額自動計算なし」。
     普通預金など**口座で管理する科目**は、マッピング画面の「補助科目」タブで口座を選びます（初回だけ。T3 O1）。
   - MF: 仕訳帳 → インポート → 仕訳帳（CSV）。取込後、消費税の集計で税額を確かめます。

## 入力元ごとの条件

| 入力元 | 条件 |
| --- | --- |
| JDL | 30列CSV（Shift_JIS・CRLF）。`--jdl-tax-method` に会社の仕入税額控除の方式（一括比例配分／全額控除）を指定。**個別対応方式は受け付けない**（「仕　入」の用途が決まらないため）。決算整理（13月）と、取引科目の列に値がある行は読み込みを止める。税区分は「仕　入｜10%｜内税」「仕　入｜軽減8%｜内税」「売　上｜10%｜外税」と税なしだけ。それ以外（10%免80、非仕入、輸出売 など）は止まる |
| 弥生 | 仕訳日記帳 汎用形式。外税・別記の行は止まる |

## 変換先ごとの条件

| 変換先 | 税額 | 止まるもの |
| --- | --- | --- |
| freee | 元の税額をそのまま書く（freee は保持する） | 部門・取引先・決算整理・摘要1,024字超・課税行の税額なし・対象外の行の税額 |
| MF | MF は税額を自分で計算し直す。**元の税額と MF の計算（端数 切り捨て）が一致する行だけ通す**。違えば「元○円→MF○円」と表示して止める | 補助科目・部門・取引先（未確認）、決算整理（MF が期末日に移す）、摘要200字超（MF が黙って切り詰める）、MF の科目一覧にない科目、切り捨て以外の端数設定 |

税理士の判断が必要なもの（税額の違いを受け入れるか等）は、ツールが決めずに止めます。
