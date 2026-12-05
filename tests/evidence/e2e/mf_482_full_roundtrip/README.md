# MF 482 full real round-trip

## FY2026-05 (378 journals): `EVID-MF-JDL-35-5-REAL-482-FY2026-05-FULL-ROUNDTRIP-001`

Status: `VERIFIED_BY_REAL_IMPORT_AND_REEXPORT`.

- Target: JDL IBEX 出納帳 35.5, company 0514 (令和8年5月31日決算), 課税 / 税抜 / 原則課税 / 一括比例配分方式, clean target (re-export contains only the imported journals; no earlier E2E or probe journals).
- Source: real MF 482-journal dataset `仕訳帳_20261009_1130.csv`, FY2026-05 part (2025-11-01〜2026-05-31), converted with the saved CompanySetting (all Human settings persisted), `tools/mf_formal_output_by_period.py`.
- Candidate: `mf_formal_jdl_FY2026-05.csv`, SHA-256 `ec2bcc3bd02aa2e31b818bcfffba3b1b4d02fe25ab87b37ca7ba5e76f4f9b90b`. 378 journals / 479 physical rows.
- Human: real JDL Import PASS; re-export of the whole fiscal year 2025-06-02〜2026-05-31 `0878`, SHA-256 `d8b5014194978970ee2a1d0c7172222baaaed55e43688d73a537f0a57a0c17df`.
- `tools/mf_full_e2e_compare.py`: strict positional PASS (ordering mismatch 0). Journals 378/378, rows 479/479, missing 0, extra 0, unexpected 0, silent loss 0. Debit = credit = 24,740,332 on both sides.
- 2,442 raw differences, all existing canonical normalizations: voucher blank→0 (479), debit/credit department code blank→0 (958), tax amount blank→0 (573), numeric subaccount zero suppression with unchanged name (432).
- Independently checked: flag, date, account, 課区/税区/税入力方法, amounts, descriptions, subaccount names and every explicit tax amount identical.
- Raw files under `data/private/mf_482_formal_output/`, not tracked.

## FY2027-05 (104 journals): `EVID-MF-JDL-35-5-REAL-482-FY2027-05-FULL-ROUNDTRIP-001`

Status: `VERIFIED_BY_REAL_IMPORT_AND_REEXPORT`.

- Target: JDL IBEX 出納帳 35.5, company 0514, next fiscal year 2026-06-01〜2027-05-31 (令和9年5月31日決算), same tax context and master as FY2026-05 (Human checkpoint), clean target (no journal in the fiscal year before the import).
- Candidate: `mf_formal_jdl_FY2027-05.csv`, SHA-256 `090f3633f5fa153f1ef2daf6f0fc9890588285ca0ec7543d8789b0187ec794fb`. 104 journals / 160 physical rows, 20260601〜20261030.
- Human (2026-12-05): real JDL Import PASS; re-export of the whole fiscal year `JDL出納帳-0514-0905-仕訳.csv`, SHA-256 `2cfcc0efac90b68881dea70b4015ae9a0ddedc51882037e4c2a4725fe4d51f98`.
- `tools/mf_fy2027_roundtrip_pack.py verify` (`tools/mf_full_e2e_compare.py`): strict positional PASS. Journals 104/104, rows 160/160, missing 0, extra 0, unexpected 0, silent loss 0. Debit = credit = 4,053,397 on both sides.
- 813 cells differ only by existing canonical normalizations.
- Raw files under `data/private/`, not tracked.

## Full 482: `FULL 482 REAL E2E COMPLETE`

FY2026-05 (`EVID-MF-JDL-35-5-REAL-482-FY2026-05-FULL-ROUNDTRIP-001`, 378 journals / 479 rows) + FY2027-05 (`EVID-MF-JDL-35-5-REAL-482-FY2027-05-FULL-ROUNDTRIP-001`, 104 journals / 160 rows) = 482 journals / 639 rows.
