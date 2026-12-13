# Current Evidence Status

最終更新: 2026-12-13（MF→JDL 税抜・原則・個別対応を、0007 の往復（`EVID-MF-JDL-35-5-INDIVIDUAL-0007-ROUNDTRIP-001`、10/10 一致）で一致した分だけ書けるようにし、表を「一部の税区分だけ」にした（軽減8%の売上は往復していないので止まる））
同日の前の更新: 2026-12-11（MF→JDL 税抜・一括比例で、同じ往復で一致した輸出売上を開けた: MF の「輸出売上」→ 貸方 6121 課区 輸出売（税区・方法 空欄、消費税 0）の 1対1、補助なし・取引先なしだけ。複合・ほかの科目・補助・取引先は止めたまま。その前: MF→JDL 税抜・一括比例で、0009 の3回目の往復（`EVID-MF-JDL-35-5-MIXED-SALES-EXPORT-0009-ROUNDTRIP-001`）で一致した売上の混在 1対2（借方 対象外 / 貸方 6121 売上10%外税 → 6121 売上軽減8%外税、補助なし）を開けた。輸出売上は往復一致だが MF→JDL の対応づけが別に要るので止めたまま。その前: MF→JDL 税抜・一括比例で、0009 の2回目の往復（`EVID-MF-JDL-35-5-PAYROLL-WITHHOLDING-0009-ROUNDTRIP-001`、Reo の例外決定で1回だけ）で一致した範囲を開けた: 借方1行・貸方3行はすべて対象外のときだけ、借方1行・貸方2行は借方1行だけが課税仕入10%で貸方2行が対象外のときだけ（どの行も補助なし）、非課税仕入は 9261 を足す。その前: 0009 の1回目の往復（`EVID-MF-JDL-35-5-MANUFACTURING-ROUNDING-0009-ROUNDTRIP-001`）で、仕入 四捨五入・売上 切上げ（売上は 6121）の会社では会社の端数で税額を書く、製造原価の 10% 仕入は 7231〜7931、軽減8% 仕入は 7241 だけ）
同日の前の更新: 2026-12-10（MF→JDL 税込・原則・個別の非課税売上を、0003 の往復（`EVID-MF-JDL-35-5-NONSALE-0003-ROUNDTRIP-001`、Reo の例外決定で1回だけ）で一致した 9111・9251 だけ書けるようにし、表を「書ける」にした）
同日の前の更新: 2026-12-10（MF→JDL 税抜・簡易で、仕入だけの 2D1C を 0004 の往復（`EVID-MF-JDL-35-5-SIMPLIFIED-2D1C-PURCHASE-0004-ROUNDTRIP-001`、Reo の例外決定で1回だけ）で一致した形と並びだけ書けるようにした）
同日の前の更新: 2026-12-09（MF→JDL 税抜・一括比例で、借方の軽減8%仕入の税のある側の補助を 8621 だけ書けるようにした。0002 の往復 `EVID-MF-JDL-35-5-REDUCED8-SUBACCOUNT-8621-0002-ROUNDTRIP-001`、Reo の例外決定で1回だけ）
同日の前の更新: 2026-12-08（MF→JDL 税抜・簡易を、0004 の往復（`EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001`）で一致した分だけ書けるようにし、表を「書ける」にした）
同日の前の更新: 2026-12-08（MF→JDL 税抜・原則・一括比例の軽減8%を、0002 の往復（`EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001`、Reo の例外決定で1回だけ）で一致した分だけ書けるようにし、表を「書ける」に戻した。0004 税抜・簡易の往復（`EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001`）も PASS したが、書けるようにするのは次の PR）
同日の前の更新: 2026-12-08（「JDL の会社設定 × 経路」の MF→JDL の列を、税区分ごとの試し仕訳で判定するようにし、税抜・原則・一括比例を「一部の税区分だけ」（軽減8%）に下げた。税込の会社で補助のない科目の 1対1 は、0003・0008 の往復で一致した税区分×側だけ書けるようにした（税込・原則・個別は非課税売上が未確認で「一部」、税込・簡易は「書ける」）。MF の簡易課税の事業者の「課税売上 10% 五種」などは元の事業区分の売N種。482件の判定・件数の変更なし）
前回: 2026-12-07（補助つき課税仕訳の実機往復 `EVID-MF-JDL-35-5-TAX-SIDE-SUBACCOUNT-0002-ROUNDTRIP-001` を Key Evidence IDs に追加し、「JDL の会社設定 × 経路」の下に MF→JDL の税のある側の補助の範囲（PR 113）を追記。482件の判定・件数の変更なし）
その前: 2026-12-06（全体レビュー: Route status の古い行を今の状態にそろえ、「JDL の会社設定 × 経路」表を追加。判定・件数の変更なし）、その前: 2026-12-05（MF FY2027-05 実機往復 PASS、`EVID-MF-JDL-35-5-REAL-482-FY2027-05-FULL-ROUNDTRIP-001`。FULL 482 REAL E2E COMPLETE）、その前: 2026-12-05（freee E5C（C1・C2）の観測を解析器に安全側で登録（外税・輸出売上・共対/非対・3行以上の一部）。正式READYは0のまま。会社A・MFの件数の変更なし）、その前: 2026-12-05（摘要末尾空白の会社単位の許容経路を追加。許容判断は未記録で、件数・判定の変更なし）、その前: 2026-11-22（freee E5B第2回 2B のEvidence IDを追加し、2A・2B を解析器に登録。会社A・MFの件数の変更なし）、その前: 2026-11-22（freee E5B第2回 2A のEvidence IDを追加）、その前: 2026-11-22（freee E5B第1回のEvidence IDを追加）、その前: 2026-11-22（正本の分担を明記。件数の変更なし）、その前: 2026-11-11（会社Aの正式READY 2,479／BLOCK 35 を「弥生 会社A Pilot」節に追記。commit `b0ea842`）、その前: 2026-11-10（弥生 会社A Pilot-1／Pilot-2 を追記）

**Evidenceの有無・判定の正本です。** 実機操作の履歴の正本は [JDL実機検証履歴](jdl_real_evidence_log.md)。**弥生 会社Aの現在値**（元仕訳・正式READY・BLOCK・税理士承認・移行全体の状態）の正本は [PROJECT_STATUS.md](PROJECT_STATUS.md) §1 だけで、この文書の会社Aの件数は記録日付きの履歴です。MF→JDL（482件）の状態はこの文書の下表が正本です。README・製品文書・AGENTS.md はここへリンクし、件数を独自に持ちません。過去の実機操作は [JDL実機検証履歴](jdl_real_evidence_log.md)、調査時点の資料は `docs/research/` と各文書の履歴節に残します。矛盾する場合はこの文書とEvidence原本を優先します。

## Canonical current state（MF→JDL 実データ482件）

| 段階 | 状態 | 範囲 |
|---|---|---|
| Converter formal readiness | **482/482 READY**（HUMAN 0 / SYSTEM_EVIDENCE 0 / SYSTEM_IMPLEMENTATION 0） | 482 journals / 639 rows、保存済みCompanySetting |
| FY2026-05 formal output | 生成・静的検証済み | 378 journals / 479 rows、2025-11-01〜2026-05-31 |
| FY2026-05 real JDL round-trip | **VERIFIED**（`EVID-MF-JDL-35-5-REAL-482-FY2026-05-FULL-ROUNDTRIP-001`、0878） | 378/378、479/479、missing 0、extra 0、unexpected 0、silent loss 0、順序不一致 0、借方=貸方=24,740,332 |
| FY2027-05 formal output | 生成・静的検証済み | 104 journals / 160 rows、2026-06-01〜2026-10-30、借方=貸方=4,053,397 |
| FY2027-05 real JDL round-trip | **VERIFIED**（`EVID-MF-JDL-35-5-REAL-482-FY2027-05-FULL-ROUNDTRIP-001`、2026-12-05） | 104/104、160/160、missing 0、extra 0、unexpected 0、silent loss 0、順序不一致 0、借方=貸方=4,053,397 |
| Full 482 real E2E | **FULL 482 REAL E2E COMPLETE**（FY2026-05 + FY2027-05） | 482 journals / 639 rows |

注（2026-12-08）: FY2026-05・FY2027-05 の実機往復は**仕訳どうしの比較**で、JDL の残高（期首残高を含む）は比べていない。MF の「CSV出力」では開始仕訳に印がない（`tests/evidence/mf_simplified_source_t1`、PR 124 §8）ため、もし482件に開始仕訳が含まれていても、往復は PASS していたはず。482件に開始仕訳が含まれていたかは、実データが Reo の PC にしかないため未確認。今の MF→JDL は、開始残高の仕訳かもしれない仕訳を止める（`application/opening_balance_check.py`、件数・判定の変更なし）。

Evidence取得フェーズは終了しています。新しいprobeは作りません（HUMAN・SYSTEM_EVIDENCE・SYSTEM_IMPLEMENTATIONがすべて0で、FY2026-05は実機full batchでPASS済み）。

## Remaining critical path（2026-12-05 完了）

**完了**: 2026-12-05 に下の手順で実施し PASS（`EVID-MF-JDL-35-5-REAL-482-FY2027-05-FULL-ROUNDTRIP-001`、上表）。翌期は JDL「データ管理・選択」→「次期繰越」で作成。以下は実施時の手順の記録。

FY2027-05 の real round-trip。formal CSV は `data/private/mf_482_formal_output/mf_formal_jdl_FY2027-05.csv`（private、生成済み）。

実機作業の手順・チェックリスト・判定コマンド（`tools/mf_fy2027_roundtrip_pack.py`）: [FY2027-05 JDL翌期 往復パック](fy2027_jdl_roundtrip_pack.md)。

1. JDL の翌期環境（令和9年5月期）を用意する。2026-06-01〜2026-10-30 に他の仕訳がない状態にする
2. 翌期の科目・補助masterが現CompanySettingと同じことを確認する（翌期の科目一覧を読み込み、master diffで差分0。差分があれば影響項目だけHuman再確認）
3. 104件をImport
4. 2026-06-01〜2026-10-30 を再Export
5. `tools/mf_full_e2e_compare.py` でstrict比較

PASS条件: 104/104 journals、160/160 rows、missing 0、extra 0、unexpected 0、silent loss 0。PASSしたら上表の Full 482 を `FULL 482 REAL E2E COMPLETE`（482 journals / 639 rows、FY2026-05 + FY2027-05）へ更新し、Evidence logへ追記する。

会計期間はconverterのcapabilityとは別のtarget条件です。期外の日付をJDLが拒否しても、converterの失敗ではありません。

## 弥生 → JDL（2026-11-04 時点）

この節の会社Aの件数（正式READY 0・157・998・2,475・2,480・2,481 や試算）は、各段落の日付時点の履歴です。現在値は [PROJECT_STATUS.md](PROJECT_STATUS.md) §1。

顧問先2社の実データとJDL科目一覧PDFを取得。顧客の値はここに書かない。

- **会社B（弥生インポート形式）**: 80仕訳の実機全件往復 PASS（`EVID-YAYOI-JDL-35-5-COMPANYB-202603-FULL-ROUNDTRIP-001`）
- **会社A（仕訳日記帳 汎用形式）**: 正式変換は未完了（FORMAL READY 0）
- **弥生対応全体は完了ではない**: Windows 画面は未対応で、操作は CLI と private の確認シートで行う

| 段階 | 会社A（仕訳日記帳 汎用形式） | 会社B（弥生インポート形式） |
|---|---|---|
| 仕訳 / 行 | 2,514 / 7,232（12か月） | 80 / 86（1か月） |
| 厳密な読み込み・共通の行の意味 | 2,514 / 2,514 | 80 / 80 |
| JDL科目一覧の読込 | 読込済み（科目99・補助289。同名2組・同名補助2組は選択不可として除外） | 読込済み（科目91・補助0） |
| 会社設定（Tax Context） | 確定済み（2026-11-03）。JDL補助名9件は取込欄（全角10字）を超えるため「選択不可の補助」として記録（使える補助は280件。親科目は補助必須のまま） | 確定済み（private store、税抜・原則・一括比例・端数 売上/仕入とも切捨て） |
| 端数処理（Human転記） | 売上 切上げ / 仕入 四捨五入 | 売上 切捨て / 仕入 切捨て |
| 現在のブロッカー | HUMAN 2,514（科目・補助・税区分・摘要の確認）。SYSTEM_EVIDENCE 8（決算7・形2。他の形の不足は確認後に表に出る） | 0（確認シート35行を反映済み） |
| JDLに入らない情報 | 付箋 2 | 部門 34・生成元 35・付箋1 35（同じ35仕訳）。JDLへは出さず監査記録に残す扱い（Human確認が必要）。完全保持は宣言しない |
| SYSTEM_EVIDENCE（素直な候補・登録済みEvidenceを反映、2026-11-05） | 147仕訳（Humanが各税の自然な候補を確認し、振替伝票入力行数16を入力した仮定。レイアウト未観測76・税の配置未観測60・80%経過措置の税額11）。ほかに16行制約30・未解決（控除不可2・決算7）9 | 0（2026-11-03 実機で 6122売上 と 対象外2D2C を確認） |
| 正式READY | 0 | **80/80**（HUMAN 0・SYSTEM_EVIDENCE 0・SYSTEM_IMPLEMENTATION 0） |
| 正式CSV・実機往復 | 未実施 | **PASS**（2026-11-03。80/80仕訳・86/86行、既知正規化454セルのみ、監査記録104値 PASS）。部門・生成元・付箋1は監査記録で保全するため、完全保持ではない |

明示税額は「JDLがそのまま保持する」と「JDLが会社の端数設定で計算し直す」のどちらでも同じ値になる場合だけ通す（明示税額 = 切捨て値 = 対象会社の端数処理の値）。端数処理が未設定なら HUMAN。0877 の実機では切捨て値が保持されたが、その会社の端数設定が記録されていないため、保持か再計算かは未確定（[仕様](../design/yayoi_journal_report_source.md#端数処理と明示税額2社)）。

会社Aの合成JDL target probeは、[3D3C](../../tests/evidence/e2e/yayoi_buddies_3d3c_sales10/README.md) と [4D4C](../../tests/evidence/e2e/yayoi_buddies_4d4c_sales10/README.md) の課税売上10%について、実Import・同期間再Export・既存strict比較を各ケースPASSした（計2仕訳・7行、unexpected 0）。**弥生source→formal outputのEvidenceではない**。元データに同じ借貸行数・税側/税identityの構造候補は計154仕訳（3D3C 96、4D4C 58）。うち96仕訳は現在の仮評価でshapeのみが表示されるが、shapeを認めた後に複数課税行のgapが顕在化し得る。Human対応、target科目/補助、exact tax signatureも未確定。端数依存などが表示される残り58仕訳を含め、154仕訳をREADYへ加算しない。現在の正式READYは0、production Evidence registryも未変更。

会社Aの [Evidenceキャンペーン](yayoi_buddies_evidence_campaign.md) 第1回（2026-11-05、検証用複製）: 合成probe A1〜A3 の58ケースがケース別 strict PASS、重複0（[記録](../../tests/evidence/e2e/yayoi_buddies_campaign_session1/README.md)）。**振替伝票入力行数16行以内の会社Aでは、16行の伝票はCSV取込できるが、17行以上は取込で拒否される**（`EVID-YAYOI-JDL-35-5-BUDDIES-VOUCHER-ROW-LIMIT-16-001`、この会社・この設定に限る）。元データの16行超30仕訳は、この設定のままでは1伝票として取り込めない（自動分割・設定変更はしない）。CSV取込の明示税額は会社の端数設定と異なる値でも保持された。輸出売上・軽減8%・80%経過措置はJDL画面で表現を観測（第2回で取込往復）、控除不可と決算仕訳は表現未確認で保留。production registry・READYは未変更。

第2回（2026-11-05）: 輸出売上（課区「輸出売」）・軽減8%（仕　入／軽減8%／内税）・80%経過措置（仕　入／10%免80／内税）の合成probe 6ケースが strict PASS（[記録](../../tests/evidence/e2e/yayoi_buddies_campaign_session2/README.md)）。キャンペーン全体の再計算（Humanが自然な候補を確認した仮定、件数のみ）: 2,514仕訳のうち、既存Evidenceで技術条件なし992、**実機Evidenceはそろい本体実装待ち1,432**、Evidenceのないまれな形51（35種類・16行以内）、控除不可・決算 未解決9、16行制約30。課税売上10%の1,040仕訳と非課税売上の16仕訳は、Humanが検証済みの科目（売上 6121・6131・6181・9251、非課税売上 9111）へ対応付けた場合に限る。全仕訳で科目・補助・税区分などのHuman確認は残る。正式READYは0のまま。

**本体への反映（2026-11-05）**: 上の実機Evidence 66ケース（既存の3D3C・4D4C＋キャンペーン64）を、会社設定の範囲を限って本体に登録した（[設計と結果](yayoi_buddies_evidence_campaign.md#7-本体への反映実装済み2026-11-05)）。範囲 = JDL IBEX 出納帳35.5・税抜・原則課税・一括比例配分・端数処理 売上=切上げ／仕入=四捨五入・**振替伝票入力行数16（Humanが会社設定から入力した値）**。範囲外（別の端数処理・別の行数・行数未入力）には適用しない。既存のMF/ACTのEvidenceは先に判定され、通れば従来どおり（MF 482 READY・出力SHA 2本、ACT 80/80・往復は不変）。新しい税の書き方（輸出売上・軽減8%・80%経過措置）は完全一致した弥生の識別名だけが候補で、Humanの確認が必須。控除不可・決算仕訳は未確認のまま。明示税額は観測した（側・税・関係・科目）の組だけ許可。振替伝票入力行数は会社設定に保存（確認済みのときだけ書く）し、超過する仕訳は正式変換前にHumanの判断として止める（自動分割しない）。会社Aの現在の保存設定は変更していないため、行数上限は未入力で、本物の診断は変わらずHUMAN 2,506・HUMAN+SYSTEM_EVIDENCE 8・READY 0。

**第3回（2026-11-06、実機取得・反映済み）**: 合成Probe 7ファイル（93仕訳・471行）を実機で取込・再Export。構造70・端数税額5ケースが strict PASS し、registryは141ケースになった。Humanが自然な候補を確認した仮定での JDL Evidence不足は **147 → 0**（16行制約30・控除不可/決算9は残る）。摘要は CP932 64バイトまで（確認した文字種）JDLが保持し、64バイト超は**黙って切り詰める**ことを確認。摘要の確認待ちは 248件（205仕訳）→ 0。正式READYは0のまま（Human確認が残る）（[詳細](yayoi_buddies_evidence_campaign.md#96-実機結果と反映2026-11-06)）。

**新規JDL科目（2026-11-07、実機取得・反映済み）**: 2026-11-06に追加した売上・仕入科目7コードの12ケースが strict PASS。registry 141→153ケース。新コード由来の技術的Evidence不足 1,108→0（Human確認の仮定での試算。正式READYは0のまま）。3科目規則は印字された税の既定設定が同じ科目に限定した（[詳細](yayoi_buddies_evidence_campaign.md#11-新規jdl科目の実機evidence2026-11-07)）。

**2026-11-07（補助・形・科目別税額）**: 確認画面の「形が未検証」をMF専用の数え方から正式判定と同じ構造ルールへ修正（会社Aは602→行数16入力時2）。Probe 6ファイル・35仕訳を実機にImportし、同日再Exportを取得。補助省略は引き続き不可。過去のローカル診断ではREADY 157仕訳だったが、現在のWindows設定の正式READYではない（[詳細](yayoi_buddies_evidence_campaign.md#12-補助のある親科目形の表示残る科目別evidence2026-11-07)）。

**2026-11-07 補助・税額・構造の実機往復結果**: TAX15の15ケースとSTRUCT6の6ケースがstrict PASSし、scope限定registryは153→174ケース。補助保持は2 PASS・1 CHANGED、補助名称のみは2 CHANGED、3141補助空欄と1551/3141補助0000はImport拒否。補助名称のみを安全な変換法として有効化していない。ケース別の[記録](../../tests/evidence/e2e/yayoi_buddies_subtax_20260719/README.md)を参照。保存済みローカルCompanySettingと新masterの再構成が重複identity検証で停止した件は、アプリ外の再構成で科目を略名称で識別したのが原因（1311と1314の略名称が同じ）。アプリの経路では停止しない。

**2026-11-07 再診断（Windows設定のコピー、`tools/yayoi_formal_rediagnosis.py`）**: 正式READY **157**（保存設定のまま。最新PDFの再読込でも変化なし・context検証PASS）。行数16入力で493、22親科目を親科目のみで1,419、残り補助30種類を決めれば2,473（試算。正式READYではない）。174ケース化で科目別税額のEvidence不足 35→2仕訳、構造 22→2仕訳（STRUCT6の対象20仕訳はすべて解消）。残る2仕訳は控除不可を含む仕訳で、Humanの税区分判断待ち。技術的Evidence不足だけで止まる仕訳は0。残りは16行超30・決算7・控除不可2・付箋の方針2と補助30種類の登録判断（[詳細](yayoi_buddies_evidence_campaign.md#13-重複identityの原因最新evidenceでの再診断補助30種類2026-11-07)）。

**2026-11-07 控除不可の消費税集計（最新のWindows設定のコピー）**: 正式READY **2,475** / 2,514（16行超30・決算7・控除不可を含む2）。控除不可は技術確認済み（非仕入・税区空欄で往復一致、消費税集計で課税仕入・税額に入らない）だが、申告上の同等性は税理士確認待ちで BLOCK のまま。会社単位のSIGNOFF記録後の試算は 2,476（残る1仕訳は配置Evidence不足、1仕訳は16行超）。[詳細](yayoi_buddies_evidence_campaign.md#162-消費税集計表の前後比較と税理士確認を条件にした実装2026-11-07)

**2026-11-07 残り39仕訳**: 正式READY 2,475（変化なし）。16行超は Human承認制の伝票分割（20件が対象）を実装、第4回Probe（分割の形・非仕入B1D4）・新規補助E2E・決算仕訳の手入力比較を準備（JDL実機待ち）。試算: Probe PASS＋分割承認 2,494、＋控除不可SIGNOFF 2,497（[詳細](yayoi_buddies_evidence_campaign.md#17-残り39仕訳の技術課題2026-11-07税理士確認と並行)）

**2026-11-07 第4回実機**: SPLIT 7/7・NP 3/3 PASS（registry 184）、補助E2E PASS、決算整理仕訳はJDL出力で日付13月（取込は未確認）。正式READY 2,475（変化なし）。分割承認後 2,494、＋控除不可SIGNOFF後 2,497（試算）。残る技術課題は決算仕訳の取込確認のみ（[詳細](yayoi_buddies_evidence_campaign.md#18-第4回の実機結果と反映2026-11-07)）

**2026-11-07 決算整理（13月）**: 取込で決算整理区分が保たれることを実機確認（CLOSING_IMPORT_PRESERVED）。本決5件を日付YYYY13DDで出力するよう実装し、**正式READY 2,480**。分割承認後 2,499、＋控除不可SIGNOFF後 2,502（試算）。7531（3行）は追加Probe待ち、中決3605はBLOCK（[詳細](yayoi_buddies_evidence_campaign.md#19-決算整理仕訳13月の取込と実装2026-11-07)）

**2026-11-07 決算 B1C2（7531）**: 実機PASS（CLOSING_IMPORT_PRESERVED）。本決6件すべて対応し **正式READY 2,481**。分割承認後 2,500、＋控除不可SIGNOFF後 2,503（試算）。残る決算は中決3605のみ

**2026-11-08 振替伝票入力行数64・中間決算**: 64行設定は実機未確認のため、会社を64にすると全仕訳BLOCK（`VOUCHER_ROW_LIMIT_SETTING_UNVERIFIED`）。**正式READY 2,481（変化なし）**。16行超30仕訳のうち物理行64以内は27、Probe全PASSで26仕訳が解消見込み（試算 2,507〜2,508、＋分割承認 2,509。控除不可は64では止めたまま）。第5回Probe（13ファイル＋fallback、上限は物理行と片側明細を区別）実機待ち。控除不可は64に引き継がない。中決3605はJDL実機でしか確認できず、画面調査の手順とProbeを用意（[詳細](yayoi_buddies_evidence_campaign.md#20-振替伝票入力行数64行以内2026-11-08実機待ち)）

**2026-11-09 控除不可の承認は仕訳単位**: 従来の承認は税区分identity単位で、同じidentityの別取引（565と3558）や将来の仕訳にも及ぶ設計だった（承認は未取得のため実害なし）。仕訳の内容identityに紐づける形に修正し、内容変更で失効、従来形式は無効。正式READY 2,481・64行試算 2,508 不変、MF・ACT出力バイト一致（[詳細](yayoi_buddies_evidence_campaign.md#28-控除不可の承認スコープ仕訳単位と税理士の海外購入方針2026-11-09)）。

**2026-11-09 控除不可3仕訳のBLOCK依存関係（シミュレーション、保存なし）**: 3仕訳の SYSTEM_EVIDENCE 4種（形・複数課税行・会社端数の税額・税区分の組合せ）は、控除不可の明細が未確定であることから派生したもので、メモリ上の試算SIGNOFFでは消える。16行: SIGNOFF後は 565・3558 にBLOCKが残らず、425 は伝票分割の承認だけが残る（分割後の形は検証済み）。以前の「565はB1D4でBLOCK」は第4回NP PASSで解消済み。64行: 控除不可の技術Evidenceが範囲外のため、税理士判断だけでは3仕訳とも変換できない。新しいJDL Probeは不要（16行運用の場合）。正式READY 2,481／64行試算 2,508 は不変（[詳細](yayoi_buddies_evidence_campaign.md#27-控除不可3仕訳のblock依存関係と税区分確認uiの品質確認2026-11-09)）。

**2026-11-07 READY 157→0 調査**: 現在のWindows設定ではCLI・GUI経路とも正式READY 157/2,514のまま。0は、科目承認0件の古い設定（repo内 `data/private/yayoi_store`）を読んだ場合に再現（[詳細](yayoi_buddies_evidence_campaign.md#14-正式ready-1570-の調査2026-11-07)）。診断に設定の識別情報と理由別の対処を追加。判定は緩和していない。

**2026-11-07 Windows 税設定保存失敗（build aa7945e）**: 原因は、下書き状態の確認画面が「名称が取込欄に入らない補助」を選択肢に出し、その承認が税設定の確定時に使用不可へ分けられて整合チェックに失敗したこと。確認画面と確定処理を同じ集合にし、使用不可を指す承認だけを未確認に戻して保存できるようにした。診断は、税設定が下書きの間は仕訳構造・税を「未評価」と表示（602は旧フォールバックの数字）。修正後の設定コピーでは正式READY 998（行数16入力で2,472の試算）。実環境AppDataは未変更。[詳細](yayoi_buddies_evidence_campaign.md#15-windowsで税設定を保存できなかった問題2026-11-07build-aa7945e)

## 弥生 会社A Pilot（2026-11-10）

数字・判定の要約。手順は [pilot_e2e_plan.md](pilot_e2e_plan.md)、実機記録は [JDL実機検証履歴](jdl_real_evidence_log.md)。顧客の値は書かない。上の「弥生 → JDL（2026-11-04 時点）」の会社A行は当時の記録で、現在の正式READYは [PROJECT_STATUS.md](PROJECT_STATUS.md) 第1章。

| | Pilot-1 | Pilot-2 |
|---|---|---|
| 対象 | 2025-12-01〜12-30 | 2026-05-01〜05-29 |
| 仕訳 / 明細 | 207 / 465 | 174 / 434 |
| 正式READY（保存済み16行） | 207/207 | 174/174 |
| 実機Import・再Export | **実施済み**（2026-11-10） | **実施済み**（2026-11-10） |
| 欠落・重複・余分 | 0 / 0 / 0 | 0 / 0 / 0 |
| 説明できない差分 | 0 | 0（半角3個の1行は追加Evidenceで説明） |
| 非保持情報（親科目のみの補助） | 171項目・95仕訳、利用者確認済み・監査PASS | 137項目・70仕訳、利用者確認済み・監査PASS |
| 摘要末尾空白 | JDLが45行（44伝票）で削除。Evidence登録済み、**許容判断は未記録** | JDLが48行（44伝票）で削除（半角1×33・半角2×14・半角3×1）。半角3個は追加Evidence（`...PILOT2-DESCRIPTION-TRAILING-SPACE-REMOVED-001`）。**許容判断は未記録で、Pilot-1の判断は適用しない** |
| 正式判定 | **`NORMALIZATION_ACCEPTANCE_PENDING`** | **`NORMALIZATION_ACCEPTANCE_PENDING`** |

会社Aの正式READYは2,479/2,514（記録日 2026-11-11。現在値は [PROJECT_STATUS.md](PROJECT_STATUS.md) §1。伝票1240の税額0円を `EXPLICIT_TAX_ZERO_UNVERIFIED` でBLOCK。BLOCK 35。2026-11-10は負の金額の仕訳7519をBLOCKに訂正して2,480）。READYのみ変換で2,479仕訳・6,100行を出力できる（全件移行ではない。除外35件は未移行）。端数のある金額に書いた税額0は、FLOOR等の実機Evidence（いずれも税額>0）では許可しない（関係 `ZERO`、未登録）。

Pilot-1（45行）・Pilot-2（48行）を実機E2E PASSにする条件は、税理士による摘要末尾空白の許容判断を、それぞれの入力・再Exportファイルと対象明細に紐づけて記録することだけ（JDLの再操作は不要）。許容後の判定名は `PASS_WITH_ACCEPTED_NORMALIZATION`。

**2026-12-05 会社単位の許容（実装のみ。許容判断は未記録）**: 往復ごとの記録に加え、税理士が会社単位で一度だけ許容を記録できる経路を追加（`tools/jdl_description_trailing_space_company_policy.py` で記録し、`yayoi_roundtrip_check --company-policy` / `yayoi_migration_tracker final --company-policy` に渡す）。許容は会社ID・Evidenceのscope・**名前を挙げたEvidenceエントリとその空白の並び**に紐づき、後から追加したEvidenceは対象外（新しい判断が必要）。記録には記録者・税理士名・参照・日付・明示の確認フラグが必須で、自動では作られない。記録が無い、または内容が一致しない（他社・改ざん・範囲外）場合は従来どおり `NORMALIZATION_ACCEPTANCE_PENDING`。行単位の記録（`--record-out`）は往復ごとに従来どおり残す。Evidence・registry・正式READY・各判定は不変。

## 網羅表（2026-12-05）

MF・freee・JDL の論点ごとの取得状況（取れている／いま取れる／取れない）と、共通Probeセットでの取得計画は [evidence_coverage_matrix_20261205.md](evidence_coverage_matrix_20261205.md)。この文書の判定は変えていない。

2026-12-05 夜: 共通Probeセットを freee（37仕訳）と MF（無料枠の上限で3仕訳のみ登録、残りは読み込み可否まで）に取り込んだ。結果は [evidence_collection_20261205_freee_mf.md](evidence_collection_20261205_freee_mf.md)。変換先 freee の税区分 5 つ（共対・非対・控80・控70・非課仕入）を実機確認済みにし、freee・MF への書き出しは摘要の改行で止めるようにした。MF→JDL・弥生→JDL・JDL の判定は変えていない。

同日夜: freee の2つ目のテスト事業所（税込経理・簡易課税）でも同じプローブを確認した。税込経理でも明示した税額はそのまま 1 行に入り、簡易課税の事業所でも本則の税区分名が黙って受け付けられる（事業区分は運べない）。結果は [evidence_collection_20261205_freee_taxincl_simplified.md](evidence_collection_20261205_freee_taxincl_simplified.md)。判定は変えていない。

2026-12-08 夜: freee の残り（E6）を Chrome で取った（[tests/evidence/freee_e6_t1/README.md](../../tests/evidence/freee_e6_t1/README.md)）。振替伝票と手動以外の登録方法（自動で経理・請求書・口座振替・家事按分・減価償却）の新CSV、開始残高（仕訳帳には出ない）、勘定科目のファイル取込、簡易課税の行ごとの事業区分（課売上N → 弥生 簡売N・JDL 課区 6N・ミロク 業種 N）を観測した。判定・件数は変えていない。

2026-12-10: 弥生会計 Next（無料体験、架空の検証用データ。一般課税 比例配分・税抜（内税）・切り捨て）に、JDL→弥生の検証用出力（6仕訳・10行。単一行・2行と4行の複合・10%/軽減8%/対象外・端数のある明示税額・摘要半角64桁）を取り込み、Next の書き出し（デスクトップ向け25列）と `check-yayoi` で一致を確かめた（`EVID-YAYOI-NEXT-TARGET-IMPORT-20261210-T1-001`、[記録](../../tests/evidence/yayoi_next_target_t1/README.md)）。違いは付箋の列が `0` → 空欄になるだけ。クラウド向け・他社製品向けの書き出しは27列（後ろに空の2列）。変換先「弥生」は検証用のまま（デスクトップ版・オンライン未確認）。判定・件数は変えていない。同日 T2（`EVID-YAYOI-NEXT-TARGET-IMPORT-20261210-T2-001`、[記録](../../tests/evidence/yayoi_next_target_t2/README.md)）: 手で作った観測用7仕訳（未登録の科目・補助、非課売上、非課仕入、輸出売上、課対仕入内10%区分80%、摘要65桁）も取り込めて書き出しが一致。未登録の科目・補助は取込時に人が「追加」か「置換」を選ぶ画面が出る。Next は摘要65桁を切らなかった（デスクトップ版の公式説明とは違うので、書き出しは64桁超を止めたまま）。伝票No. は Next の続き番号に振り直される。T3（`EVID-YAYOI-NEXT-SOURCE-EXPORT-20261210-T3-001`、[記録](../../tests/evidence/yayoi_next_target_t3/README.md)）: 取引先・部門・仕訳メモ・付箋・本決算を取込・書き出し。クラウド向け27列の後ろ2列は借方・貸方の取引先名（公式説明どおり）で、Next は売掛金などの補助科目から取引先を自動で付ける。デスクトップ向け25列では取引先名が消える。弥生インポート形式の読み取りは27列も読むようにした（取引先名が補助科目と違えば取引先として渡し、JDL への書き出しは止まる）。T4（`EVID-YAYOI-NEXT-TAX-SETTINGS-20261210-T4-001`、[記録](../../tests/evidence/yayoi_next_target_t4/README.md)）: 消費税設定を簡易課税、税込・個別対応・四捨五入に変えて取込・書き出し（設定は元に戻した）。簡易にすると種別なしの売上に弥生が既定の事業区分を付ける、税込事業所の書き出しは税額がすべて0、税込のときに税額空欄で入れた課税仕入は税抜に戻しても税額0のまま、とわかった。どれも税の判断に関わるので、変換で止めるか人に選ばせる案はレビューに出してから。判定・件数は変えていない。同日、Next の書き出しを変換元（`--from yayoi_next`、コマンドだけ。画面の入力元には出していない）にした。読む税区分は T1・T2・T4 で取込・書き出しを確かめた名前だけ（canonical_tax `YAYOI_NEXT`）。税込の書き出しと、課税の行で税額0の仕訳はファイル全体を止める。

2026-12-06 未明: JDL のエビデンス用会社 0002 で共通Probe（26仕訳）と freee→JDL の検証用 3仕訳を取り込み、再出力した（[tests/evidence/coverage_jdl_pc3/README.md](../../tests/evidence/coverage_jdl_pc3/README.md)）。JDL は CP932 の IBM 拡張文字（髙・﨑・ⅲ）を黙って「・」にするので、JDL への書き出しは摘要にこれらの文字があれば止めるようにした（JDL-OUT-DESCRIPTION-CHARACTER）。実データ（MF 482件・弥生）にこれらの文字があると READY が減る可能性があり、Reo の PC の非公開テストで確認が必要。

同日: JDL に設定の違うエビデンス用会社 0003（税込・個別対応）・0004（簡易課税）・0005（端数 四捨五入）を作り、同じデータを取り込んだ（[tests/evidence/coverage_jdl_pc3_settings/README.md](../../tests/evidence/coverage_jdl_pc3_settings/README.md)）。税込経理の会社は税額なしの形だけ、簡易課税の会社は売上の課区「売N種」だけを受け付ける。JDL への書き出しの対象は引き続き税抜・原則の会社だけで、判定は変えていない。Reo の PC の全テスト（2063 件）は実データ系を含めて通過（失敗 1 件は Windows の改行の不具合で PR 35 で修正済み）。弥生 会社A は 2026-12-06 に確認し、PR #34 の前後で READY 2,479・除外 35 のまま（IBM 拡張文字で止まった仕訳 0 件）。

2026-12-06 午前: JDL の個別対応方式では用途区分を課区（仕　入／仕非売／仕共通 など）で CSV に書けて書き出しにも出ること、振替伝票「64行以内」の会社では 17 行の伝票が入ることを確認した（[tests/evidence/coverage_jdl_pc3_more/README.md](../../tests/evidence/coverage_jdl_pc3_more/README.md)）。判定は変えていない。

## Evidence policy

- 最高水準は、実JDL Importと同期間re-exportのstrict semantic comparison
- Evidenceはroute、shape、科目・補助、税Context等のexact scopeに限定
- 確認済みcanonical normalizationだけを許容し、raw diffも残す
- unexpected diffとsilent lossを許容しない
- source、master、Contextの意味ある変更は影響範囲を再評価
- unknown、stale、Evidence不足はfail-closed

## Route status

| Route | Status | Boundary |
|---|---|---|
| JDL→JDL | `VERIFIED_BY_REAL_IMPORT`, frozen | 1,158 journals / 1,271 rows。実Import PASS。会計判断reviewとbatch re-export strict comparisonは未完了 |
| MF→JDL READY batch | `VERIFIED_BY_REAL_IMPORT_AND_REEXPORT` | 13 journals / 14 rows、P01-P07、unexpected diff 0、silent loss 0 |
| MF→JDL 482 dataset | 上の Canonical current state を参照 | **FULL 482 REAL E2E COMPLETE**（FY2026-05・FY2027-05 とも real round-trip VERIFIED） |
| freee→JDL | 変換ツール（`tools/convert_journals.py`・変換画面）では**試行版**として JDL 出力あり。診断（freee_diagnosis）の正式READYは 0、実データの往復は未実施 | freee側の実出力を観測しただけ（E4・E5B第1回・第2回 2A/2B・E5C。E5Cは安全側で登録し、税区分ごとの消費税の行・控除行のある取引は引き続き停止）。税抜経理の仮払・仮受消費税の行は特定しても停止（JDLでの表し方は未決定）。JDL実機の往復なし。2026-12-05: 消費税の行は「本体の行に戻す」と決定（Reo）、`tools/convert_journals.py --from freee --to jdl` の経路と `check-jdl` を追加。2026-12-06: その出力（架空3仕訳）を JDL 0002 に取り込み再Exportが一致（`EVID-FREEE-JDL-TARGET-IMPORT-20261206-T2-001`）→ 変換ツールでは**試行版**。診断（freee_diagnosis）の正式READYは0のまま。詳細は [docs/research/freee_journal_csv_public_spec.md](../research/freee_journal_csv_public_spec.md) §5・§8〜§10・§12〜§13 |
| 弥生→JDL | 会社B（インポート形式）は `VERIFIED_BY_REAL_IMPORT_AND_REEXPORT`。会社A（仕訳日記帳 汎用形式）のformal routeは未検証 | 会社B 80仕訳の全件往復 PASS。会社Aは合成target 3D3C/4D4Cのみ実機往復PASS、Human mappingとsource→formal E2Eは未完了。上の弥生の節を参照 |

### JDL の会社設定 × 経路（2026-12-08 時点のコード）

JDL へ書き出す経路は2つあり、書き出しのコードも別です（MF→JDL は移行の画面 `adapters/output/jdl/preflight.py`・`application/moneyforward_profile_setup.py`、freee・JDL・弥生→JDL は変換画面 `adapters/output/jdl/journal_import.py`）。書ける JDL の会社の設定がそろっていないので、ここに並べます。どちらかを変えたらこの表も直してください。表の「書ける／一部の税区分だけ／書けない」は `PYTHONPATH=src python3 -m accounting_converter.tools.jdl_company_route_table` が今のコードを呼んで出す答えと同じかを、テスト（`tests/test_jdl_company_route_table.py`）が確かめます（括弧書きの説明は人が書く）。MF→JDL の列は、会社の設定が通る行では、よく使う7つの税区分の試し仕訳（1対1、補助なし、架空）を画面と同じ道すじ（科目一覧の読込 → 設定の保存 → 書き出し）で1件ずつ通し、全部出力できたら「書ける」、一部なら「一部の税区分だけ」、1件も出なければ「書けない」です（2026-12-08、全体レビュー。税込の会社で売上などが止まっていたのに「書ける」と書いていた）。

| JDL の会社の設定 | 実機で確かめた会社 | MF→JDL（移行の画面） | freee・JDL・弥生→JDL（変換画面） |
|---|---|---|---|
| 税抜・原則・一括比例配分 | 0002、実データの会社 | 書ける（482件の実データ往復。軽減8%は 0002 の往復（`EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001`）で一致した分だけ: 仕入は科目を問わない（税のある側に補助なし）、売上は 9251・6121 だけ、複合は確かめた 2D1C の形だけ、端数が出る消費税は会社の端数処理が切捨てのときだけ） | 書ける |
| 税抜・原則・全額控除 | なし | 書けない | 書ける（一括比例と同じ課区で書く。実機未確認） |
| 税抜・原則・個別対応 | 0007 | **一部の税区分だけ**（補助のない科目の 1対1 だけ。0007 の往復（`EVID-MF-JDL-35-5-INDIVIDUAL-0007-ROUNDTRIP-001`、2026-12-13 の Reo の「足りないエビデンスは全部」の指示で1回だけ）で一致した、課税仕入・共通課税仕入・非課税対応仕入の 10%・軽減8%（課区 仕　入・仕共通・仕非売、内税。用途区分は MF の税区分名のまま運び、人が確認）、課税売上10%（売　上、外税）、非課税仕入・非課税売上、対象外。科目は税抜・一括比例と同じ科目ごとの決まり。端数が出る消費税は会社の端数処理が切捨てのときだけ。軽減8%の売上・補助のある科目・複合仕訳は理由を示して止まる） | 書ける（PR 65。用途区分は元の税区分のまま運ぶことを人が確認） |
| 税込・原則・個別対応 | 0003 | 書ける（補助のない科目は 0003 の往復（`EVID-JDL-TAX-INCLUDED-MULTIGROUP-0003-ROUNDTRIP-001`）で一致した課税仕入10%・軽減8%、課税売上10%・軽減8%（売　上）、非課税仕入、対象外。非課税売上は 0003 の往復（`EVID-MF-JDL-35-5-NONSALE-0003-ROUNDTRIP-001`、Reo の例外決定で1回だけ）で一致した受取利息 9111・雑収入 9251 だけ（ほかの科目は理由を示して止まる）。補助のある科目の売上は理由を示して止まる） | 書ける（PR 65。仕非売・仕共通は 10% だけ。用途区分は人が確認） |
| 税込・原則・一括比例配分／全額控除 | なし | **書けない** | 書ける（0011 で往復確認、EVID-FREEE-JDL-35-5-TAXINCL-LUMP-0011-ROUNDTRIP-001） |
| 税抜・簡易 | 0004 | 書ける（補助のない科目の 1対1 だけ。0004 の往復（`EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001`、Reo の例外決定で1回だけ）で一致した課税仕入10%・軽減8%、課税売上10%・軽減8%（売N種、MF の N種のまま）、非課税仕入・非課税売上、対象外。科目は税抜・一括比例と同じ科目ごとの決まり（売上は 6121・9251 など）。端数が出る消費税は会社の端数処理が切捨てのときだけ。補助のある科目と複合仕訳は理由を示して止まる。ただし仕入だけの 2D1C（借方 10%＋10% か 軽減8%＋10% の順、貸方は対象外の1行、どの行も補助なし）は 0004 の往復（`EVID-MF-JDL-35-5-SIMPLIFIED-2D1C-PURCHASE-0004-ROUNDTRIP-001`）で一致したので書ける） | 書ける（売上は主たる事業区分の売N種） |
| 税込・簡易 | 0008 | 書ける（補助のない科目。0008 の往復（`EVID-JDL-TAX-INCLUDED-SIMPLIFIED-0008-ROUNDTRIP-001`）で一致した課税仕入10%・軽減8%、課税売上10%・軽減8%（売N種）、非課税仕入・非課税売上、対象外。補助のある科目の売上は理由を示して止まる） | 書ける（売上は主たる事業区分の売N種。0008 の消費税集計表は未確認） |

freee→JDL の**返還（返品・値引き）・貸倒**（2026-12-13、`EVID-JDL-RETURNS-BADDEBT-0002-ROUNDTRIP-001`、`tests/evidence/jdl_returns_baddebt_0002_t1`）: JDL の課区は「売上返」「仕入返」「貸　倒」（全角空白あり）。0002（税抜・原則・一括比例・切捨て）で、売上返 10%・軽減8%（外税、補助つきの 6121-0001 の借方）、仕入返 10%・軽減8%（内税、貸方）、貸倒 10%（内税、借方）を取り込み、再Exportと消費税集計表（返品・値引き／対価の返還等／課税分貸倒の欄）が一致。書けるのはこの会社設定・形だけで、補助のない売上の科目への売上返は止める（0002 の 6121 は補助ありの科目なので補助なしではファイル全体が拒否された）。元は freee の G13（課税売返・課対仕返・課税売倒。消費税の行は売上側が借方の仮受消費税、仕入側が貸方の仮払消費税。消費税の行の科目コード 181・361 は **推定（外れたら止まる）**: G13 の写しにコードを残さず、freee の体験が終わって取り直せないため、E5B と同じ科目として置いた。違うコードの行は入力元で TAX_ROW_ACCOUNT_UNOBSERVED で止まる）。MF・弥生 Next の返還・貸倒はまだ止まる。

MF→JDL（税込・簡易）で、簡易課税の MF の事業者の書き出し（売上の税区分名に事業区分が付く `課税売上 10% 五種` など）は、税区分の確認の候補を**元の事業区分のまま**の売N種にします（2026-12-08、`tests/evidence/mf_simplified_source_t1`。JDL 側は 0008 で売一種〜売六種を 10%・軽減8% とも仕訳ごとに確認済み）。主たる事業区分には寄せません。返還・貸倒の事業区分つきの名前は今までどおり人の確認です。税抜・簡易（0004）も同じく元の事業区分のままの売N種にします（0004 で売五種・売二種を確認）。

freee・JDL・弥生→JDL（変換画面）の端数処理（2026-12-13）: JDL は送った消費税をどの端数設定でもそのまま保持する（0005 四捨五入／四捨五入 `tests/evidence/coverage_jdl_pc3_settings` §4、0009 売上切上げ／仕入四捨五入 `tests/evidence/mf_jdl_0009_manufacturing_rounding`）。そこで、税抜・原則・一括比例配分の会社では端数処理「四捨五入」「売上切上げ・仕入四捨五入」も、元の税額が会社の端数処理での計算と一致する行だけ書く（違えば止める）。ほかの会社の設定・経過措置（免80・免70）・税率の混ざった複合仕訳は、これまでどおり切捨てだけ。2026-12-13 に freee 元の 5仕訳を 0009 に取り込み、書き出しが一致（`EVID-FREEE-JDL-35-5-ROUNDING-0009-ROUNDTRIP-001`、`tests/evidence/freee_jdl_rounding_0009_t1`）。なお JDL の会社の仕入税額控除は個別対応・一括比例の2つだけで、「全額控除」という設定はない（2026-12-13、0010 作成時）。

太字は、同じ JDL の会社なのに経路によって書ける範囲が違うところです（2026-12-06 全体レビュー。個別対応の行は PR 65 のマージ後の状態）。

MF→JDL（税抜・原則・一括比例配分）で、税のある側の科目に補助があるとき（PR 113、2026-12-07）: 書けるのは、0002 の往復で一致した **借方の課税仕入10%（内税）** と **貸方の課税売上10%（外税）**（`EVID-MF-JDL-35-5-TAX-SIDE-SUBACCOUNT-0002-ROUNDTRIP-001`）、それに **貸方の課税売上 軽減8%（外税）**（`EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001`、6121-0001 で一致）、**借方の課税仕入 軽減8%（内税）は 8621 だけ**（`EVID-MF-JDL-35-5-REDUCED8-SUBACCOUNT-8621-0002-ROUNDTRIP-001`、8621-0001 で一致、2026-12-09）です。どの科目に書けるかは科目ごとの決まりのまま（課税売上10% は 6121・9251、軽減8% の売上も 9251・6121 だけ）、補助コードは問いません。ほかの税区分（非課税など）や 8621 以外の科目の軽減8%仕入で税のある側に補助がある仕訳は、理由を示して止まります。

## Key Evidence IDs

| ID | Status / scope |
|---|---|
| `EVID-JDL-TO-JDL-REAL-BATCH-1158-IMPORT-001` | 実JDL Import。再Export strict比較は未取得 |
| `EVID-MF-JDL-REAL-READY-BATCH-13J-ROUNDTRIP-001` | MF 13-journal real round-trip |
| `EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-BATCH-001` | 税抜・原則課税・一括比例配分方式の限定P01-P07 batch |
| `EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P05-8471-3181-SUB0001-001` | P05 exact subaccount variant |
| `EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P07-8481-3181-SUB0001-001` | P07 exact subaccount variant |
| `EVID-MF-JDL-35-5-1D2C-REAL-ROUNDTRIP-001` | exact 1D2C / 2-row real Import and re-export; output preflight/serializer connected |
| `EVID-MF-JDL-35-5-OUTPUR-8471-1111-ROUNDTRIP-001` | 対象外仕入target blank/0の1D1C限定実機往復 |
| `EVID-MF-JDL-35-5-OUTPUR-COMPOUND-TAX-001` | 対象外仕入11 compoundのtax interaction、exact scope |
| `EVID-MF-JDL-35-5-OUTPUR-4D6C-ROUNDTRIP-001` / `...5D7C...` / `...5D8C...` | 3形状のgrouping・行順を各exact scopeで検証 |
| `EVID-MF-JDL-35-5-OUTPUR-ROW-DESC-ROUNDTRIP-001` | 同じ11件の127行別摘要保持 |
| `EVID-MF-JDL-35-5-NONPUR-8571-1311-SUB0002-001` | 非課税仕入 8571→1311/0002 の1D1C実機往復（0876）。3181/0001と合わせ実482件の非課税仕入10/10 |
| `EVID-MF-JDL-35-5-2D1C-PURCHASE10-ROUNDTRIP-001` / `...2D3C...` / `...10D9C...` / `...SALES10-ROUNDING-6121...` / `...SALES10-9251...` | 0877 final batch、5 case別strict PASS |
| `EVID-MF-JDL-35-5-TAX-SIDE-SUBACCOUNT-0002-ROUNDTRIP-001` | MF→JDL 課税側に補助がある3仕訳（借方 仕　入/10%/内税、貸方 売　上/10%/外税、両側補助）を 0002 で往復、一致 3/3（2026-12-07、Reo の例外決定で1回だけ）。許すのは一致した課区×側だけ、科目の決まりは今のまま。[README](../../tests/evidence/mf_jdl_tax_side_subaccount_t1/README.md) |
| `EVID-MF-JDL-35-5-SIMPLIFIED-2D1C-PURCHASE-0004-ROUNDTRIP-001` | MF→JDL 税抜・簡易（0004）の仕入だけの 2D1C を2仕訳（軽減8%＋10%、10%＋10%）往復、一致（2026-12-10、Reo の例外決定で1回だけ。税額 160/100/303/100 切捨てのまま）。許すのはこの形と並びだけ、どの行も補助なし。[README](../../tests/evidence/mf_jdl_batch_20261209/README.md) |
| `EVID-MF-JDL-35-5-NONSALE-0003-ROUNDTRIP-001` | MF→JDL 税込・原則・個別（0003）の貸方 非課税売上（課区 非売上、税区・方法・税は空欄）を 9111・9251 の補助なし 1対1 で2仕訳往復、一致（2026-12-10、Reo の例外決定で1回だけ。集計表の非課税売上 +8,333）。許すのはこの2科目だけ。[README](../../tests/evidence/mf_jdl_batch_20261209/README.md) |
| `EVID-MF-JDL-35-5-MANUFACTURING-ROUNDING-0009-ROUNDTRIP-001` | MF→JDL 税抜・原則・一括比例、製造原価 使用・売上切上げ・仕入四捨五入の会社 0009 で、会社の端数で計算した税額の 10%・軽減8% 仕入・売上と、製造原価 7241・7481・7651 の 10% 仕入、7241 の軽減8% 仕入を補助なし 1対1 で往復、一致 10/10（2026-12-10、Reo の例外決定で1回だけ）。JDL は送った税額を計算し直さない。[README](../../tests/evidence/mf_jdl_0009_manufacturing_rounding/README.md) |
| `EVID-MF-JDL-35-5-PAYROLL-WITHHOLDING-0009-ROUNDTRIP-001` | MF→JDL 税抜・原則・一括比例（0009、売上切上げ・仕入四捨五入）で、給与 1対3（8321 / 3271×2・1311、すべて対象外）、源泉 1対2（8681 課税仕入10% / 3271・1311、税 10,000 と 5,001＝四捨五入）、9261 支払利息の非課税仕入 1対1 を往復、一致 4/4（2026-12-10、Reo の例外決定で1回だけ）。許すのは 1対3 はすべて対象外、1対2 は借方1行だけ課税仕入10%、どの行も補助なし・取引先なし。非課税仕入は 8571・9261 だけ。[README](../../tests/evidence/mf_jdl_0009_payroll_withholding/README.md) |
| `EVID-MF-JDL-35-5-MIXED-SALES-EXPORT-0009-ROUNDTRIP-001` | MF→JDL 税抜・原則・一括比例（0009、売上切上げ）で、売上 1対2（1311 / 6121 売上10%外税＋6121 売上軽減8%外税、税 100・80 と 101・247）と 輸出売上 1対1（6121 課区 輸出売、税区・方法 空欄、税 0）を往復、一致 3/3（2026-12-10、Reo の例外決定で1回だけ）。開けたのは売上の混在だけ（この順・6121・補助なし・取引先なし、端数は今の会社の端数の決まりどおり）。輸出売上は 2026-12-11 に開けた（6121 の 1対1、補助なし・取引先なし、消費税 0 を書く。往復した行と1文字も違わないことをテストで固定）。[README](../../tests/evidence/mf_jdl_0009_mixed_sales_export/README.md) |
| `EVID-MF-JDL-35-5-REDUCED8-SUBACCOUNT-8621-0002-ROUNDTRIP-001` | MF→JDL 借方 仕　入/軽減8%/内税 を 8621-0001（補助つき）に入れる2仕訳を 0002 で往復、一致 2/2（2026-12-09、Reo の例外決定で1回だけ、1,080→80・3,334→246 切捨て）。許すのは 8621 だけ、補助コードは問わない。[README](../../tests/evidence/mf_jdl_batch_20261209/README.md) |
| `EVID-FREEE-JOURNAL-CSV-REAL-EXPORT-20261115-001` | freee E4: テスト事業所の実出力4形式（振替伝票6件、税込経理）。freee側の観測のみ、JDL実機なし |
| `EVID-FREEE-JOURNAL-CSV-REAL-EXPORT-20261122-E5B1-001` | freee E5B第1回: 同じ事業所の実出力4形式（8仕訳10行、税込経理・一般課税一括比例）。2D1C・2D2C・軽減8%・控80/控70・取引の登録（手動）を観測。外税は未取得。freee側の観測のみ、JDL実機なし |
| `EVID-FREEE-JOURNAL-CSV-REAL-EXPORT-20261122-E5B2A-001` | freee E5B第2回 2A: 税抜経理に変更した後、既存のE5B-01〜08を同じ期間で新CSVだけ再出力。8仕訳10行→18行（各仕訳に仮払・仮受消費税の行、税金額は全側空欄）。2Bと合わせて解析器に登録（消費税の行の特定に使用、正式READYは0のまま）。freee側の観測のみ、JDL実機なし |
| `EVID-FREEE-JOURNAL-CSV-REAL-EXPORT-20261122-E5B2B-001` | freee E5B第2回 2B: 税抜経理でE5B-09・10を新規登録し4形式を出力（2仕訳、期間 2026-11-20〜11-21）。新CSVの消費税の行は2Aと同じ構造。旧CSVは消費税の行と通常の明細を区別できない。JDL形式は消費税の行が本体と同じ課区・税区、弥生形式は税込1行＋税額。freee側の観測のみ、JDL実機なし |
| `EVID-FREEE-JOURNAL-CSV-REAL-EXPORT-20261205-E5C1-001` | freee E5C C1: 同じ事業所（税抜経理・一括比例）で7仕訳を登録し、新CSV・旧CSV（各Shift_JIS/UTF-8）・JDL・弥生・ミロク形式の7本を出力（2026-12-01〜12-07）。3行以上の複合、10%と8%（軽）の混在（消費税の行が税区分ごとに2行）、端数、輸出売上、外税（取引の登録）、控除行のある取引を観測。振替伝票のマイナス・0円行は登録不可。解析器へ登録済み（spec §13。E5C-02・07b の配置は未登録のまま停止）。freee側の観測のみ、JDL実機なし |
| `EVID-FREEE-JOURNAL-CSV-REAL-EXPORT-20261205-E5C2-001` | freee E5C C2: 課税方式を個別対応方式に変更後、3仕訳（課対仕入10%・共対仕入10%・非対仕入10%）を登録し5形式を出力（2026-12-08〜12-10）。解析器へ登録済み（spec §13）。freee側の観測のみ、JDL実機なし |
| `EVID-FREEE-JDL-TARGET-IMPORT-20261206-T2-001` | freee（新CSV・税抜経理、合成3仕訳）→ JDL（`tools/convert_journals.py`、消費税の行は本体に戻す）の出力を JDL 0002（税抜・一括比例・切捨て）に取込み、再Exportを `check-jdl` で照合して一致（[README](../../tests/evidence/freee_to_jdl_t2/README.md)） |
| `EVID-JDL-FREEE-TARGET-ROUNDTRIP-20261205-T3-001` | JDL→freee（`tools/convert_journals.py`）の出力を freee テスト事業所に取込み・読み戻し、4仕訳5行が一致（[README](../../tests/evidence/jdl_to_freee_t3/README.md)）。JDL側は30列仕様どおりの合成CSV（JDL実機なし）。変換先 freee の Evidence で、JDL target の Evidence ではない |
| `EVID-MF-TARGET-WRITER-IMPORT-20261205-T2-001` | JDL→MF（`tools/convert_journals.py`、端数 切り捨て）の出力を MF テスト事業所に取込み、仕訳4件5行と、消費税集計の増分（MF が計算した税額）が元の税額と一致（[README](../../tests/evidence/mf_target_writer_t2/README.md)）。JDL側は合成CSV（JDL実機なし）。変換先 MF の Evidence |
| `EVID-YAYOI-MF-TARGET-IMPORT-20261205-T3-001` | 弥生→MF（`tools/convert_journals.py`、端数 切り捨て）の出力を MF テスト事業所に取込み、取込直前・直後の消費税集計の差分で、MF の税額が弥生の税額と一致（3仕訳、[README](../../tests/evidence/yayoi_to_mf_t3/README.md)）。弥生側は合成ファイル |
| `EVID-MF-JDL-35-5-REAL-482-FY2026-05-FULL-ROUNDTRIP-001` | 実データFY2026-05の378件 full real round-trip（0878） |

## 482-journal dataset（判定の根拠）

- 判定: 完全一致Evidence優先、なければ [capability composition](../design/mf_tax_capability_composition.md)
- 再計算: `tools/mf_formal_readiness.py`、期別出力: `tools/mf_formal_output_by_period.py`、実機比較: `tools/mf_full_e2e_compare.py`（いずれも保存済み設定を変更しない）
- Human設定（保存済み設定を直接確認、2026-10-31）: 税6項目 `USER_CONFIRMED`（Evidence ID付き）、普通預金・売掛金の補助なし→まとめ先補助、摘要置換66件（未解決0）、取引先方針確認済み。Optional検出83仕訳はすべて確認済みの摘要置換で解消。
- Human が解決する mapping と、開発側の Evidence 待ちを UI・support で混同しない。Evidence 待ちを Human の追加確認で解決させない。

2026-12-06 昼: 0003（原則・税込・個別）で、書き出しの税込 profile と同じ形の 28 仕訳（税区分・日付を混ぜたもの）を1ファイルで取り込み、書き出しで一致した（[tests/evidence/jdl_taxincl_multigroup/README.md](../../tests/evidence/jdl_taxincl_multigroup/README.md)）。税込 profile だけの組み合わせは、並べ方と日付を問わず1ファイルに書き出せるようにした（EVID-JDL-TAX-INCLUDED-MULTIGROUP-0003-ROUNDTRIP-001）。ただし原則課税の 0003 では、税込の対応表の売上の課区「売一種」がファイルごと拒否され、「売　上」なら通る。売上の課区の対応は未変更で、別に判断する。

同日: 原則課税の会社への税込の書き出しは、売上の課区を「売　上」にした（0003 の実機、および税抜・原則の会社でも「売一種」が拒否されていることによる）。原則以外の会社は従来の「売一種」のままで、簡易課税の事業区分ごとの課区（売N種）は 税込・簡易 の会社での実機確認のあとに対応する。以前に「売一種」で確定した税込の対応表は、書き出しの前に止まるので確認し直しが必要。

同日午後: 簡易課税・税込のエビデンス用会社 0008（第一種）を作り、売一種〜売六種・仕入・非課税・対象外の 34 仕訳が1ファイルで入り書き出しで一致、「売　上」は拒否されることを確認した（[tests/evidence/jdl_taxincl_simplified/README.md](../../tests/evidence/jdl_taxincl_simplified/README.md)）。簡易課税・税込（主たる事業区分を確認済み）の会社へも税込の書き出しを通し、売上の課区は主たる事業区分の「売N種」を候補にして人が確認する（EVID-JDL-TAX-INCLUDED-SIMPLIFIED-0008-ROUNDTRIP-001）。仕訳ごとに事業区分が違う場合の振り分けは税務判断のため自動では行わない。

## Known target constraint

JDL IBEX 出納帳35.5の30列仕様モデルでは借方・貸方補助名称が10文字です。別製品/versionへ一般化しません。長いMF補助名称はそのまま保持できない場合があり、target short-name mappingとHuman確認が必要です。fuzzy auto-confirmは禁止です。

## Core implementation concepts

- **CompanySetting**: source/target形式とcurrent profileを束ねる会社単位設定
- **JDL master**: 使用可能な科目・親子関係の観測情報
- **Human confirmation**: 会計判断を伴うmapping/policyの明示確認
- **Tax Context**: JDL version、課税区分、税込/税抜、課税方式等
- **Evidence registry**: 実機確認済みexact scope
- **Formal preflight**: mapping、Evidence、保持、shape、staleを出力前に判定
- **READY/BLOCKED**: 全条件が揃った場合だけformal outputを許可
- **Atomic output**: blockerがあればpartial outputを作らない
- **Master diff / impact-based stale**: 無関係な変更で全mappingを失効させない
- **Action owner**: `HUMAN`、`SYSTEM_EVIDENCE`、`SYSTEM_IMPLEMENTATION`を分離
