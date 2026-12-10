"""まとめての確認のプレビューで、最初からチェックしてよいのは「名前が1つの JDL 科目と一致した」行だけ（全体レビュー 2026-12-08）.

- 保存済みの対応先（「再確認してください」）はチェックなしで「前回の対応先（再確認）」と出す
- JDL の科目一覧に同じ名前が2つ以上ある科目は、名前では選べないのでプレビューに出さず、説明を1行出す
- 名前（表示名・正式名称）が1つの科目と一致したときは、今までどおりチェック済み
保存時の再確認は変えない。すべて架空データ。
"""
from __future__ import annotations

import csv
import hashlib
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from accounting_converter.adapters.input.moneyforward import MONEYFORWARD_OBSERVED_HEADER
from accounting_converter.application.company_mapping_update import CompanyMappingUpdateService
from accounting_converter.application.review_bulk import SAVED_LABEL, account_bulk_row, duplicate_name_note
from accounting_converter.domain.conversion_profile import ConversionProfile
from accounting_converter.domain.mapping import MappingStatus, MappingValue
from accounting_converter.infrastructure.company_setting_store import CompanySettingStore
from accounting_converter.infrastructure.conversion_profile_store import ConversionProfileStore
from accounting_converter.infrastructure.jdl_account_pdf_draft import JdlAccountPdfDraftStore
from accounting_converter.profiles.known_formats import (
    jdl_ibex_cashbook_official_journal_import_schema_definition,
    moneyforward_cloud_journal_export_observed_schema,
)


class _Extractor:
    def extract_pages(self, _path):
        return (
            "科 目 一 覧\n1\n勘定科目 略名称 使用 課区 税区 入力 固変 比率 説明\n"
            "  1001- 架空科目A  借A ○\n"
            "  2001- 架空科目B  借B ○\n"
            "  3001- 重複科目  借重 ○\n"
            "  3002- 重複科目  貸重 ○\n",
        )


class ReviewBulkPreTickTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        pdf = root / "master.pdf"
        pdf.write_bytes(b"synthetic")
        draft = root / "master.json"
        JdlAccountPdfDraftStore(_Extractor()).import_pdf(pdf, draft)
        context_hash = hashlib.sha256(draft.read_bytes()).hexdigest()
        profiles = ConversionProfileStore(root / "profiles")
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        profiles.create(ConversionProfile(
            "profile-1", "架空設定", moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            account_mappings={
                # 前に選んだが、確認が外れた対応先（「保存済みの候補です。再確認してください」になる）
                "旧科目": MappingValue("旧科目", "架空科目A", MappingStatus.RESOLVED,
                                      metadata={"target_code": "1001", "setup_context_sha256": context_hash}),
            },
            created_at=now, updated_at=now,
        ))
        companies = CompanySettingStore(root / "companies", profiles)
        companies.create(company_setting_id="company-a", display_name="架空A",
                         conversion_profile_id="profile-1", context_source=draft)
        self.source = root / "mf.csv"
        rows = [
            ["1", "2026/10/14", "旧科目", "", "", "", "対象外", "", "100", "架空科目B", "", "", "", "対象外", "", "100", "架空", "", ""],
            ["2", "2026/10/15", "重複科目", "", "", "", "対象外", "", "100", "架空科目B", "", "", "", "対象外", "", "100", "架空", "", ""],
        ]
        with self.source.open("w", encoding="cp932", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n", quoting=csv.QUOTE_ALL)
            writer.writerow(MONEYFORWARD_OBSERVED_HEADER)
            writer.writerows(rows)
        self.review = CompanyMappingUpdateService(companies, profiles).review("company-a", self.source)
        self.items = {item.source_value: item for item in self.review.items if item.mapping_type == "ACCOUNT"}

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_saved_target_is_listed_unticked_as_reconfirm(self) -> None:
        item = self.items["旧科目"]
        self.assertEqual("架空科目A", item.exact_candidate)
        self.assertEqual("SAVED", item.recommendation_kind)
        row = account_bulk_row(0, item)
        self.assertEqual(("SAVED", SAVED_LABEL), (row.kind, row.kind_label))
        self.assertFalse(row.pre_ticked)

    def test_name_shared_by_two_jdl_accounts_is_not_offered(self) -> None:
        item = self.items["重複科目"]
        self.assertIsNone(item.exact_candidate)
        self.assertNotIn("重複科目", item.available_targets)
        # 名前が重なる科目は「コード 名前」で選べる（おすすめは出さない、2026-12-10）
        self.assertIn("3001 重複科目", item.available_targets)
        self.assertIn("3002 重複科目", item.available_targets)
        self.assertTrue(item.duplicate_name_in_jdl)
        self.assertIsNone(account_bulk_row(0, item))
        note = duplicate_name_note(self.items.values())
        self.assertIn("同じ名前の科目が複数", note)
        self.assertIn("重複科目", note)
        self.assertNotIn("旧科目", note)

    def test_name_match_to_one_account_is_still_pre_ticked(self) -> None:
        item = self.items["架空科目B"]
        self.assertEqual("架空科目B", item.exact_candidate)
        self.assertIn(item.recommendation_kind, {"NAME", "FORMAL_NAME"})
        row = account_bulk_row(0, item)
        self.assertEqual("EXACT", row.kind)
        self.assertTrue(row.pre_ticked)
        self.assertEqual("", duplicate_name_note([item]))


if __name__ == "__main__":
    unittest.main()
