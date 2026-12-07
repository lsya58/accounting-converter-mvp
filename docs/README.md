# ドキュメント案内

最終更新: 2026-10-31

## 製品・利用者向け

- [製品概要](product/製品概要.md)
- [操作ガイド](product/操作ガイド.md)
- [対応状況](product/対応状況.md)
- [実績と検証結果](product/実績と検証結果.md)
- [制限事項と対応外条件](product/制限事項と対応外条件.md)
- [よくある質問](product/よくある質問.md)
- [パイロット導入ガイド](product/パイロット導入ガイド.md)
- [はじめての取込 かんたん手順（MF→JDL・紙1枚）](product/はじめての取込_かんたん手順.md)
- [パイロット記録シート（当日の記録・5分の質問・同意）](product/パイロット記録シート.md)
- [パイロット1号で最初の取込までできるか（準備・事前の質問・記録）](operator/pilot_office_readiness.md)
- [パイロット1号の前に: 画面の使いやすさと配布の方法](operator/pilot_ux_and_distribution_review.md)
- [サポートと障害対応](product/サポートと障害対応.md)
- [開発ロードマップ](product/開発ロードマップ.md)

## LP・営業

- [LP Content](marketing/lp_content.md): 公開用コピーの正本。検証済み表現と制約を含む
- `product/LP・営業資料たたき台.md`、`product/lp_product_brief.md`: 過去の企画資料。現行の数値・主張には使用しない

## 開発・Evidence・運用

- [Current Evidence Status](development/current_evidence_status.md): **現在地の唯一の正本**（READY数、実機往復の状態、残りのcritical path）。他の文書の件数より優先
- [Evidence-driven 開発ワークフロー](development/mf_jdl_evidence_driven_workflow.md): 進め方と判断基準。AI coding agent向けの手順を含む
- [JDL実機検証履歴](development/jdl_real_evidence_log.md): 実機操作の履歴。Humanへ依頼する前に確認
- [Capability composition 設計](design/mf_tax_capability_composition.md): Evidenceを組み合わせて出力可否を決める方式
- [弥生「仕訳日記帳」汎用形式](design/yayoi_journal_report_source.md): 弥生の実データの形式・列の扱い・税と金額の観測
- [JDL→Money Forward の判断記録](design/jdl_to_mf_decision.md): 逆方向を今は作らない理由と、代わりに進めるJDL出力の入力元非依存化
- [共通変換エンジン（E0〜E4）](design/conversion_platform_engine.md): 現行エンジンの構造、共通モデルの拡張、freee診断試作、次の変換方向の比較
- [freee 仕訳帳CSV 調査記録](research/freee_journal_csv_public_spec.md): 公開情報と実出力Evidence（旧29列・新97列・JDL9列・弥生25列）で分かったこと・未検証のこと・次のProbe
- `design/`: 設計と実装境界
- `research/`: 調査時点の観測・履歴。現在値は上記statusを優先
- `tests/evidence/`: privacy-safeなEvidence原本
- [Windows Release Checklist](operator/windows_release_checklist.md)

履歴資料は削除していません。日付の古いcoverage値やprobe計画は、その時点の記録であり、現在の製品状態を示すものではありません。
