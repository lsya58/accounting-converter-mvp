# PROJECT STATUS — 弥生（会社A）→ JDL IBEX 出納帳35.5

**正本の分担**: 会社Aの**現在値**（元仕訳・正式READY・BLOCK・税理士承認・移行全体の状態）の正本はこの文書の **§1** だけ。Evidenceの有無・判定の正本は [current_evidence_status.md](current_evidence_status.md)、実機操作の履歴の正本は [jdl_real_evidence_log.md](jdl_real_evidence_log.md)、経緯は [yayoi_buddies_evidence_campaign.md](yayoi_buddies_evidence_campaign.md)。§1 以外に出てくる件数・試算は、見出しや本文の日付時点の**履歴**で、現在値ではない。顧客の値は書かない。

最終更新: 2026-11-22（正本の分担を明記し、§1 を現在値と履歴の試算に分けた。値は2026-11-21のAppDataコピー再計算で確認、2026-11-11から不変）
前回: 2026-11-11（READYのみ2,480仕訳の実機往復はFAIL: 税額1件。13月の照合に対応。税額0のEvidence適用を修正し正式READY 2,479／BLOCK 35）

### JDL往復照合GUI Phase 2（Money Forward）のWindows実画面検証（commit `ac71e5b` 実装・`8ab9ae3` GUI修正。詳細: [jdl_real_evidence_log.md](jdl_real_evidence_log.md) の「JDL往復照合GUI Phase 2」）
- **完了範囲**: パイロット設定で明示的に有効にしたMF実会社1社だけ（既定は無効。有効化は税理士の承認ではない）。決算期は画面で選択（初期は未選択）。出力CSVを元データから作り直してバイト一致した場合だけ、JDL再出力と照合する。
- 隔離環境で既存Evidence `EVID-MF-JDL-35-5-REAL-482-FY2026-05-FULL-ROUNDTRIP-001` のファイルを照合。FY2026-05 は総合判定 PASS（再生成一致、378仕訳／479行、説明できない差分0、既知の正規化2,442、Evidence IDの参考表示）。FY2027-05 は再生成一致（104仕訳／160行）、再出力なしで未照合。パイロットON／OFF、要約の上書き拒否も確認。新しいEvidenceではない（JDL再操作なし）。
- 実AppData・`HKCU\Software\AccountingConverter` は変化なし。`HKCU\Software\QtProject` は変更あり（想定どおり、値は未特定）。
- 未検証: FY2027-05のJDL往復、他のMF会社・決算日、照合中の操作無効化の実画面。改善課題（GUI。会計判定の不具合とは断定しない）: 決算期を変えても前期の再出力CSVの選択が残る。ファイル選択を解除する手段がない。
- 会社Aの現在値（正式READY 2,479／BLOCK 35）・freee正式READY 0・会計判定・JDL30列出力は変更なし。

### JDL往復照合GUI Phase 1 のWindows実画面検証（2026-11-23、commit `4d6eb50`。詳細: [jdl_real_evidence_log.md](jdl_real_evidence_log.md) の「JDL往復照合GUI Phase 1」）
- 会社B（`company-yayoi-act`）だけを読み込んだ隔離環境で、既存Evidence `EVID-YAYOI-JDL-35-5-COMPANYB-202603-FULL-ROUNDTRIP-001` のファイルを照合。総合判定 PASS、80仕訳／86行、欠落・余分・説明できない差分0、既知の正規化454、監査記録・決算整理一致。要約の上書き拒否も実画面で確認。新しいEvidenceではない（JDL再操作なし）。
- 実AppData・`HKCU\Software\AccountingConverter`・Evidence原本・EXEは変化なし。`HKCU\Software\QtProject`（ファイル選択ダイアログの履歴）は変更あり（想定どおり、値は未特定）。照合中の操作無効化などは実画面で未検証。
- 会社Aの現在値（正式READY 2,479／BLOCK 35）・freee正式READY 0・会計判定・JDL30列出力は変更なし。

### READYのみ2,480仕訳の実機往復（2026-11-11、未commit。詳細: [ready_only_windows_trial.md](ready_only_windows_trial.md) 第7章）
- Windows EXE出力をJDL検証用複製へ「決算整理を含む」で取込・再Export。2,480/2,480仕訳・6,102/6,102行、欠落・重複・余分0、決算整理9行（20261331）保持、監査2,397項目PASS、摘要末尾空白588行は既存Evidenceの並び（許容判断は未記録）。
- **正式判定 FAIL**: 説明できない差分1（売上・10%・外税・科目9251の1円行、消費税 0→1）。既存Evidenceで説明できない（原因の整理は次の「修正」項）。許容・書き換えはしていない。
- 照合ツール: `JdlMigrationParser(closing_year_ends=…)`・比較器・`mf_full_e2e_compare.compare`・`yayoi_roundtrip_check`（`closing_entries` 欄）が、アプリ自身がEvidenceの範囲で13月と書いた決算日だけを読む。既定は従来どおり13月を拒否（移行入力は不変）。
- **修正（利用者承認、同日）**: `scoped_evidence.relation_of` は、端数があり丸め方で値が分かれる金額に書いた税額0を、FLOOR／HALF_LOW／FLOOR_HIGH ではなく独立した関係 `ZERO` とする。`ZERO` はどの実機Evidenceにも無いので、診断（`scoped_evidence_composition`）と出力（`preflight`）の両方で止まる（BLOCK `SYSTEM_EVIDENCE:EXPLICIT_TAX_ZERO_UNVERIFIED`「税額0円がJDLで保持されるか未確認です」）。根拠: 登録済みのFLOOR等のケースはすべて税額>0、課税仕入の税額0はJDLが再計算した（控除不可Probe C10/C8、`OBS-…-NONCREDIT-{P10,R8}-TAX0-RECOMPUTED-001`）、今回の実機で売上の0が1になった。どの丸めでも0になる行（仕入1〜5円など、関係 ""）は変えない。税額は書き換えない。
- **正式READY 2,480 → 2,479（BLOCK 34 → 35）**。新たなBLOCKは伝票1240（元の行3461、仕訳64402・64403）の1件だけ。従来の34件は理由も含め不変。READYのみ変換（隔離）: 2,479仕訳・6,100行、旧Windows出力から伝票1240の2行を除いたものとバイト一致、`verify_ready_only_output` PASS、監査1,176仕訳・2,397項目（不変）PASS、決算整理9行。全件変換は従来どおり拒否。旧2,480出力は現在の診断と一致しないため `verify` がFAIL（SHA紐付けと監査はPASS）。旧2,480の実機往復記録はFAILのまま。
- 試算への影響: 伝票1240は承認や行数変更では解消しないため、各試算から1減る。64行の試算は再計算で 2,506（この変更前は2,507。下表の2,508は古い値）。
- 回帰: MF 期別 `ec2bcc3b…`・`090f3633…`、ACT `97426c9a…` とバイト一致。registryにZERO関係は無い（Evidenceの拡張なし）。テスト 1,486件 OK（skip 65）。

### READYのみ変換と正式READYの訂正（2026-11-10、未commit）
- **正式READYの訂正: 2,481 → 2,480（BLOCK 33 → 34）**。仕訳7519（2026-07-31・本決・負の金額の明細）は診断ではREADYだったが、JDL出力は負の金額を拒否する（`JDL-OUT-AMOUNT`）。全件変換はほかのBLOCKで止まるため表面化しなかった。診断に `HUMAN:NEGATIVE_AMOUNT`（負・端数の金額/税額）を追加し、出力と同じ基準にした（判定の緩和ではない。JDL出力仕様は不変）。
- **READYのみ変換**（`application/yayoi_ready_only.py`、CLI `tools/yayoi_ready_only_output.py`、GUI「変換の準備状況」→「READYのみ変換…」）: 既定の全件変換は従来どおり（1件でもBLOCKなら出力しない）。利用者が明示的に選び、出力件数・除外件数・3つの確認・確認者名・保存先・最終確認がそろったときだけ、READYの仕訳を伝票単位で出力する。BLOCKの仕訳は出力せず、行・日付・伝票・金額・理由を除外一覧（`.excluded.csv`）に残す。監査記録は出力した仕訳だけを対象（`journal_scope`）にし、全件出力用の検証では通らない。最後に `.ready_only.json` が全ファイルをSHA-256で結ぶ。途中で失敗したら全ファイルを消す。**全件移行ではない**ことを画面・記録に必ず表示する。
- **Windowsでの確認・JDL実機検証の準備**: [ready_only_windows_trial.md](ready_only_windows_trial.md)（新規cloneでのビルド手順、GUIチェックリスト、空の検証用複製への取込と厳密照合の項目）。既存のWindowsクローンは改行コード（CRLF）だけの差が約490件あり、`build_windows.ps1` の「クリーンな作業ツリー」条件と `.venv-build` の存在で止まるため、触らずに別フォルダへcloneしてビルドする。
- 検証の追加（commit前の最終確認）: 改ざん検出に抜け（`not_migrated_journals` の書き換えがPASS）を見つけて修正。未移行件数・注意書き・確認記録（3つの確認と確認者）も検証対象にした。実データで、除外一覧・CSV・監査・manifest・元データのSHA-256の結び付け、書き換え8通りの検出、Pilot-1/2期間の行のバイト一致、全件変換の拒否を再確認。
- 会社A（隔離環境）: 2,514仕訳 → 出力2,480仕訳・6,102行、除外34仕訳。`verify_ready_only_output` PASS、`yayoi_roundtrip_check --ready-only` で原本↔CSV一致・監査PASS（1,176仕訳・2,397項目、すべて確認済みの範囲）。Pilot-1・Pilot-2期間の行はPilotの取込CSVとバイト一致。ACT正式CSV `97426c9a…`・MF期別 `ec2bcc3b…`/`090f3633…` もバイト一致。

### Pilot-1 実機往復と Pilot-2 準備（2026-11-10、計画: [pilot_e2e_plan.md](pilot_e2e_plan.md)、campaign 第29章）
- **Pilot-1（2025-12-01〜12-30、207仕訳・465明細）**: Windows EXE変換 → JDL実機Import → 再Export まで完了。欠落・重複・余分0、金額・借貸・日付・科目・補助・税区分・税額・伝票構造・決算区分は一致（既知の正規化2,199セル）、説明できない差分0。非保持171項目（親科目のみの補助・54組）は利用者確認済みで監査記録PASS。
- **正式判定: `NORMALIZATION_ACCEPTANCE_PENDING`**。JDLが摘要の末尾の空白を削除した45行（44伝票）は実機Evidenceとして登録した（`EVID-YAYOI-JDL-35-5-BUDDIES-PILOT1-DESCRIPTION-TRAILING-SPACE-REMOVED-001`）が、**情報欠落の許容判断は未記録（税理士に確認中）**。記録するまで正式PASSにしない。許容判断を代行しない。
- 修正（未commit）: 摘要末尾空白の正規化検出（Evidenceの範囲内のみ）、80%経過措置の税額比較（書き出し側と同じ `ev.target_tax_amount`）、監査JSONを出力SHA-256で対応付け（改名OK、0件・複数はFAIL）、許容判断の記録ツール。テスト 1,446件 OK（skip 61）。
- **Pilot-2（2026-05-01〜05-29、174仕訳・434明細、全件READY）**: Windows EXE変換・JDL実機Import・再Export完了。会計データの不一致0、監査137項目PASS。摘要末尾空白48行（44伝票）のうち1行（伝票1939）が半角3個で、Pilot-1のEvidenceの範囲外のため一度FAIL。実機の再Exportを根拠に追加Evidence `EVID-YAYOI-JDL-35-5-BUDDIES-PILOT2-DESCRIPTION-TRAILING-SPACE-REMOVED-001`（半角3個だけ）を別エントリで登録し、再照合して **`NORMALIZATION_ACCEPTANCE_PENDING`**（説明できない差分0）。**Pilot-1の許容判断はPilot-2に適用しない**（それぞれ別の記録）。

### 控除不可の承認スコープを仕訳単位に修正（2026-11-09、設計: [yayoi_tax_review_design.md](yayoi_tax_review_design.md) 第7・8章）
- **不具合（修正済み）**: 控除不可の承認は弥生の税区分identity単位で、10%を1件承認すると取引内容の異なる 565・3558 の両方と将来の同じidentityの仕訳まで変換対象になった（再現テストで確認）。承認記録は実AppDataに0件で、実害はない。
- **修正**: 承認は仕訳を明示し（`--source`＋`--journal`）、仕訳の内容identity（ファイル名・行番号を含まない既存の `source_journal_content_sha256`）に紐づける。仕訳ごとに承認者・税理士・参照・日付を記録し監査記録に出力。内容が変われば失効、未変更の再出力は一致、同一内容の重複は拒否・BLOCK、従来形式（identity単位）の承認は無効。正式診断は承認のない控除不可の仕訳に `HUMAN:TAX_MAPPING` を明示的に付ける。通常の税区分mappingは従来どおり会社全体で再利用。
- 準備状況画面: 仕訳ごとに「税理士の承認記録（この仕訳）」を表示（他の仕訳の承認は表示しない）。税区分確認画面: 承認があっても identity を「確認済み」として隠さず、承認が仕訳ごとであることを表示。
- 実データ試算（メモリ上）: 565だけ承認→565のみREADY（3558はBLOCK）、3558だけ→3558のみ、両方→2,483。正式READY 2,481・64行試算 2,508 不変。
- 回帰: ACT 正式CSV `97426c9a…` とバイト一致（監査記録はHEADのコードと同一）、MF 期別 `ec2bcc3b…`・`090f3633…` とバイト一致。
- 税理士の追加回答「海外からの購入は全て非課税仕入でよい」を運用方針として記録（個別承認ではない）。3558 は (a) 控除不可のまま非仕入で取込（仕訳単位の承認）／(b) 弥生で非課仕入に修正して再出力（既存の確認済み対応で JDL 非仕入）／(c) 対象外 のどれかを確認する。汎用の「海外購入」ルールは追加しない。

### 控除不可3仕訳のBLOCK依存関係・税区分確認UI（2026-11-09、campaign 第27章）
- シミュレーション（AppDataコピー、試算SIGNOFFはメモリ上のみ。ストアは試算マーカー付きの承認を保存拒否）:

| 仕訳 | 控除不可に直接起因 | 税区分未確定で派生（試算で消える） | 税区分と無関係 | 税理士判断・承認記録の後に残る（16行） | 64行 |
|---|---|---|---|---|---|
| 425 | TAX_MAPPING | SHAPE・MULTIPLE_TAXED_LINES・EXPLICIT_TAX_COMPANY_ROUNDING・TAX_IDENTITY_NOT_COMPOSABLE | 16行超（VOUCHER_ROW_LIMIT_EXCEEDED） | 伝票分割の承認のみ（分割後の形は検証済み） | 控除不可Evidenceが範囲外→変換不可 |
| 565 | TAX_MAPPING | SHAPE・MULTIPLE_TAXED_LINES・EXPLICIT_TAX_COMPANY_ROUNDING | なし | なし | 同上 |
| 3558 | TAX_MAPPING | 同上 | なし | なし | 同上 |

- 以前の「565はB1D4配置でBLOCK」は第4回NP（B1D4）PASS後は成立しない。16行の試算: SIGNOFFのみ 2,483、＋分割承認 2,503（従来どおり）。64行では元の税区分が別区分（対象外・非課仕入）なら既存Evidenceで3仕訳とも通る（感度分析。修正の提案ではない）。
- 「非仕入として扱う」承認の場合、新しいJDL Probeは不要。元の税区分を修正する場合は弥生で修正→再出力→再診断（アプリ内修正は未実装）。
- UI: 準備状況画面の「税区分の確認が必要」を仕訳ごとの要点（元の税区分・税率・確認が必要な理由・税理士が判断すること・技術的に残っている問題・判断後の見通し）＋開閉式の詳細（元の明細・その他の税区分・BLOCKの内訳）に再構成。「未検証の仕訳形状」項目は件数を変えずに「税区分の確定待ち（試算）」と注記。見通しは controller が試算プロファイルで計算（READY・保存は変えない）。
- 修正した不具合: 狭い画面で長いBLOCKコードが折り返せず、詳細欄の右側が切れていた（636px＞288px）→ 利用者向け名称で表示し、コードは既存の詳細欄に全件残す。
- テスト: Linux 1,416件 OK（skip 60＝PySide6なし59・pypdfなし1。GUIのPASSとしては数えない）。Windows Python 3.12.10＋PySide6 6.12.0 offscreen: `test_resolution_report` 27件 OK（QT_SCALE_FACTOR 1／1.25／1.5、skip 0）。正式READY 2,481・64行試算 2,508 不変、registry・変換出力・実AppData未変更。

### 控除不可3仕訳の税理士回答と「税区分の確認」表示（2026-11-09、設計: [yayoi_tax_review_design.md](yayoi_tax_review_design.md)）
- 税理士回答（暫定見解）: ①②は理由不明で入力ミスの可能性、③は海外商品購入で元の税区分が誤りとの見解。正式な税区分変更の承認ではない。①②③と425・565・3558の対応は記録がなく、③が3558と整合するのみ（摘要）。
- 原データ: 425=軽減8%・区分記載・控除不可・税額0（33行の伝票、16行超も）／565=10%・区分記載・控除不可×2明細・税額0／3558=10%・区分記載・控除不可×1明細・税額0。3仕訳とも他の明細は適格・100%。
- BLOCK: 3仕訳とも HUMAN:TAX_MAPPING＋SYSTEM_EVIDENCE（SHAPE_UNVERIFIED／MULTIPLE_TAXED_LINES／EXPLICIT_TAX_COMPANY_ROUNDING）。425は+VOUCHER_ROW_LIMIT_EXCEEDED・TAX_IDENTITY_NOT_COMPOSABLE。税区分を解決しても構造Evidenceが残れば READY にならない。
- UI/モデル: `application/tax_review_facts.py`（元の弥生値の読み取り専用抽出）を解決項目モデルに接続。「変換の準備状況」の項目名を「税区分の確認が必要」に変更し、元の行・摘要・元の税区分・税額・JDLでの扱い・残らない情報・確認ポイントを表で表示。誤りと断定する表現なし、承認ボタンなし。
- 判定不変: 正式READY 2,481／2,514（コード再計算）、registry・変換出力・AppData未変更。テスト Linux 1,407件 OK（skip 56。PySide6が無いQtテストはskip、Windows実画面未確認）。

### 変換の準備状況UI（2026-11-09、campaign 第25章）
- 読み取り専用の解決項目モデル（`resolution_report`）＋「変換の準備状況」ダイアログ＋分割承認ダイアログ（利用者の明示操作のみ・現在の行数に紐づく）を追加。メイン画面の実行前チェックと確認画面から開く。READY判定・registry・変換出力は変更なし（16行 2,481／64行試算 2,508）。控除不可・負の金額・中間決算・実機Evidence不足には承認ボタンを置かない。Windows実画面での確認は未実施（offscreenテストのみ）。
- **操作画面の整理（同日）**: 上段は入力元・JDL会社設定・正式READY/BLOCK・64行試算と比較ボタンを表示。次の操作では設定比較を先に提示し、対応項目は短い名称・件数・担当・操作で一覧化。選択後は「次にすること」「担当」「ほかに残る条件」を先に示し、確認済み事項・全BLOCKコード・仕訳IDは展開して確認できる。対象件数は仕訳単位で数え、項目別件数を合計しない。
- 分割承認画面は対象仕訳一覧から各仕訳の分割前後・金額合計・税額・再構成検査を確認する。承認欄は開閉式にして表の高さを確保。対象全件が取得でき、各仕訳を表示して確認し、担当者・税理士・承認参照・日付・明示チェックがそろうまで記録不可。記録の実際の範囲は会社・行数・分割規則であり、後続の該当仕訳にも適用されることを明示。保存後は正式診断で再判定する。既存の承認ルール・Evidence条件は変更しない。

### 第6回b: 4012の負の明細Probe（2026-11-09、campaign 第24章）
- JDL取込は全件拒否。借方金額・借方消費税の「-」を「数値以外」として拒否（確認した範囲に限る）。分割1(37行・負なし)は「仕訳数が多すぎます」で、取込時の行数設定が64でなかった疑い（未確定）。registry不変、4012はBLOCK維持、追加のJDL操作は不要（先に税理士判断）。

### 4012・1739（2026-11-09、campaign 第23章）
- 4012: 規則V1の「全明細が正」条件＋負の金額のJDL Evidence皆無＋分割後C1D36の配置未確認で、BLOCK維持。安全な分割形は設計済み（負の明細を動かさず36+36）だが、最小Probe（`negative_probe_20261109`、1ファイル）の実機結果と別規則の税理士承認が必要。
- 1739: 分割承認のみ残り（配置Evidence済み）。承認用の説明は private `split_approval_brief_1739_64.json`。承認は未実施。READY 2,481（16行）／2,508（64行）不変。

### 第6回 64行・決算整理（2026-11-09、campaign 第22章）
- 64行の決算整理再Exportが CLOSING_IMPORT_PRESERVED。`ROW_LIMIT_SCOPES[64]` に CLOSING を追加（`...-64-CARRY-CLOSING-001`）。64行条件付き READY **2,502 → 2,508**（コード再計算）、正式READY（16行）2,481不変。64行の残りBLOCK 6: 425・565・3558・1739・3605・4012。

### 消費税区分の調査（2026-11-09、詳細は campaign 第21章）
- 控除不可は会社Aで3仕訳（425・565・3558、いずれも区分記載・税額0）。理由は取引内容から断定できず税理士確認待ち。BLOCK変更なし。
- 80%→70%（2026-10-01〜）: `application/yayoi_credit_period.py` を追加。取引日と控除割合が食い違う行はBLOCK（`HUMAN:TRANSITIONAL_CREDIT_PERIOD`）。70%の識別名は候補なし。JDLの70%税区は未確認。READY 2,481不変。
- 10%・軽減8%の実装変更なし。テスト Linux 1,384件 OK（skip 46）。

### 16行・64行の比較診断UI
- 弥生の確認画面の行数設定欄から「16行・64行を比較…」。保存済みProfileによる正式判定と、別設定の条件付き試算を並べる。未保存の入力は含めない。
- CompanySettingを保存せず、production `YayoiJdlWorkflow.assess` を両設定で実行する。行数変更時のProfile revision処理だけを保存サービスと共有し、別設定の分割承認を流用しない。
- 仕訳ID・借方明細数・貸方明細数・両設定のBLOCK理由・変化を表示。「全仕訳」「設定でREADYが変わる」「両設定でBLOCK」で絞り込み可能。正式出力・承認・設定変更のボタンは設けない。
- **数え方の限界**: 64行には片側明細数の実機Evidenceがあり、`max(借方明細数, 貸方明細数)`で判定。16行側は既存の保守的な物理行判定を維持する。64行の数え方を未検証の16行へ一般化しない。画面には両側の明細数と判定根拠を明示する。
- **表示の整理（2026-11-08、Windows実画面の指摘後）**: 比較ダイアログは判定・データを変えず、BLOCK理由の重複表示を除去（全コードはデータとツールチップに保持）、長い仕訳IDは中間省略＋ツールチップ、長い日本語は折り返し、列幅をStretchにして水平スクロールを抑え、ボタンを「閉じる」に。確認画面「その他」タブはスクロール領域に入れ、「件数の内訳と数え方」の展開本文は高さ上限（200px）＋内部スクロールにして、警告欄・ボタンが欠けないようにした。
- 既存AppDataコピーの再計算（保存設定16、2,514仕訳）。**2026-11-08 時点の記録**（正式READY 2,481 当時。現在値は §1）:

| 比較指標 | 16行（保存設定） | 64行（条件付き） |
|---|---:|---:|
| READY | 2,481 | 2,508 |
| BLOCK（仕訳単位・重複なし） | 33 | 6 |
| 上限超過 | 30 | 2 |
| 分割案を構成できる候補 | 20 | 1 |
| 分割承認待ち（他条件も評価済み） | 19 | 1 |

- 64行のみREADY 27件、16行のみREADY 0件、両設定BLOCK 6件。理由別件数・分割関連件数は重複するため合算しない。分割候補でも分割後のEvidenceが不足すれば承認待ちには進めない。
- 64行の控除不可・未観測形状、中間決算は引き続きBLOCK。64行の本決算6件は第6回の実機Evidenceで解放済み。registry（16行184・64行30）はこのUI対応では変更しない。
- MF 482件（2期分）・ACT 80件を保存設定で再評価し、一時出力と既存正式CSVのバイト一致を確認。一時ファイルはprivate内で生成・削除し、既存設定・正式CSVは変更しない。

## 更新のしかた（新しいEvidenceを得たとき）
1. 「完了済みEvidence」と「再実施不要」を先に読み、**すでに ✅ の項目は取り直さない**。
2. 結果を `jdl_real_evidence_log.md` に1行追記し、ここでは該当行（状態・Evidence ID・参照ファイル）だけを更新する。
3. READYは `PYTHONPATH=src python3 -m accounting_converter.tools.yayoi_formal_rediagnosis --source data/private/yayoi_buddies/source.txt --company-store <AppDataのコピー> --company-id company-f92affc1f3ed43c8aee36380ab612f9d --l0-only` で再計算し、下の表を書き換える（保存設定は変更しない）。
4. 件数の表と最新テスト結果を更新。`git ls-files data/private | wc -l` が 0 であることを確認。

## 1. 現在値（会社A）— 正本

| 項目 | 現在値 | 根拠 |
|---|---:|---|
| 元仕訳 | **2,514** | `yayoi_formal_rediagnosis --l0-only`（下記） |
| **正式READY（保存済み設定＝16行）** | **2,479** | 同上。2026-11-11に2,480→2,479（伝票1240の税額0を `EXPLICIT_TAX_ZERO_UNVERIFIED` でBLOCK）。2026-11-10は7519を負の金額でBLOCKに訂正して2,481→2,480 |
| BLOCK | **35** | 同上。内訳は §6 |
| 税理士承認（伝票分割・控除不可SIGNOFF・摘要末尾空白の許容） | **0** | `yayoi_approval_ledger audit`: 台帳0件、台帳に載らない承認0 |
| 移行全体 | **未完了** | 除外35仕訳は未移行。READYのみ2,479の実機E2Eは未実施（2,479は部分集合照合PASSの記録のみ。旧2,480の実機往復はFAIL） |

確認日: **2026-11-21**（Windows AppData のコピーで再計算。保存設定・実AppDataは変更していない。2026-11-11の値から不変）。

他社（回帰の記録、2026-11-08）: MF 482/482（出力SHA不変）、ACT 80/80（出力SHA不変）。

### 1.1 条件付き試算（履歴。現在値ではない・未再計算）

以下は税理士承認や行数変更を**仮定した**試算で、記録した日の正式READYを基準にしている。正式READY 2,479 を基準とした再計算はしていないため、現在値として使わない。使う前に `yayoi_formal_rediagnosis`（試算の段）または承認台帳の `preview` で再計算する。

| 条件 | 記録値 | 記録日・基準 |
|---|---:|---|
| 16行・伝票分割の承認後 | 2,500 | 2026-11-10（正式READY 2,480 基準）。伝票1240のBLOCKで1減る見込みと記録、未再計算 |
| 16行・＋控除不可SIGNOFF | 2,503 | 2026-11-10（同上）。未再計算 |
| アプリの行数を64にした場合 | 2,506 | 2026-11-11 再計算（伝票1240のBLOCK反映後、§冒頭の記録）。保存設定の変更が必要（Human判断）。控除不可3・4012・1739・3605は止まる |
| 64行・＋分割承認（1739） | 2,509 | 記録日の記載なし（2026-11-10以前）。未再計算 |

## 2. 使用しているJDLバージョン・会社設定
- JDL IBEX 出納帳 **35.5**、税抜・原則課税・一括比例配分、端数処理 売上=切上げ／仕入=四捨五入。
- 振替伝票入力行数: 選択肢は「16行以内」「64行以内」。本番の会社Aの保存設定は **16**（`voucher_row_limit`）。64は複製会社でのみ実機確認。
- Evidenceの適用範囲は上の設定に限る（`adapters/output/jdl/scoped_evidence.py`）。範囲外（別の端数・未確認の行数）は適用しない。
- 登録済みの行数設定: 16（既存184ケース）と64（30ケース）。それ以外は `VOUCHER_ROW_LIMIT_SETTING_UNVERIFIED` でBLOCK。

## 3. 完了済みEvidence（再実施不要）
| 項目 | 状態 | Evidence ID | 参照 |
|---|---|---|---|
| 16行設定: 構造・税・端数・科目別（registry 184ケース） | ✅ | `EVID-YAYOI-JDL-35-5-BUDDIES-*`（`scoped_evidence_registry.py` の `row_limit_scope=16`） | campaign 第6〜18章 |
| 16行設定: 限界（16行取込・17/25/50/73拒否） | ✅ | `...-VOUCHER-ROW-LIMIT-16-001` | campaign 第3a章 |
| 摘要 CP932 64バイトまで保持 | ✅ | campaign 第9.4章 | private `evidence_gap_20261106` |
| 新規JDL科目12ケース | ✅ | `...-GAP-NA-*` | campaign 第11章 |
| 補助コード+名称の保持・補助E2E（1551-0169・3141-0137） | ✅ | `...-SUBKEEP-1551-001` / `-3141-001` | `scoped_subaccount_evidence.py`、campaign 第12・17.4・18章 |
| 非仕入の配置・伝票分割後の形（SP 7・NP 3） | ✅ | `...-GAP-SP-*` / `-NP-*` | campaign 第17〜18章 |
| 決算整理（本決6件、13月日付・B1C2含む）16行設定 | ✅ | `...-CLOSING-MONTH13-IMPORT-001` / `-B1C2-001` / `-SELF-EXPORT-001` | `closing_entries.py`、campaign 第19章 |
| 控除不可の消費税集計の技術確認 | ✅（承認は未取得） | `...-NONCREDIT-NONPUR-*` | campaign 第16章 |
| **64行設定: 限界・数え方** | ✅ 2026-11-08 | `...-VOUCHER-ROW-LIMIT-64-001` | private `row64_probe_20261108`、campaign 第20.5章 |
| **64行設定: 17〜64行の形25種類＋ROWS64＋INV＋REL** | ✅ 30ケース | `...-GAP-L64-*-SYNTHETIC-ROUNDTRIP-001` | 同上 |
| **64行設定: 補助コード+名称（4件）** | ✅ | `...-64-CARRY-SUBACCOUNT-001` | 同上 |
| MF 482件 FY2026-05 全件往復 | ✅（FY2027-05も2026-12-05 PASS: `EVID-MF-JDL-35-5-REAL-482-FY2027-05-FULL-ROUNDTRIP-001`） | `EVID-MF-JDL-35-5-REAL-482-FY2026-05-FULL-ROUNDTRIP-001` | current_evidence_status.md |
| 弥生ACT 80件全件往復 | ✅ | `EVID-YAYOI-JDL-35-5-COMPANYB-202603-FULL-ROUNDTRIP-001` | 同上 |

### 64行設定の実機結果（2026-11-08、Probe日 2026-06-14）
- 再Export 43仕訳・1,108行がstrict PASS、重複0、説明できない仕訳0。Import件数は**未記録**（推測しない）。
- 借方65明細（R64OVERD）・貸方65明細（R64OVERC）は「伝票内の仕訳数が多すぎます」で拒否（利用者報告、エラーログ原本は共有待ち）。
- 物理65行（借方64＋貸方1／借方1＋貸方64）は取込・一致 → **数え方は片側の明細数**（CSVの物理行ではない）。
- 登録: `ROW_LIMIT_SCOPES[64]` = LINES_PER_SIDE、引き継ぎ = LAYOUT・TAX_RELATION・SUBACCOUNT。

## 4. 未検証の条件（BLOCKのまま）
| 条件 | 現状 | 必要なもの |
|---|---|---|
| ~~64行設定での決算整理（13月）取込~~ | ✅ 2026-11-09 解決（第6回）。`carries(64,"CLOSING")`=True。以下は旧手順（実施済み）: | `row64_probe_20261108/closing/` の2ファイルを64複製で取込→「含む／含まない」で再Export→`yayoi_row64_probe check --closing-with/--closing-without`（既存の16行Evidenceは取り直さない） |
| 64行設定での控除不可 | 引き継がない（承認も記録不可） | 64行設定で消費税集計の確認が必要（実施は事務所判断） |
| 64行設定の17〜64行で未観測の形 | BLOCK（観測した形だけ通す） | 新しい形が出たときだけ追加Probe |
| 中間決算（仕訳3605） | JDL実機でしか確認できない | `interim_closing_probe_20261108/` の画面調査 |
| 仕訳425の複数課税行・端数（15行超の形） | SYSTEM_EVIDENCE 4種 | 控除不可と併せて判断 |
| FY2027-05のMF実機往復（MF 104仕訳） | ✅ 2026-12-05 PASS | current_evidence_status.md の手順 |
| Import件数（第5回） | 未記録 | 記録があれば `import_results_20260614.json` に追記 |

## 5. 未承認の条件（Human／税理士）
- 伝票分割の承認（16行: 19件が対象 / 64行: 1739の1件）。承認は行数ごと。**未取得**。
- 控除不可（10%・軽減8%）のSIGNOFF。**未取得**（16行設定のみ）。2026-11-09以降は**仕訳ごと**に記録する（identity単位の承認は無効）。
- 補助30種類の登録判断、付箋の扱い、科目・税区分の確認 — current_evidence_status.md 参照。
- 保存設定の振替伝票入力行数を16→64に変えるか（変えると分割・控除不可の承認は無効になり記録し直し）。

## 6. 現在のBLOCK理由（16行・保存設定、正式READY 2,479 に対する残り35）
- 2026-11-11: 3461（伝票1240、税額0円の保持が未確認 `EXPLICIT_TAX_ZERO_UNVERIFIED`）が加わり35件。
- 2026-11-10: 7519（本決・負の金額）が加わり34件。以下の33件の内訳は不変。
- 仕訳別一覧・分類（A〜E）・試算・次の実装: [yayoi_buddies_block33_plan.md](yayoi_buddies_block33_plan.md)（2026-11-10 再計算: 16行で分割承認＋SIGNOFFなら2,503、64行＋分割承認なら2,509）
- `HUMAN:VOUCHER_SPLIT_APPROVAL` 19（分割承認待ち）／`HUMAN:VOUCHER_ROW_LIMIT_EXCEEDED` 11（分割規則の対象外の16行超）
- 税区分（控除不可）3、構造Evidence不足3（425ほか）、決算（中決3605）1
- 64行にした場合（残り6）: 425・565・3558（控除不可）、4012（マイナス明細で分割不可）、1739（分割承認）、3605（中決）

## 7. 次に必要な最小限のJDL操作
-1. Pilot-1・Pilot-2とも実機操作は完了。残りは税理士の摘要末尾空白の許容判断（記録のみ、JDL再操作は不要）。
0. 4012: 負の明細はCSVで取り込めないと判明（`negative_probe_20261109` 実施済み）。税理士の方針決定までJDL操作は不要。
1. **（任意・64行を使う場合）** 64行設定の複製に `closing/` の2ファイルを「決算整理を含む」で取込 → 2026-07-31 を「含む」「含まない」で再Export（2回）。
2. （任意）中間決算の画面調査（手順書: `interim_closing_probe_20261108/JDL操作手順_中間決算_20260131.md`）。
3. 16行のまま運用する場合、新たなJDL操作は不要（分割・控除不可は税理士承認の記録のみ）。

## 8. すでに検証したため再実施不要
- 16行設定のすべて（上表）、特に本決6件の決算整理（13月・B1C2）と補助E2E。
- 64行設定の限界・数え方・17〜64行の形30ケース・補助4件・INV・REL（第5回）。
- 17/25/50/73行の拒否（16行）、65明細の拒否（64行）。
- MF 482件FY2026-05、ACT 80件の全件往復。

## 9. テスト結果（2026-11-08 時点の記録）
最新は下の「テスト記録」の最終行（2026-11-21）。
- `PYTHONPATH=src python3 -m unittest discover -s tests`: **1,370件 OK（skip 42）**、compileall・`git diff --check` 問題なし。
- 回帰: MF 期別出力 `ec2bcc3b…`（FY2026-05）/ `090f3633…`（FY2027-05）、ACT `97426c9a…` — 変更前コードとバイト一致。registry 16行184ケース不変。
- 実環境AppData未変更、`git ls-files data/private` = 0。

## テスト記録
| 日付 | 結果 | 備考 |
|---|---|---|
| 2026-11-08 | 1,370件 OK（skip 42） | 第5回64行Evidence登録後。ベースライン（第5回前）は1,351件 |
| 2026-11-08 | Linux: 1,377件 OK（skip 43、終了0）。Windows Python 3.12.10＋PySide6 6.12.0（offscreen）: 1,377件、skipなし、failures 2＋errors 9、終了1 | Windows失敗11件はテスト側のOS依存（CSV改行、パス区切り、PyInstaller成果物順）で、未変更ファイルかつ今回の機能と無関係 |
| 2026-11-08 | Qt終了時Abort: 原因＝`test_qt_parent_policy_dialog`が親なしダイアログを破棄せずGCに任せていた。テストにcleanup（close/deleteLater）を追加し解消。全体で`Fatal Python error`なし | 本体コードは変更なし |
| 2026-11-09 | 承認スコープ修正後: Linux 1,428件 OK（skip 61: PySide6なし60・pypdfなし1）。Windows offscreen 1,428件 skip 0、failures 2＋errors 15（HEADでも再現する既存のOS依存17件と同一。今回の `test_noncredit_approval`・`test_resolution_report` 53件は倍率1／1.25／1.5でOK）。ACT・MF出力バイト一致 | 控除不可の承認を仕訳単位に |
| 2026-11-09 | Linux 1,416件 OK（skip 60: PySide6なし59・pypdfなし1）。Windows offscreen `test_resolution_report` 27件 OK（倍率1／1.25／1.5）。Windows全体 1,416件: failures 2＋errors 15（すべてHEADのコードでも同じく再現＝既存のOS依存: CSV改行・CP932読込・パス・成果物順。今回の変更と無関係） | 控除不可3仕訳の依存関係・税区分確認UI |
| 2026-11-10 | Linux 1,446件 OK（skip 61）。Pilot-1 実機往復の最終整備: 摘要末尾空白・80%経過措置・監査JSONのSHA-256対応付け・許容判断ツールの回帰18件を追加（変更前は1,428件） | 実機の再操作なし。Pilot-1 実データの回帰（取込CSVのバイト一致）を含む |
| 2026-11-11 | Linux 1,475件 OK（skip 65）。READYのみ変換の改ざん検出に6通りを追加（件数・注意書き・確認記録）。Windows全体は変更前HEADと同じ31件の既存失敗（新規0） | READY-only commit前の最終確認 |
| 2026-11-10 | Linux 1,475件 OK（skip 65: PySide6なし64・pypdfなし1）。READYのみ変換の回帰23件（合成18・会社A実データ1・Qt画面4）と負の金額の診断を追加。Windows（PySide6 6.12.0, offscreen）で新しいQtテスト4件・`test_resolution_report`・GUI契約テストOK | ACT・MF出力バイト一致 |
| 2026-11-10 | Linux 1,452件 OK（skip 61）。Pilot-2の追加Evidence（半角3個）: エントリ履歴・未観測の並びの拒否・行ごとのEvidence紐づけ・Pilot-2実データ回帰を追加（直前は1,446件） | Pilot-1の45行の結果は不変 |
| 2026-11-08 | 表示修正後: Linux全体OK、Windows Qt関連（比較・レイアウト）OK | Windows実画面での確認項目は報告参照。Windows固有の失敗11件は未解決のまま別管理 |
| 2026-11-21 | Linux 1,776件 OK（skip 160）。Windows offscreen: Qt関連289件（環境要因2件は再実行でOK）、freee・メイン画面・AppData不変性86件 OK | freee E5A（`95b5e23`）。会社A 2,514／2,479／35 不変、実AppData・private 変更なし |
