"""Record the tax accountant's ONCE-PER-COMPANY acceptance of the 摘要 trailing-space loss (Human only).

Instead of one acceptance per round trip (`jdl_description_trailing_space_acceptance`), the Human records once that
in this company, JDL removing the trailing runs of the named Evidence entries is acceptable. The round-trip check then
accepts such rows with `--company-policy <file>`; each round still writes its own row-level record (`--record-out`).

Nothing is decided here: the tool refuses unless the person gives every value explicitly, names each Evidence entry,
and types the confirmation flag. Evidence entries that do not apply to the company's saved JDL setting are refused.
A later Evidence entry is not covered by an earlier policy (record a new one). Never overwrites. data/private only.

  PYTHONPATH=src python3 -m accounting_converter.tools.jdl_description_trailing_space_company_policy \\
      --company-store <store> --company-id <id> --evidence-id <EVID-…> [--evidence-id …] \\
      --accepted-by <記録者> --tax-accountant <税理士> --reference <確認記録> --accepted-on YYYY-MM-DD \\
      --i-accept-trailing-space-loss --out data/private/…/trailing_space_company_policy.json
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from accounting_converter.application import jdl_description_trailing_space as trailing
from accounting_converter.infrastructure.company_setting_store import CompanySettingStore
from accounting_converter.infrastructure.conversion_profile_store import ConversionProfileStore


def write_policy(payload: dict, out: Path) -> None:
    if "data/private" not in Path(out).resolve().as_posix():
        raise SystemExit("write the company policy under data/private only")
    with Path(out).open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, indent=1) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--company-store", type=Path, required=True)
    parser.add_argument("--company-id", required=True)
    parser.add_argument("--evidence-id", action="append", required=True,
                        help="an Evidence entry the decision covers (repeat for each)")
    parser.add_argument("--accepted-by", required=True, help="the person recording the decision")
    parser.add_argument("--tax-accountant", required=True, help="the tax accountant who decided")
    parser.add_argument("--reference", required=True, help="where the decision is documented")
    parser.add_argument("--accepted-on", type=date.fromisoformat, required=True)
    parser.add_argument("--i-accept-trailing-space-loss", action="store_true",
                        help="explicit confirmation; nothing is written without it")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not args.i_accept_trailing_space_loss:
        raise SystemExit("not recorded: --i-accept-trailing-space-loss is required (the Human's explicit decision)")
    profiles = ConversionProfileStore(args.company_store / "profiles")
    resolved = CompanySettingStore(args.company_store / "companies", profiles).resolve(args.company_id)
    if not resolved.available or resolved.context is None:
        raise SystemExit("the company setting is not available")
    payload = trailing.company_policy_payload(
        company_setting_id=args.company_id, context=resolved.context, evidence_ids=args.evidence_id,
        accepted_by=args.accepted_by, tax_accountant=args.tax_accountant, reference=args.reference,
        accepted_on=args.accepted_on)
    write_policy(payload, args.out)
    print(json.dumps({"written": args.out.name, "company_setting_id": args.company_id,
                      "evidence_ids": payload["evidence_ids"], "evidence_runs": payload["evidence_runs"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
