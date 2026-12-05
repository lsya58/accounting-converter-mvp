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
| **弥生 → MF** | 試行版。**このツールの出力を MF に取り込み、仕訳と MF が計算した税額が一致**（3仕訳） | `tests/evidence/yayoi_to_mf_t3/` |
| JDL・弥生 → 弥生 | **検証用（実機未確認）**。`--probe-unverified-target` を付けたときだけ弥生インポート形式を書き出す。根拠は弥生の公式説明のみ。変換画面にはまだ出さない | 下の「弥生への検証手順」 |
| **freee（新CSV・税抜経理）→ JDL** | **検証用（実機未確認）**。`--probe-unverified-target` のときだけ書き出す。仮払・仮受消費税の行は本体の行に戻す（2026-12-05 判断） | 下の「JDL への検証手順」 |
| MF → freee | 止まる。MF のエクスポートに税額の列がなく、freee は税額空欄を 0 円で登録するため | `freee_target_import_t1` O5 |
| freee → 各ソフト | 止まる。freee の読み取りは診断のみ（正式な対応前） | current_evidence_status.md |

## 画面から使う

アプリの「データ取込」ページの「他の会計ソフト向けに変換（試行版）」→「freee・MF 向けに変換する…」。
入力元・変換先・（JDL なら）控除方式・（MF なら）端数処理・元のファイル・変換先の科目一覧を選び、
「① 科目対応の確認シートを作る…」→ Excel で記入 →「② 確定したシートで変換する…」の順に進めます。
止まった仕訳があれば、理由・担当・次にやることが画面に出て、取込用CSVは作りません。

同じ顧問先の2回目以降は「前回の確定シートを選ぶ…」で前回のシートを選ぶと、確定済みの科目を引き継ぎ、
新しく出てきた科目だけを確認すれば済みます。変換先の科目一覧にない科目（顧問先が独自に作った科目など）は、
変換結果に「科目一覧にない科目」として一覧で出ます（freee は取込時に作成。既存の科目に寄せる場合はシートを書き換え）。

## コマンドで使う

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
| freee | 仕訳帳の「新しいCSV形式」で、**税抜経理**のときだけ。消費税の行（仮払・仮受消費税）を本体の行に戻し、税込金額＋消費税額にする。止まるもの: 複数の行の消費税が1行にまとまった仕訳（按分しない）、税区分ごとに消費税の行がある仕訳、外税、旧CSV・税込経理（税額がない）、取引先・品目・メモタグ・部門、決算整理、マイナス・0円、未確認の値や行の並び |

## 変換先ごとの条件

| 変換先 | 税額 | 止まるもの |
| --- | --- | --- |
| freee | 元の税額をそのまま書く（freee は保持する） | 部門・取引先・決算整理・摘要1,024字超・課税行の税額なし・対象外の行の税額 |
| MF | MF は税額を自分で計算し直す。**元の税額と MF の計算（端数 切り捨て）が一致する行だけ通す**。違えば「元○円→MF○円」と表示して止める | 補助科目・部門・取引先（未確認）、決算整理（MF が期末日に移す）、摘要200字超（MF が黙って切り詰める）、MF の科目一覧にない科目、切り捨て以外の端数設定 |
| JDL（検証用） | 消費税を書く。JDL の端数（切捨て）で計算し直した額と同じときだけ通す。違えば「元○円→JDL○円」で止める。科目はコードだけ書く（科目一覧は「7311 消耗品費」の形）。`--jdl-tax-method`（一括比例配分／全額控除）と `--jdl-rounding 切捨て` が必須 | 補助・部門・取引先・決算整理、知らない税区分、税額なし、摘要が JDL の長さ超え・Shift_JIS 外の文字 |
| 弥生（検証用） | 元の税額をそのまま書く（弥生インポート形式の税抜経理では税額は自動計算されない、と公式説明にある）。税区分名は公式説明の「課税売上内10%」「課対仕入内10%適格」など5種だけ。`--yayoi-accounting 税抜経理` が必須（税込経理は未対応） | 部門・取引先（列がない）・決算整理・摘要が半角64文字超またはShift_JISで表せない文字・課税行の税額なし／範囲外・0以下や小数の金額 |

税理士の判断が必要なもの（税額の違いを受け入れるか等）は、ツールが決めずに止めます。

## 弥生への検証手順（PC で1回だけ。テスト用の事業所で）

弥生への取込はまだ実機で確かめていないため、変換先「弥生」は検証用です。次の手順で一致を確かめたら、試行版にして変換画面にも出します。

1. クラウド側で検証用ファイルを作る（架空の仕訳だけ）:
   `python -m accounting_converter.tools.convert_journals convert --from jdl --to yayoi JDL.csv --target-accounts 弥生科目.txt --jdl-tax-method 一括比例配分 --sheet シート.csv --yayoi-accounting 税抜経理 --probe-unverified-target --out yayoi_import.txt`
2. 弥生会計の**テスト用事業所**（税抜経理）で ファイル → インポート → 弥生インポート形式 で `yayoi_import.txt` を取り込む。
3. 取り込んだ月の 仕訳日記帳 を 汎用形式 で書き出す（`yayoi_back.txt`）。
4. 突き合わせる: `python -m accounting_converter.tools.convert_journals check-yayoi --sent yayoi_import.txt --reexport yayoi_back.txt`
   「結果: 一致」なら合格。不一致なら違う仕訳が日本語で出ます（何も書き換えません）。

顧問先の事業所では行わないでください。

## JDL への検証手順（PC で1回だけ。JDL のエビデンス用会社で）

freee→JDL の書き出しはまだ実機で確かめていないため検証用です。次の手順で一致を確かめたら、試行版にします。

1. クラウド側で検証用ファイルを作る（架空の仕訳だけ）:
   `python -m accounting_converter.tools.convert_journals convert --from freee --to jdl freee.csv --target-accounts JDL科目.txt --jdl-tax-method 一括比例配分 --jdl-rounding 切捨て --sheet シート.csv --probe-unverified-target --out jdl_import.csv`
2. JDL の**エビデンス用会社**（例: 0002 エビデンス用テスト01。税抜・一括比例・切捨て）で、仕訳データの CSV 受入から `jdl_import.csv` を取り込む。
3. 取り込んだ期間の仕訳を30列CSVで書き出す（`jdl_back.csv`）。
4. 突き合わせる: `python -m accounting_converter.tools.convert_journals check-jdl --sent jdl_import.csv --reexport jdl_back.csv`
   書き出しの期間にほかの仕訳があると「送っていないのに JDL にある仕訳」として出ます。

顧問先の会社では行わないでください。
