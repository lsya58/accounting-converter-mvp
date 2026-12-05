# 製品化ギャップの洗い出しと会計ソフト別の進め方（2026-12-05）

この文書は 2026-12-05 時点の見立てです。件数の正本は [current_evidence_status.md](current_evidence_status.md) と [PROJECT_STATUS.md](PROJECT_STATUS.md) §1 で、ここにある件数は参照のための写しです。税・会計の判断は含みません（選択肢と推奨だけ）。

製品の目標: 会計ソフト間（MF・JDL・弥生・freee、のちにミロク等）の仕訳CSV/TXTを any-to-any で変換する。利用者は税理士事務所。価値は手軽・正確・安全。変換エンジンにAIを使わない。

## 1. 現在地（事実）

| 方向 | 状態 | 根拠 |
|---|---|---|
| MF → JDL | 482/482 正式READY。FY2026 実機往復 VERIFIED、FY2027（104仕訳）実機往復 PENDING（唯一のクリティカルパス） | current_evidence_status.md 冒頭表 |
| 弥生 → JDL | 会社B 80/80 往復PASS。会社A 正式READY 2,479／BLOCK 35、税理士承認 0、Pilot-1/2 は `NORMALIZATION_ACCEPTANCE_PENDING` | PROJECT_STATUS.md §1 |
| JDL → JDL | 1,158仕訳 実Import PASS | docs/product/対応状況.md |
| freee → JDL | DIAGNOSE_ONLY。`VERIFIED_HEADER_FINGERPRINTS` は空、InputAdapter 未登録、正式READY 0 | conversion_platform_engine.md §6、freee_journal_csv_public_spec.md §13 |
| JDL → MF | NO-GO（2026-10-31） | design/jdl_to_mf_decision.md |
| → MF／→ 弥生／→ freee | **出力アダプターが存在しない**（`adapters/output/` は jdl のみ） | `src/accounting_converter/adapters/output/` |
| 対象JDL製品 | IBEX 出納帳 35.5 のみ。Evidence は会社の税設定（税抜・原則・一括比例・端数・16行）に限定 | AGENTS.md、`adapters/output/jdl/scoped_evidence.py` |

## 2. 製品化に足りない点（優先順）

優先度は「売れる・使える状態に届くまでに必ず通る関門か」と「放置したときの損失」で決めた。

| # | 分類 | 足りない点 | 影響 | 根拠（コード・Evidence） | 解消に要るもの |
|---|---|---|---|---|---|
| 1 | 運用開始 | FY2027 の実機往復が未実施で、父親事務所のパイロットが始められない | 毎月使う期そのものが未検証。Pilot MVP の MUST 未達 | current_evidence_status.md「Remaining critical path」、開発ロードマップ Gate | Reo の JDL 実機作業（PR #2 の手順パック）。Claude が Remote Control で JDL を操作できれば代行可能 |
| 2 | 会計判断 | 税理士の判断が 0 件記録（7論点、摘要末尾空白、控除不可、伝票分割、税額0円） | 弥生 会社A が「移行完了」にならない。Pilot-1/2 が PASS にならない | PROJECT_STATUS.md §1、tax_accountant_decision_sheet_20261205.md | 税理士の回答（AIは代行しない） |
| 3 | エンジン | **変換先が JDL だけ**。any-to-any の半分（出力側）が無い | 「MF・弥生・freee どうしの変換」が売れない | `adapters/output/` に jdl のみ。jdl_to_mf_decision.md | 各ソフトの**取込仕様と再Export仕様の Evidence**（下の §4 Step T）→ 出力アダプター |
| 4 | エンジン | Evidence が「1社・1税設定」単位で、別の税設定（税込経理・簡易課税・個別対応・端数の違い）の事務所では最初から BLOCK | 外部事務所の最初のパイロットで止まる可能性が高い | 開発ロードマップ「外部事務所での最初のパイロット」、`scoped_evidence.py` | JDL の**税設定マトリクス Evidence**（検証用の空会社を設定ごとに作り、合成 Probe を一括取込・再Export） |
| 5 | エンジン | 入力元ごとの個別実装が多い（弥生専用 tools 40本以上、MF 専用の税ルート `_TAX_ROUTES`、非保持監査が `moneyforward_*`/`yayoi_*` 別キー） | 新しいソフトの追加コストが高い。保守負担 | conversion_platform_engine.md §1.2〜1.3、`src/accounting_converter/tools/` 74本 | 共通化（凍結の解除条件を満たしたとき）。freee 追加を最初の「共通の型」で作る |
| 6 | freee | freee のテスト事業所のトライアル残り約9日。無料プランは1ファイル10仕訳まで | 期限後は Evidence 取得が難しくなる | memory repo_state、freee_journal_csv_public_spec.md §12〜13 | 期限内に残りの観測（取込側も含む）を取る |
| 7 | UX | 弥生は CLI と private の確認シートが中心。freee は画面なし。画面に内部用語（READY・BLOCK・Evidence・SHA）が残る | 事務所の担当者だけで回せない（PILOT READY 未達） | ui_ux_renewal_plan.md §1.3・§8、対応状況.md | 弥生・freee の画面組み込み、文言の整理、担当者だけでの1サイクル |
| 8 | 配布 | ZIP 配布、インストーラー・コード署名・自動更新なし。SmartScreen 警告 | 外部事務所への配布で不信感・サポート負担 | windows_release_checklist.md（code signing の記載のみ）、開発ロードマップ「AFTER pilot」 | 署名証明書（有料、Reo の判断）、インストーラー、更新手順 |
| 9 | 安全・監査 | 仕組み（fail-closed、SHA 束縛、監査JSON、READY-only）は強い。足りないのは外向けの説明（データの扱い・ローカル完結・免責・バックアップからの戻し方の実施記録） | 税理士が導入を判断できない | lp_product_brief.md「データ取扱方針、利用規約、価格体系を確定」、開発ロードマップ「JDL バックアップからの戻し方を1回試す」 | 文書化と1回の実施 |
| 10 | 事業 | 価格・契約・サポート窓口・LP 公開・パイロット募集が未確定 | 有料化できない | lp_product_brief.md §価格、サポートと障害対応.md | Reo の判断（マーケティング担当の役割） |
| 11 | ドキュメント | 製品向け文書（対応状況・制限事項・ロードマップ）が 2026-10-31 のまま。freee・会社単位の許容などが未反映 | 外部に説明するときに古い情報を出す | docs/product/*.md の最終更新日 | 更新（件数は正本へのリンクのみ） |

AI が自分で解消できるもの: 3（調査・Probe 生成・出力アダプター実装）、4（Probe 生成と、Remote Control での JDL 操作）、5、6、7、11。人の判断が要るもの: 1（実機作業の許可）、2（税理士）、8（証明書の購入）、10。

## 3. 会計ソフト別の進め方

| ソフト | 入力元として | 変換先として | 次の一手 |
|---|---|---|---|
| JDL IBEX 出納帳 | JDL→JDL は実績あり | 主力。形・税literalの Evidence はソース非依存で再利用できる | FY2027 往復（#1）。**税設定マトリクス**（#4）を検証用の空会社で取り、外部事務所の税設定に先回りする |
| MF | 観測19列で実績あり | 出力なし。**2026-12-05 実機**: 取込は可能だが明示税額は渡せず（割り当て画面に税額の項目が無い）、MF が端数設定で再計算。摘要200字超は黙って切り詰め、決算整理は期末日に移動。無料プランはエクスポート不可 | 元の税額とMFの計算値が一致する仕訳だけ通す設計（fail-closed）。往復照合の手段（有料プランのエクスポート）は Reo の判断。[記録](../research/moneyforward_target_import_evidence.md) |
| 弥生 | 2形式で実績あり | 出力なし。弥生インポート形式（25列）は公式に記述あり。デスクトップ版は Reo の PC にある | 公式仕様の確定 → 検証用の弥生データで取込 Probe（Remote Control／画面操作。実データの会社は使わない） |
| freee | DIAGNOSE_ONLY（観測は E4〜E5C 済み） | 出力なし。**2026-12-05 実機**: 他社会計ソフト仕訳のインポートで「税額自動計算なし」を選ぶと**明示税額がそのまま保たれる**（切上げ値・0も保持）。税区分名は全角括弧で完全一致 | 変換先として最も素直。トライアル期限内に残りの税額モード・税込経理を観測し、出力アダプターを試作。[記録](../../tests/evidence/freee_target_import_t1/README.md) |
| ミロク・PCA・勘定奉行 ほか | 未着手 | 未着手 | 需要（パイロット申込）で順番を決め、下の手順で進める |

## 4. 新しい会計ソフトを追加する手順（オンボーディング・プレイブック）

各ステップに「誰がやるか」と「自動化できるか」を付けた。A = Claude が単独で可能、B = Claude が操作し人がログイン等を用意、H = 人の判断が必要。

### Step S（入力元として追加）

| # | 取るもの | 自動化 | 出口条件 |
|---|---|---|---|
| S0 | 需要と相手の条件（ソフト・版・税設定・仕訳の形の件数） | A（`tools/audit_private_csv.py`、科目名や金額は見ない） | 対応範囲との差分が一覧になる |
| S1 | 公開仕様（エクスポート形式・列・文字コード・税の表現）を出典付きで記録 | A（Web 調査） | `docs/research/<vendor>_*.md`。分からない欄は UNKNOWN |
| S2 | テスト会社に架空の仕訳を一括登録（ソフトの取込CSVを使う） | B（クラウド型は Claude in Chrome、デスクトップ型は Remote Control／画面操作） | 登録した仕訳の一覧と、意図した税設定の記録 |
| S3 | すべてのエクスポート形式・税設定の組合せで実出力を取得 | B | ID 付きの取得記録（取れなかった項目も記録） |
| S4 | ヘッダー指紋・列表・税の表現を観測として登録、パーサーは DIAGNOSE_ONLY | A | テストと Evidence 登録 |
| S5 | 税区分 → JDL 税の意味の候補表（確認シート） | A が候補作成、H が確認 | 税理士が確認できるシート |
| S6 | 既存 Evidence に無い形・税だけ JDL で Probe 往復 | A が Probe 生成、B が実機 | strict 比較 PASS |
| S7 | 会社スコープで PRODUCTION 化、画面組み込み、文書 | A | 正式READY が出る |

### Step T（変換先として追加）

| # | 取るもの | 自動化 | 出口条件 |
|---|---|---|---|
| T1 | 取込仕様（列・必須・文字コード・複合仕訳・税額の扱い・取込時の自動計算）を出典付きで記録 | A | UNKNOWN を残した仕様表 |
| T2 | **再Export で取込結果を確認できるか**（往復照合の手段）を確認 | A（公開情報）＋B（実機） | 照合できる項目／できない項目の一覧 |
| T3 | テスト会社に合成 Probe を取込 → 同期間を再Export → strict 比較 | A が Probe 生成、B が取込 | ケース別 PASS／CHANGED／拒否 |
| T4 | 出力アダプター（preflight は Evidence の範囲だけ通す） | A | 回帰テスト、既存出力のバイト一致 |

順番: S1/T1（公開情報）→ S2/S3（実出力）→ T2/T3（取込往復）→ S5（税理士確認）→ 実装。公開情報と実機観測が食い違えば実機を正とする。

## 5. 役割（AI の担当）

現在はタスクごとにスレッドを作る形で、常設の役職はない。作業の性質で分けると次のとおり。

| 役割 | 仕事 | 状態 |
|---|---|---|
| 実装 | 変換エンジン・画面・テスト | 稼働中 |
| Evidence 収集 | 公開仕様の調査、テスト会社での登録・出力・取込往復 | 稼働中（freee・MF） |
| 税務論点の整理 | 税理士向けの選択肢と推奨の作成（判断はしない） | 稼働中（判断シート） |
| リリース・品質 | Windows ビルド、配布物の検証、回帰 | 必要（#8） |
| マーケティング・広報 | LP、パイロット募集、価格仮説、事例 | 必要（#10）。Reo の方針が先 |
| サポート | 問い合わせ対応手順、FAQ | パイロット開始後 |

## 追記（2026-12-05 夕）: 変換の矢印を追加

`tools/convert_journals.py`（入口を1つにまとめた）で、次の矢印を追加した。詳細と条件は [convert_journals.md](../operator/convert_journals.md)。

| 方向 | 状態 | 根拠 |
|---|---|---|
| JDL → freee | 試行版。ツール出力を freee テスト事業所に取込み、4仕訳5行が一致 | `tests/evidence/jdl_to_freee_t3/` |
| 弥生 → MF、JDL → MF | 試行版（`adapters/output/moneyforward/journal_import.py`）。MF が税額を再計算するため、元の税額と MF の計算（切り捨て）が一致する行だけ通す。JDL→MF の出力を MF テスト事業所に取込み、仕訳と MF の税額が一致 | `tests/evidence/mf_target_writer_t2/` |
| MF → freee | 止める（MF エクスポートに税額なし） | `freee_target_import_t1` O5 |

`domain/canonical_tax.py` に JDL の税表現（課区｜税区｜税入力方法、一括比例の会社で実機往復済みの4つ）を追加した。
