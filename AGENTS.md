# Agent instructions

Before changing code or asking a Human for JDL work, read:

1. [docs/development/mf_jdl_evidence_driven_workflow.md](docs/development/mf_jdl_evidence_driven_workflow.md) — how work is planned and judged here (goal-first, HUMAN / SYSTEM_EVIDENCE / SYSTEM_IMPLEMENTATION, composable Evidence, probe ≠ production, strict comparison). Follow its "For AI coding agents" section.
2. [docs/development/jdl_real_evidence_log.md](docs/development/jdl_real_evidence_log.md) — real JDL operations already done. Never re-request one marked `repeat_required: NO`.
3. [docs/development/current_evidence_status.md](docs/development/current_evidence_status.md) — which Evidence exists and how it is judged (and the MF→JDL 482-journal state).
4. [docs/development/PROJECT_STATUS.md](docs/development/PROJECT_STATUS.md) §1 — the ONLY place for Yayoi company A's current values (journals, formal READY, BLOCK, accountant approvals, migration status). Recompute before updating it; do not copy old counts.

Sources of truth: current company A values → PROJECT_STATUS.md §1; Evidence existence and judgement → current_evidence_status.md; real JDL operations → jdl_real_evidence_log.md. Every other count in the docs is dated history: keep it with its date, never delete it, and never present it as current. Do not mix the current formal READY with past values or with conditional (what-if) READY estimates; an estimate that has not been recomputed against the current formal READY is not a current value.

Current phase (current company A counts live only in PROJECT_STATUS.md §1; MF and Evidence status in current_evidence_status.md):

- MF→JDL Evidence acquisition is finished. Do not generate new probes.
  - One-time exception (Reo, 2026-12-07): the tax-side subaccount round trip in `tests/evidence/mf_jdl_tax_side_subaccount_t1/` (0002, 3 fictitious journals). Ran once on 2026-12-07: PASS (EVID-MF-JDL-35-5-TAX-SIDE-SUBACCOUNT-0002-ROUNDTRIP-001). Therefore the route no longer stops a journal just because the taxed side has a subaccount, but only for the matched 課区×side: debit 課税仕入10% (仕　入/10%/内税) and credit 課税売上10% (売　上/10%/外税). Which accounts may carry them stays as the current per-account rules (課税仕入10%: any account; 課税売上10%: 6121 and 9251 only). Subaccount code is not restricted. Other 課区 (軽減8%, 非課税, etc.) are not widened. No further probes from this exception.
  - One-time exception (Reo, 2026-12-08): the 軽減8% round trip in `tests/evidence/mf_jdl_reduced8_0002_t1/` (0002, 6 fictitious journals). Ran once on 2026-12-08: PASS (EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001). Therefore open only what matched: debit 課税仕入 (軽)8% (仕　入/軽減8%/内税) on any account (3 accounts matched), credit 課税売上 (軽)8% (売　上/軽減8%/外税) only on the matched accounts 9251 and 6121, the 2D1C mix only in that exact shape and combination, and explicit tax only for 切捨て companies. No further probes from this exception.
  - One-time exception (Reo, 2026-12-08 19:22 JST): the 税抜・簡易 round trip in `tests/evidence/mf_jdl_simplified_0004_t1/` (0004, 8 fictitious journals). Ran once on 2026-12-08: PASS (EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001). Therefore open only the matched 課区×side×account combinations for 税抜・簡易 companies (sales as 売N種 from MF's N種, explicit tax only for 切捨て companies). No subaccounts, no compound shapes, no 税込・簡易. No further probes from this exception.
  - One-time exception (Reo, 2026-12-09 15:53 UTC, decision card): the three packs in `tests/evidence/mf_jdl_batch_20261209/` (a: 0002 軽減8% purchase on 8621-0001; b: 0003 非課税売上 on 9111/9251; c: 0004 purchase-only 2D1C). Run each once. If one passes, open only what matched (see its README). No further probes from this exception.
- Do not re-acquire FY2026 Evidence or repeat real JDL operations 0873–0878 for the same scope.
- Do not repeat the FY2027-05 real round-trip either: it PASSED on 2026-12-05 (`EVID-MF-JDL-35-5-REAL-482-FY2027-05-FULL-ROUNDTRIP-001`); the MF 482 dataset is FULL 482 REAL E2E COMPLETE. The former sole critical path is closed; choose the next goal from current_evidence_status.md and PROJECT_STATUS.md §1 rather than from this line.
- Foundation freeze (see docs/product/開発ロードマップ.md): lifted only for Yayoi, because real Yayoi data arrived (2026-11-01). Other abstraction or renaming ahead of real need is still frozen.

- Yayoi company A (Buddies): the 2026-11-05 campaign Evidence is registered **only for one exact company scope** (`adapters/output/jdl/scoped_evidence.py`: 税抜・原則・一括比例・売上切上げ/仕入四捨五入・振替伝票入力行数16). Data table: `scoped_evidence_registry.py` (regenerate with `tools/build_scoped_evidence_registry.py`). 振替伝票入力行数 other than 16 (JDL offers 16 / 64) is in scope only after a real round is registered in `ROW_LIMIT_SCOPES` (`tools/yayoi_row64_probe.py`); until then a company set to 64 is blocked. It is tried only after the existing MF/ACT Evidence fails. Do not widen it by similarity; extend it only with new real round trips. Diagnose with `tools/yayoi_whatif_readiness.py` (scratch copy only). Formal READY plus the step-by-step what-if, with the context validated first: `tools/yayoi_formal_rediagnosis.py`. Never rebuild a JDL context outside the app's paths (JDL re-exports carry the 略名称, which is not unique). Details: docs/development/yayoi_buddies_evidence_campaign.md.

Design rule: JDL target Evidence is keyed by what JDL receives, never by the source format or source tax name (see the workflow document).

Hard rules: never auto-confirm accounting judgments; never track `data/private/`; commit or push only when asked.

Checks: `PYTHONPATH=src python3 -m unittest discover -s tests`, `PYTHONPATH=src python3 -m compileall -q src tests`, `git diff --check`, `git ls-files data/private | wc -l` must be 0.
