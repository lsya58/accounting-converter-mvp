# 会社A BLOCK33件の解消計画（2026-11-10）

**追記（2026-11-11）: BLOCKは35件、正式READYは2,479件。** 行3461（伝票1240）を `SYSTEM_EVIDENCE:EXPLICIT_TAX_ZERO_UNVERIFIED` でBLOCKにした（端数のある売上10%の金額に書いた税額0。実機の再Exportで1になった。承認では解消せず、税理士がJDLでの扱いを決める。[記録](ready_only_windows_trial.md#72-evidence適用範囲の修正2026-11-11利用者承認)）。以下の試算はこの1件を含まない分だけ多い。

**追記（2026-11-10）: BLOCKは34件、正式READYは2,480件。** 仕訳7519（2026-07-31・本決・借方と貸方に負の金額）は、診断ではREADYだったがJDL出力が負の金額を拒否するため、診断に `HUMAN:NEGATIVE_AMOUNT` を加えてBLOCKにした（READYのみ変換の実装中に発見）。分類はC（4012と同じく弥生側の表し方を税理士と確認）。以下の表・試算は33件時点のもので、各試算から1件を引いた値が現在の見込み（16行で最大2,502、64行で最大2,508）。

顧客の摘要・金額は書かない。行＝元データの先頭行番号（アプリの仕訳ID）、伝票＝弥生の伝票No.。数字はすべて実AppDataのコピーで production の `YayoiJdlWorkflow.assess` を使って再計算した（保存設定は変更しない。試算の承認はメモリ上だけ）。

## 1. 現状（保存設定＝16行）
- 2,514仕訳、正式READY **2,481**、BLOCK **33**。
- 理由コードは延べ44件（3仕訳が複数理由）: 分割承認待ち19、16行超11、控除不可の税区分 3（各仕訳に付随するEvidenceコード計10は税区分未確定の結果で、SIGNOFFの試算では消える）、中間決算1。
- 仕訳単位（重複なし）: 分割承認待ち19／分割規則の対象外の16行超10（うち4012は負の明細）／控除不可3（425は16行超も）／中決1。

## 2. 仕訳別一覧
| 行 | 日付 | 伝票 | 形 | BLOCK理由（コード） | 16行のまま | 64行にした場合 |
|---:|---|---:|---|---|---|---|
| 425 | 2025-08-30 | 268 | 32行 32D1C | TAX_MAPPING, VOUCHER_ROW_LIMIT_EXCEEDED, EXPLICIT_TAX_COMPANY_ROUNDING_UNVERIFIED, MULTIPLE_TAXED_LINES_UNVERIFIED, SHAPE_UNVERIFIED_IN_TAX_CONTEXT, TAX_IDENTITY_NOT_COMPOSABLE | B 税理士: 伝票分割承認＋控除不可SIGNOFF（両方） | D 同上 |
| 462 | 2025-08-31 | 271 | 41行 39D2C | VOUCHER_ROW_LIMIT_EXCEEDED | E 16行では方法なし（両側複数行） | A' 64行設定の既存Evidenceで変換可 |
| 503 | 2025-08-31 | 272 | 40行 39D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 565 | 2025-08-31 | 288 | 5行 5D1C | TAX_MAPPING, EXPLICIT_TAX_COMPANY_ROUNDING_UNVERIFIED, MULTIPLE_TAXED_LINES_UNVERIFIED, SHAPE_UNVERIFIED_IN_TAX_CONTEXT | B 税理士: 控除不可の仕訳単位SIGNOFF | D 控除不可Evidenceは16行のみ（64へ引き継がない） |
| 1031 | 2025-09-29 | 418 | 50行 47D3C | VOUCHER_ROW_LIMIT_EXCEEDED | E 16行では方法なし（両側複数行） | A' 64行設定の既存Evidenceで変換可 |
| 1094 | 2025-09-30 | 419 | 44行 43D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 1287 | 2025-10-02 | 468 | 20行 11D18C | VOUCHER_ROW_LIMIT_EXCEEDED | E 16行では方法なし（両側複数行） | A' 64行設定の既存Evidenceで変換可 |
| 1739 | 2025-10-31 | 606 | 66行 65D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | B 伝票分割承認（66行＞64） |
| 1805 | 2025-10-31 | 607 | 49行 48D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 2329 | 2025-11-30 | 836 | 55行 54D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 2384 | 2025-11-30 | 837 | 43行 41D2C | VOUCHER_ROW_LIMIT_EXCEEDED | E 16行では方法なし（両側複数行） | A' 64行設定の既存Evidenceで変換可 |
| 2986 | 2025-12-31 | 1095 | 46行 44D2C | VOUCHER_ROW_LIMIT_EXCEEDED | E 16行では方法なし（両側複数行） | A' 64行設定の既存Evidenceで変換可 |
| 3032 | 2025-12-31 | 1096 | 31行 29D2C | VOUCHER_ROW_LIMIT_EXCEEDED | E 16行では方法なし（両側複数行） | A' 64行設定の既存Evidenceで変換可 |
| 3109 | 2026-01-05 | 1098 | 20行 5D16C | VOUCHER_ROW_LIMIT_EXCEEDED | E 16行では方法なし（両側複数行） | A' 64行設定の既存Evidenceで変換可 |
| 3482 | 2026-01-31 | 1213 | 33行 32D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 3558 | 2026-01-31 | 1368 | 6行 6D1C | TAX_MAPPING, EXPLICIT_TAX_COMPANY_ROUNDING_UNVERIFIED, MULTIPLE_TAXED_LINES_UNVERIFIED, SHAPE_UNVERIFIED_IN_TAX_CONTEXT | B 税理士: 控除不可の仕訳単位SIGNOFF | D 控除不可Evidenceは16行のみ（64へ引き継がない） |
| 3569 | 2026-01-31 | 1435 | 33行 32D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 3605 | 2026-01-31 | 1297 | 2行 2D2C 中決 | CLOSING_ENTRY_REPRESENTATION | D 中間決算の表現が未観測（JDL画面調査） | D 中間決算の表現が未観測（JDL画面調査） |
| 4012 | 2026-02-28 | 1434 | 73行 72D1C 負 | VOUCHER_ROW_LIMIT_EXCEEDED | C 負の借方明細（CSV取込不可）＝弥生側の修正 or 税理士方針 | C 負の借方明細（CSV取込不可）＝弥生側の修正 or 税理士方針 |
| 4117 | 2026-02-28 | 1475 | 30行 30D2C | VOUCHER_ROW_LIMIT_EXCEEDED | E 16行では方法なし（両側複数行） | A' 64行設定の既存Evidenceで変換可 |
| 4163 | 2026-02-28 | 1489 | 25行 25D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 4700 | 2026-03-31 | 1617 | 50行 49D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 4873 | 2026-03-31 | 1765 | 25行 24D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 5426 | 2026-04-30 | 1828 | 19行 18D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 5445 | 2026-04-30 | 1831 | 31行 30D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 5545 | 2026-04-30 | 1872 | 18行 5D14C | VOUCHER_ROW_LIMIT_EXCEEDED | E 16行では方法なし（両側複数行） | A' 64行設定の既存Evidenceで変換可 |
| 6075 | 2026-05-31 | 2015 | 25行 24D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 6100 | 2026-05-31 | 2046 | 22行 21D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 6594 | 2026-06-30 | 2238 | 27行 26D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 6621 | 2026-06-30 | 2239 | 36行 35D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 7246 | 2026-07-31 | 2450 | 19行 18D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 7265 | 2026-07-31 | 2451 | 65行 64D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |
| 7420 | 2026-07-31 | 2509 | 44行 44D1C | VOUCHER_SPLIT_APPROVAL | B 伝票分割承認 | A' 64行設定なら分割不要 |

A' = 64行設定（Human が会社設定とJDL会社の「振替伝票入力行数」を64にする判断）＋既存の64行Evidence（第5回・第6回）で変換可。新しいJDL Probeは不要。

## 3. 試算（すべて保存しない）
| 条件 | READY | BLOCK | 残り |
|---|---:|---:|---|
| 16行・保存設定（正式） | 2,481 | 33 | — |
| 16行＋伝票分割の承認 | 2,500 | 14 | 16行超10・控除不可3・中決1 |
| 16行＋控除不可SIGNOFF（3仕訳） | 2,483 | 31 | 565・3558だけ解消（425は16行超が残る） |
| 16行＋分割承認＋SIGNOFF | **2,503** | 11 | 16行超（両側複数行）9・4012・3605 |
| 64行・保存設定 | 2,508 | 6 | 425・565・3558・1739・3605・4012 |
| 64行＋分割承認 | **2,509** | 5 | 425・565・3558（控除不可Evidenceは16行のみ）・3605・4012 |
| 64行＋SIGNOFF | 試算不可 | — | 控除不可の技術Evidenceが16行の範囲だけ（`noncredit_approval._context_in_scope`） |

同時に最大になる設定は無い: 16行は控除不可を、64行は両側複数行の16行超を通せる。

## 4. 分類（16行のまま、仕訳単位）
- **A 既存Evidence・既存の確認済み設定だけで解消: 0件**（33件すべてに Human の判断か Evidence の不足がある）。
- **B 税理士の明示的な承認: 22件**（伝票分割19＋控除不可565・3558＋425は分割とSIGNOFFの両方）→ 2,503。
- **C 弥生データの修正・再出力: 1件**（4012。負の借方明細はCSV取込で拒否される＝`negative_probe_20261109`）。3558 は「弥生で非課仕入に修正」も選択肢（税理士回答待ち）。
- **D 新しいJDL実機Evidenceが必要: 1件**（3605 中間決算。手順書 `interim_closing_probe_20261108` 準備済み）。64行に切り替える場合は控除不可3件もD（集計表Evidenceの64行版）。
- **E 安全な変換方法が未確立: 9件**（16行のまま、両側に複数明細の16行超: 462・1031・1287・2384・2986・3032・3109・4117・5545）。64行設定なら既存Evidenceで変換可（A'）。

## 5. 摘要末尾空白（全件変換時の見込み）
元データの明細7,232行のうち、摘要末尾に空白があるのは601行。JDLへ渡るのは598行（半角1×396・半角2×190・半角3×3・全角1×9）で、すべて登録済みEvidence（Pilot-1/Pilot-2）の並びに収まる。残る3行（末尾タブ）は既存の「摘要の置換」（利用者確認済み）でJDLへ渡る前に置換される。全件変換すると、毎回この598行が許容判断待ちになる。

## 6. 次の実装（本体コードは未変更。優先順）
1. **摘要末尾空白の会社単位の扱い**（JDL操作不要・既存Evidence・全変換に効く・他社にも再利用）: 変換時に、Evidenceの範囲内の末尾空白を「JDLに残らない情報」として監査記録へ行単位で残し、税理士が一度だけ「この会社では許容」を記録できる方針（付箋1の扱いと同じ仕組み）。その後の往復照合は方針と監査記録で判定し、Pilotごとの個別記録を不要にする。方針が無ければ従来どおり NORMALIZATION_ACCEPTANCE_PENDING。（2026-12-05: 往復照合側の会社単位の許容を実装。`tools/jdl_description_trailing_space_company_policy.py`。税理士の記録は未取得。変換時の監査記録への行単位の書き出しは未実装で、行単位の記録は従来どおり往復照合の `--record-out`）
2. **READYだけの正式出力（除外一覧つき）**（JDL操作不要・2,481件を1回で変換・他社にも再利用）: いまは入力全体がREADYでないと何も出力しないので、Pilotは期間を切り出している。MFの `moneyforward_ready_batch` と同様に、BLOCK仕訳を出力せず、除外した仕訳ID・理由・件数を監査記録と画面に必ず出す（黙って除外しない）。導入の可否は税理士・利用者の判断。
3. **16行超（両側複数行）9件の扱いの決定支援**: 64行への切替（既存Evidenceで+27、ただし控除不可3件が止まる）と、両側複数行の分割規則（新しい設計＋1回の実機Probe＋税理士承認が必要）を、既存の16/64比較画面に件数で示す。新しい分割規則は実装しない（Evidence不足）。

## 7. Human の操作（必要なもの）
- 税理士: ①伝票分割ルールの承認（`tools/yayoi_voucher_split.py`、19件）②控除不可3仕訳の扱い（仕訳単位のSIGNOFF、3558は弥生修正も可）③Pilot-1・Pilot-2の摘要末尾空白の許容。
- 方針決定: 16行のまま（最大2,503）か64行へ切替（最大2,509、控除不可は別途Evidence）か。4012は弥生側の修正方針。
