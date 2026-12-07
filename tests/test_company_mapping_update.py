from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from accounting_converter.adapters.input.moneyforward import MONEYFORWARD_OBSERVED_HEADER
from accounting_converter.application.company_mapping_update import (
    CompanyMappingUpdateService,
    PARENT_ONLY_SELECTION,
    blank_subaccount_rejection_evidence_id,
)
from accounting_converter.application.moneyforward_description_replacement import (
    MF_DESCRIPTION_REPLACEMENT_POLICY,
)
from accounting_converter.domain.conversion_profile import ConversionProfile
from accounting_converter.domain.mapping import (
    DEFAULT_SUBACCOUNT_SOURCE_VALUE,
    MappingKey,
    MappingStatus,
    MappingType,
    MappingValue,
    SubaccountPolicy,
)
from accounting_converter.infrastructure.company_setting_store import CompanySettingStore
from accounting_converter.infrastructure.conversion_profile_store import ConversionProfileStore
from accounting_converter.infrastructure.jdl_account_pdf_draft import JdlAccountPdfDraftStore
from accounting_converter.profiles.known_formats import jdl_ibex_cashbook_official_journal_import_schema_definition, moneyforward_cloud_journal_export_observed_schema


class _Extractor:
    def extract_pages(self, _path):
        return (
            "科 目 一 覧\n1\n勘定科目 略名称 使用 課区 税区 入力 固変 比率 説明\n"
            "  1001- 架空科目A  借A ○\n"
            "  -0001 架空補助A  借\n"
            "  2001- 架空科目B  借B ○\n"
            "  -0002 架空補助B  借\n",
        )


class _NoSubaccountExtractor:
    def extract_pages(self, _path):
        return (
            "科 目 一 覧\n1\n勘定科目 略名称 使用 課区 税区 入力 固変 比率 説明\n"
            "  1001- 架空科目A  借A ○\n",
        )


class CompanyMappingUpdateTests(unittest.TestCase):
    def test_blank_subaccount_rejection_evidence_is_parent_scoped(self) -> None:
        self.assertEqual(
            blank_subaccount_rejection_evidence_id("1551", 9),
            "EVID-JDL-35-5-BLANK-SUB-REJECT-1551-001",
        )
        self.assertEqual(
            blank_subaccount_rejection_evidence_id("1311", 3),
            "EVID-JDL-35-5-BLANK-SUB-REJECT-1311-001",
        )
        self.assertIsNone(blank_subaccount_rejection_evidence_id("1551", 0))
        self.assertIsNone(blank_subaccount_rejection_evidence_id("9999", 2))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        pdf = self.root / "master.pdf"; pdf.write_bytes(b"synthetic")
        self.draft = self.root / "master.json"
        JdlAccountPdfDraftStore(_Extractor()).import_pdf(pdf, self.draft)
        context_hash = hashlib.sha256(self.draft.read_bytes()).hexdigest()
        self.profiles = ConversionProfileStore(self.root / "profiles")
        now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.profiles.create(ConversionProfile(
            "profile-1", "架空設定", moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            account_mappings={"入力科目A": MappingValue("入力科目A", "架空科目A", MappingStatus.USER_CONFIRMED, metadata={"target_code":"1001","target_printed_name":"架空科目A","setup_context_sha256":context_hash})},
            subaccount_context_mappings={
                MappingKey(MappingType.SUBACCOUNT,"入力補助A","入力科目A"): MappingValue("入力補助A","架空補助A",MappingStatus.USER_CONFIRMED,parent_account="入力科目A",metadata={"target_code":"0001","output_code":"0001","output_name":"架空補助A"}),
                MappingKey(MappingType.SUBACCOUNT,DEFAULT_SUBACCOUNT_SOURCE_VALUE,"入力科目A"): MappingValue(DEFAULT_SUBACCOUNT_SOURCE_VALUE,"架空補助A",MappingStatus.USER_CONFIRMED,parent_account="入力科目A",metadata={"target_code":"0001","output_code":"0001","output_name":"架空補助A","subaccount_policy":SubaccountPolicy.DEFAULT_TARGET_SUBACCOUNT.value}),
            },
            created_at=now, updated_at=now,
        ))
        self.companies = CompanySettingStore(self.root / "companies", self.profiles)
        self.companies.create(company_setting_id="company-a",display_name="架空A",conversion_profile_id="profile-1",context_source=self.draft)
        self.service = CompanyMappingUpdateService(self.companies,self.profiles)

    def tearDown(self): self.temp.cleanup()

    def test_only_new_account_is_reviewed_and_confirmation_is_reused(self):
        source=self.root/"new.csv"; self._write(source, debit_account="入力科目A",debit_sub="入力補助A",credit_account="新規科目")
        review=self.service.review("company-a",source)
        self.assertEqual(
            [(i.mapping_type,i.source_value) for i in review.items],
            [("ACCOUNT","新規科目"), ("DEFAULT_SUBACCOUNT","（補助科目なし）")],
        )
        with self.assertRaises(ValueError): self.service.apply(review,{},set())
        account, default = review.items
        selections = {account.key:"架空科目B", default.key:"架空補助B"}
        self.service.apply(review,selections,set(selections))
        self.assertFalse(self.service.review("company-a",source).items)

        editable = self.service.review(
            "company-a", source, include_confirmed=True
        )
        self.assertEqual(len(editable.items), 4)
        self.assertTrue(
            all(item.exact_candidate for item in editable.items)
        )
        self.assertTrue(all(item.already_confirmed for item in editable.items))

    def test_non_roundtrip_description_requires_confirmed_exact_replacement(self):
        source = self.root / "unsafe-description.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="入力補助A",
            credit_account="入力科目A",
            description="髙橋",
        )
        review = self.service.review("company-a", source)

        self.assertEqual(len(review.descriptions), 1)
        item = review.descriptions[0]
        self.assertEqual(item.unsafe_positions, (0,))
        self.assertEqual(item.affected_journal_count, 1)
        with self.assertRaises(ValueError):
            self.service.apply(
                review, {}, set(), {item.key: "髙橋"}, {item.key}
            )

        saved_count = self.service.apply(
            review, {}, set(), {item.key: "高橋"}, {item.key}
        )

        self.assertEqual(saved_count, 1)
        self.assertFalse(self.service.review("company-a", source).descriptions)
        setting = self.companies.get("company-a")
        profile = self.profiles.get(setting.conversion_profile_id)
        mapping = profile.loss_policy_mappings[item.key]
        self.assertEqual(mapping.target_value, "高橋")
        self.assertEqual(
            mapping.metadata["policy"], MF_DESCRIPTION_REPLACEMENT_POLICY
        )

        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="入力補助A",
            credit_account="入力科目A",
            description="髙橋X",
        )
        changed = self.service.review("company-a", source)
        self.assertEqual(len(changed.descriptions), 1)
        self.assertNotEqual(changed.descriptions[0].key, item.key)

    def test_subaccount_recommendations_preserve_balance_management(self):
        receivable = self.service._subaccount_recommendation(
            "売掛金", "取引先A"
        )
        withheld = self.service._subaccount_recommendation(
            "預り金", "社会保険料"
        )
        ordinary = self.service._subaccount_recommendation(
            "普通科目", "管理値"
        )

        self.assertEqual(receivable[:3], (
            "TRADE_PARTNER_BALANCE", "A", "JDL側に補助科目を作ることを推奨"
        ))
        self.assertEqual(withheld[:3], (
            "TAX_SOCIAL_INSURANCE_BALANCE", "A", "JDL側に補助科目を作ることを推奨"
        ))
        self.assertEqual(ordinary[1:3], ("C", "Human判断が必要"))

    def test_description_replacement_rejects_length_and_cp932(self):
        source = self.root / "invalid-replacement.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="入力補助A",
            credit_account="入力科目A",
            description="髙橋",
        )
        review = self.service.review("company-a", source)
        item = review.descriptions[0]
        for replacement in ("A" * 65, "!" * 33, "🙂"):
            with self.assertRaises(ValueError):
                self.service.apply(
                    review,
                    {},
                    set(),
                    {item.key: replacement},
                    {item.key},
                )

    def test_confirmed_subset_is_saved_and_remaining_items_stay_unresolved(self):
        source = self.root / "partial.csv"
        self._write(
            source,
            debit_account="新規科目A",
            debit_sub="",
            credit_account="新規科目B",
        )
        review = self.service.review("company-a", source)
        first = next(
            item
            for item in review.items
            if item.mapping_type == "ACCOUNT" and item.source_value == "新規科目A"
        )

        saved_count = self.service.apply(
            review, {first.key: "架空科目A"}, {first.key}
        )

        self.assertEqual(saved_count, 1)
        remaining = self.service.review("company-a", source)
        self.assertNotIn(first.key, {item.key for item in remaining.items})
        self.assertIn(
            "ACCOUNT|新規科目B", {item.key for item in remaining.items}
        )

    def test_source_change_blocks_partial_save(self):
        source = self.root / "source-change.csv"
        self._write(
            source,
            debit_account="新規科目",
            debit_sub="",
            credit_account="入力科目A",
        )
        review = self.service.review("company-a", source)
        account = next(
            item for item in review.items if item.mapping_type == "ACCOUNT"
        )
        self._write(
            source,
            debit_account="別の新規科目",
            debit_sub="",
            credit_account="入力科目A",
        )

        with self.assertRaisesRegex(ValueError, "入力ファイルが変更"):
            self.service.apply(
                review, {account.key: "架空科目B"}, {account.key}
            )

    def test_empty_company_profile_reviews_first_csv_then_reuses_confirmations(self):
        now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.profiles.create(ConversionProfile(
            "profile-empty", "架空初期設定",
            moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            created_at=now, updated_at=now,
        ))
        self.companies.create(
            company_setting_id="company-empty", display_name="架空初期会社",
            conversion_profile_id="profile-empty", context_source=self.draft,
        )
        source = self.root / "first.csv"
        self._write(
            source, debit_account="入力科目A", debit_sub="",
            credit_account="入力科目A",
        )

        review = self.service.review("company-empty", source)
        self.assertEqual(len(review.items), 2)
        account = next(item for item in review.items if item.mapping_type == "ACCOUNT")
        default = next(item for item in review.items if item.mapping_type == "DEFAULT_SUBACCOUNT")
        selections = {account.key: "架空科目A", default.key: "架空補助A"}
        self.service.apply(review, selections, set(selections))

        self.assertFalse(self.service.review("company-empty", source).items)
        setting = self.companies.get("company-empty")
        updated = self.profiles.get(setting.conversion_profile_id)
        self.assertEqual(
            updated.tax_mappings["対象外"].status,
            MappingStatus.UNRESOLVED,
        )

    def test_exact_display_name_is_recommended_but_not_auto_confirmed(self):
        now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.profiles.create(ConversionProfile(
            "profile-recommendation", "おすすめ候補の架空設定",
            moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            created_at=now, updated_at=now,
        ))
        self.companies.create(
            company_setting_id="company-recommendation",
            display_name="おすすめ候補の架空会社",
            conversion_profile_id="profile-recommendation",
            context_source=self.draft,
        )
        source = self.root / "recommendation.csv"
        self._write(
            source,
            debit_account="架空科目A",
            debit_sub="",
            credit_account="架空科目B",
        )

        review = self.service.review("company-recommendation", source)
        account = next(
            item
            for item in review.items
            if item.mapping_type == "ACCOUNT" and item.source_value == "架空科目A"
        )
        self.assertEqual(account.exact_candidate, "架空科目A")
        self.assertEqual(account.recommended_reason, "表示名が一致しています")
        self.assertIn(account, review.items)

    def test_subaccount_candidates_are_limited_to_confirmed_parent(self):
        source=self.root/"sub.csv"; self._write(source,debit_account="入力科目A",debit_sub="新規補助",credit_account="入力科目A")
        review=self.service.review("company-a",source)
        item=next(i for i in review.items if i.mapping_type=="SUBACCOUNT")
        self.assertEqual(item.available_targets,("架空補助A",))
        self.assertNotIn("架空補助B",item.available_targets)
        with self.assertRaises(ValueError):
            self.service.apply(review, {item.key: "架空補助B"}, {item.key})
        self.service.apply(review, {item.key: "架空補助A"}, {item.key})
        self.assertFalse(self.service.review("company-a", source).items)

    def test_unstored_confirmed_parent_selection_exposes_only_its_subaccounts(self):
        now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.profiles.create(ConversionProfile(
            "profile-unconfirmed-parent", "未保存親の架空設定",
            moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            created_at=now, updated_at=now,
        ))
        self.companies.create(
            company_setting_id="company-unconfirmed-parent",
            display_name="未保存親の架空会社",
            conversion_profile_id="profile-unconfirmed-parent",
            context_source=self.draft,
        )
        source = self.root / "unconfirmed-parent.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="新規補助",
            credit_account="入力科目A",
        )

        review = self.service.review("company-unconfirmed-parent", source)
        account = next(i for i in review.items if i.mapping_type == "ACCOUNT")
        subaccount = next(i for i in review.items if i.mapping_type == "SUBACCOUNT")
        default = next(
            i for i in review.items if i.mapping_type == "DEFAULT_SUBACCOUNT"
        )

        self.assertEqual(subaccount.available_targets, ())
        self.assertEqual(
            subaccount.subaccount_targets_for("架空科目A"), ("架空補助A",)
        )
        self.assertEqual(
            subaccount.subaccount_targets_for("架空科目B"), ("架空補助B",)
        )
        self.assertIsNone(subaccount.confirmed_parent_target)
        self.assertNotIn(
            "架空補助B", subaccount.subaccount_targets_for("架空科目A")
        )

        selections = {
            account.key: "架空科目A",
            subaccount.key: "架空補助A",
            default.key: "架空補助A",
        }
        self.service.apply(review, selections, set(selections))
        self.assertFalse(
            self.service.review("company-unconfirmed-parent", source).items
        )

        editable = self.service.review(
            "company-unconfirmed-parent", source, include_confirmed=True
        )
        saved_subaccount = next(
            item for item in editable.items if item.mapping_type == "SUBACCOUNT"
        )
        self.assertEqual(saved_subaccount.confirmed_parent_target, "架空科目A")
        self.assertEqual(saved_subaccount.exact_candidate, "架空補助A")

    def test_changed_unstored_parent_rejects_stale_subaccount_selection(self):
        now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.profiles.create(ConversionProfile(
            "profile-parent-change", "親変更の架空設定",
            moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            created_at=now, updated_at=now,
        ))
        self.companies.create(
            company_setting_id="company-parent-change",
            display_name="親変更の架空会社",
            conversion_profile_id="profile-parent-change",
            context_source=self.draft,
        )
        source = self.root / "parent-change.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="新規補助",
            credit_account="入力科目A",
        )
        review = self.service.review("company-parent-change", source)
        account = next(i for i in review.items if i.mapping_type == "ACCOUNT")
        subaccount = next(i for i in review.items if i.mapping_type == "SUBACCOUNT")
        default = next(
            i for i in review.items if i.mapping_type == "DEFAULT_SUBACCOUNT"
        )

        with self.assertRaisesRegex(ValueError, "補助科目を確認"):
            self.service.apply(
                review,
                {
                    account.key: "架空科目B",
                    subaccount.key: "架空補助A",
                    default.key: "架空補助B",
                },
                {account.key, subaccount.key, default.key},
            )

    def test_parent_only_requires_explicit_confirmation_and_persists_by_company(self):
        pdf = self.root / "master-no-sub.pdf"
        pdf.write_bytes(b"synthetic")
        draft = self.root / "master-no-sub.json"
        JdlAccountPdfDraftStore(_NoSubaccountExtractor()).import_pdf(pdf, draft)
        context_hash = hashlib.sha256(draft.read_bytes()).hexdigest()
        now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.profiles.create(ConversionProfile(
            "profile-parent-only", "親科目のみの架空設定",
            moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            account_mappings={
                "入力科目A": MappingValue(
                    "入力科目A", "架空科目A", MappingStatus.USER_CONFIRMED,
                    metadata={
                        "target_code": "1001",
                        "target_printed_name": "架空科目A",
                        "setup_context_sha256": context_hash,
                    },
                )
            },
            created_at=now,
            updated_at=now,
        ))
        self.companies.create(
            company_setting_id="company-parent-only",
            display_name="親科目のみの架空会社",
            conversion_profile_id="profile-parent-only",
            context_source=draft,
        )
        source = self.root / "parent-only.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="入力補助A",
            credit_account="入力科目A",
        )
        review = self.service.review("company-parent-only", source)
        item = next(i for i in review.items if i.mapping_type == "SUBACCOUNT")
        self.assertFalse(
            any(i.mapping_type == "DEFAULT_SUBACCOUNT" for i in review.items)
        )
        self.assertTrue(item.parent_only_available)
        self.assertEqual(item.available_targets, ())
        self.assertEqual(
            item.blocker_code,
            "MF-SUBACCOUNT-USER-CONFIRMATION-REQUIRED",
        )
        with self.assertRaises(ValueError):
            self.service.apply(review, {item.key: PARENT_ONLY_SELECTION}, set())

        self.service.apply(
            review,
            {item.key: PARENT_ONLY_SELECTION},
            {item.key},
        )

        self.assertFalse(self.service.review("company-parent-only", source).items)
        setting = self.companies.get("company-parent-only")
        profile = self.profiles.get(setting.conversion_profile_id)
        mapping = profile.subaccount_context_mappings[item_key := MappingKey(
            MappingType.SUBACCOUNT, "入力補助A", "入力科目A"
        )]
        self.assertEqual(mapping.target_value, "")
        self.assertTrue(mapping.is_resolved)
        self.assertEqual(
            mapping.metadata["subaccount_policy"],
            SubaccountPolicy.PARENT_ONLY_CONFIRMED.value,
        )
        other_company_mapping = self.profiles.get(
            "profile-1"
        ).subaccount_context_mappings[item_key]
        self.assertEqual(other_company_mapping.target_value, "架空補助A")
        self.assertNotEqual(
            other_company_mapping.metadata.get("subaccount_policy"),
            SubaccountPolicy.PARENT_ONLY_CONFIRMED.value,
        )

    def test_parent_only_is_blocked_when_jdl_parent_has_subaccounts(self):
        source = self.root / "sub-parent-only.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="新規補助",
            credit_account="入力科目A",
        )
        review = self.service.review("company-a", source)
        item = next(i for i in review.items if i.mapping_type == "SUBACCOUNT")
        self.assertFalse(item.parent_only_available)
        with self.assertRaisesRegex(ValueError, "補助科目が設定"):
            self.service.apply(
                review,
                {item.key: PARENT_ONLY_SELECTION},
                {item.key},
            )

    def test_blank_source_subaccount_requires_explicit_default_and_persists(self):
        profile = self.profiles.get("profile-1")
        self.profiles.update(replace(
            profile,
            subaccount_context_mappings={
                key: value
                for key, value in profile.subaccount_context_mappings.items()
                if key.source_value != DEFAULT_SUBACCOUNT_SOURCE_VALUE
            },
        ))
        source = self.root / "default-subaccount.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="",
            credit_account="入力科目A",
        )

        review = self.service.review("company-a", source)
        item = next(
            item for item in review.items
            if item.mapping_type == "DEFAULT_SUBACCOUNT"
        )
        self.assertEqual(item.parent_account, "入力科目A")
        self.assertEqual(item.available_targets, ("架空補助A",))
        with self.assertRaises(ValueError):
            self.service.apply(review, {item.key: "架空補助A"}, set())

        self.service.apply(review, {item.key: "架空補助A"}, {item.key})
        self.assertFalse(self.service.review("company-a", source).items)
        setting = self.companies.get("company-a")
        saved = self.profiles.get(setting.conversion_profile_id)
        mapping = saved.subaccount_context_mappings[
            MappingKey(
                MappingType.SUBACCOUNT,
                DEFAULT_SUBACCOUNT_SOURCE_VALUE,
                "入力科目A",
            )
        ]
        self.assertEqual(mapping.target_value, "架空補助A")
        self.assertEqual(
            mapping.metadata["subaccount_policy"],
            SubaccountPolicy.DEFAULT_TARGET_SUBACCOUNT.value,
        )

    def test_blank_source_needs_no_review_when_confirmed_target_has_no_subaccounts(self):
        pdf = self.root / "blank-no-sub.pdf"
        pdf.write_bytes(b"synthetic")
        draft = self.root / "blank-no-sub.json"
        JdlAccountPdfDraftStore(_NoSubaccountExtractor()).import_pdf(pdf, draft)
        context_hash = hashlib.sha256(draft.read_bytes()).hexdigest()
        now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.profiles.create(ConversionProfile(
            "profile-blank-no-sub", "補助なしの架空設定",
            moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            account_mappings={
                "入力科目A": MappingValue(
                    "入力科目A", "架空科目A", MappingStatus.USER_CONFIRMED,
                    metadata={
                        "target_code": "1001",
                        "target_printed_name": "架空科目A",
                        "setup_context_sha256": context_hash,
                    },
                )
            },
            created_at=now,
            updated_at=now,
        ))
        self.companies.create(
            company_setting_id="company-blank-no-sub",
            display_name="補助なしの架空会社",
            conversion_profile_id="profile-blank-no-sub",
            context_source=draft,
        )
        source = self.root / "blank-no-sub.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="",
            credit_account="入力科目A",
        )

        review = self.service.review("company-blank-no-sub", source)

        self.assertFalse(review.items)

    def test_blank_source_default_coexists_with_explicit_source_mapping(self):
        source = self.root / "mixed-subaccounts.csv"
        rows = [
            ["1","2026/10/14","入力科目A","","","","対象外","","100","入力科目A","","","","","対象外","100","架空摘要A","",""],
            ["2","2026/10/15","入力科目A","入力補助A","","","対象外","","100","入力科目A","入力補助A","","","","対象外","100","架空摘要B","",""],
        ]
        with source.open("w", encoding="cp932", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n", quoting=csv.QUOTE_ALL)
            writer.writerow(MONEYFORWARD_OBSERVED_HEADER)
            writer.writerows(rows)
        saved = self.profiles.get(
            self.companies.get("company-a").conversion_profile_id
        )
        self.assertIn(
            MappingKey(MappingType.SUBACCOUNT, "入力補助A", "入力科目A"),
            saved.subaccount_context_mappings,
        )

    def test_mapping_update_forks_shared_profile_for_company_isolation(self):
        self.companies.create(
            company_setting_id="company-b",
            display_name="架空B",
            conversion_profile_id="profile-1",
            context_source=self.draft,
        )
        source = self.root / "isolated.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="新規補助",
            credit_account="入力科目A",
        )
        review = self.service.review("company-a", source)
        item = next(i for i in review.items if i.mapping_type == "SUBACCOUNT")

        self.service.apply(review, {item.key: "架空補助A"}, {item.key})

        self.assertNotEqual(
            self.companies.get("company-a").conversion_profile_id,
            "profile-1",
        )
        self.assertEqual(
            self.companies.get("company-b").conversion_profile_id,
            "profile-1",
        )
        self.assertNotIn(
            MappingKey(MappingType.SUBACCOUNT, "新規補助", "入力科目A"),
            self.profiles.get("profile-1").subaccount_context_mappings,
        )

    def test_tax_only_requirement_is_persisted_unresolved_then_reused(self):
        source = self.root / "tax-only.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="入力補助A",
            credit_account="入力科目A",
        )

        review = self.service.review("company-a", source)

        self.assertFalse(review.items)
        self.assertEqual(review.tax_categories, ("対象外",))
        self.service.ensure_tax_requirements(review)
        setting = self.companies.get("company-a")
        profile = self.profiles.get(setting.conversion_profile_id)
        self.assertEqual(
            profile.tax_mappings["対象外"].status,
            MappingStatus.UNRESOLVED,
        )
        self.assertEqual(review.tax_category_counts, (("対象外", 1),))
        self.assertEqual(
            self.service.review("company-a", source).tax_categories,
            ("対象外",),
        )
        self.profiles.update(
            replace(
                profile,
                tax_mappings={
                    "対象外": MappingValue(
                        "対象外", "", MappingStatus.USER_CONFIRMED
                    )
                },
            )
        )
        self.assertFalse(
            self.service.review("company-a", source).tax_categories
        )

    def test_saved_mappings_can_be_reviewed_without_source_csv(self):
        review = self.service.review_saved("company-a")

        self.assertIsNone(review.source_path)
        self.assertEqual(
            [(item.mapping_type, item.exact_candidate) for item in review.items],
            [
                ("ACCOUNT", "架空科目A"),
                ("DEFAULT_SUBACCOUNT", "架空補助A"),
                ("SUBACCOUNT", "架空補助A"),
            ],
        )
        self.assertTrue(all(item.already_confirmed for item in review.items))
        selections = {item.key: item.exact_candidate for item in review.items}
        self.service.apply(review, selections, set(selections))
        self.assertEqual(len(self.service.review_saved("company-a").items), 3)

    def test_confirmed_runtime_context_uses_in_flow_review_and_save(self):
        context = self.root / "confirmed-context.json"
        payload = {
            "schema_version": "1",
            "product": "JDL IBEX 出納帳",
            "version": "35.5",
            "account_master": [
                {
                    "mapping_value": "科目甲",
                    "target_master_code": "1001",
                    "target_name": "科目甲",
                    "target_formal_name": "科目甲",
                },
                {
                    "mapping_value": "科目乙",
                    "target_master_code": "2001",
                    "target_name": "科目乙",
                    "target_formal_name": "科目乙",
                },
            ],
            "subaccounts": [],
            "departments": [],
            "tax_processing_mode": "EXEMPT",
            "department_processing_enabled": False,
            "standard_taxation_confirmed": False,
            "individual_credit_method_confirmed": False,
            "confirmation_state": "CONFIRMED",
            "provenance": "USER_CONFIRMED_RUNTIME_SNAPSHOT",
            "no_fuzzy_matching": True,
            "no_automatic_replacement": True,
        }
        context.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        context_hash = hashlib.sha256(context.read_bytes()).hexdigest()
        now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.profiles.create(ConversionProfile(
            "profile-runtime", "架空実行設定",
            moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            account_mappings={
                "入力科目A": MappingValue(
                    "入力科目A", "科目甲", MappingStatus.USER_CONFIRMED,
                    metadata={
                        "target_code": "1001",
                        "target_formal_name": "科目甲",
                        "setup_context_sha256": context_hash,
                    },
                )
            },
            created_at=now, updated_at=now,
        ))
        self.companies.create(
            company_setting_id="company-runtime",
            display_name="架空実行会社",
            conversion_profile_id="profile-runtime",
            context_source=context,
        )
        source = self.root / "runtime.csv"
        self._write(
            source,
            debit_account="入力科目A",
            debit_sub="",
            credit_account="新規科目",
        )

        review = self.service.review("company-runtime", source)
        item = next(item for item in review.items if item.mapping_type == "ACCOUNT")
        self.assertEqual(item.available_targets, ("科目甲", "科目乙"))
        self.service.apply(review, {item.key: "科目乙"}, {item.key})

        self.assertFalse(self.service.review("company-runtime", source).items)
        setting = self.companies.get("company-runtime")
        saved = self.profiles.get(setting.conversion_profile_id)
        self.assertEqual(
            saved.account_mappings["新規科目"].metadata["target_code"],
            "2001",
        )

    def test_conflicting_subaccount_identity_is_not_selectable(self):
        import json

        context = self.companies.context_path(self.companies.get("company-a"))
        payload = json.loads(context.read_text(encoding="utf-8"))
        payload["subaccounts"].append(
            {
                "parent_account_code": "1001",
                "parent_account_name": "架空科目A",
                "code": "0002",
                "name": "架空補助A",
                "evidence_scope": "PRINTED_EXPLICIT_PARENT",
            }
        )
        payload["conflict_categories"] = ["SUBACCOUNT_NAME_CONFLICT"]
        context.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        source=self.root/"conflict.csv"; self._write(source,debit_account="入力科目A",debit_sub="新規補助",credit_account="入力科目A")
        review=self.service.review("company-a",source)
        item=next(i for i in review.items if i.mapping_type=="SUBACCOUNT")
        self.assertNotIn("架空補助A", item.available_targets)

    def test_changing_confirmed_parent_drops_old_subaccount_and_saves(self):
        """確認済みの科目の行き先を変えると保存できなかった（パイロット下見 2026-12-07）."""
        from accounting_converter.adapters.output.jdl import (
            JdlAccountIdentity, JdlContextConfirmationState, JdlContextProvenance, JdlTargetContextBuilder,
        )
        from accounting_converter.adapters.output.jdl.models import JdlSubaccountIdentity
        from accounting_converter.infrastructure.jdl_target_context_loader import JdlTargetContextLoader
        from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode

        built = JdlTargetContextBuilder().build(
            target_format_identity=jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            product="JDL IBEX 出納帳", version="35.5",
            account_master=(
                JdlAccountIdentity("科目甲", "1001", "科目甲", "科目甲"),
                JdlAccountIdentity("科目乙", "2001", "科目乙", "科目乙"),
            ),
            subaccounts=(JdlSubaccountIdentity("科目甲", "補助甲", "0001", "0001", "補助甲", True, "1001", "補助甲"),),
            departments=(), tax_processing_mode=JdlTaxProcessingMode.EXEMPT,
            department_processing_enabled=False, standard_taxation_confirmed=False,
            individual_credit_method_confirmed=False,
            confirmation_state=JdlContextConfirmationState.CONFIRMED,
            provenance=JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT,
            no_fuzzy_matching=True, no_automatic_replacement=True,
        )
        context = self.root / "sub-context.json"
        context.write_text(JdlTargetContextLoader().to_json_text(built.context), encoding="utf-8")
        context_hash = hashlib.sha256(context.read_bytes()).hexdigest()
        now = datetime(2026, 10, 14, tzinfo=timezone.utc)
        self.profiles.create(ConversionProfile(
            "profile-sub", "架空補助設定",
            moneyforward_cloud_journal_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            account_mappings={
                "入力科目A": MappingValue("入力科目A", "科目甲", MappingStatus.USER_CONFIRMED, metadata={
                    "target_code": "1001", "target_formal_name": "科目甲", "setup_context_sha256": context_hash}),
                "入力科目B": MappingValue("入力科目B", "科目乙", MappingStatus.USER_CONFIRMED, metadata={
                    "target_code": "2001", "target_formal_name": "科目乙", "setup_context_sha256": context_hash}),
            },
            subaccount_context_mappings={
                MappingKey(MappingType.SUBACCOUNT, DEFAULT_SUBACCOUNT_SOURCE_VALUE, "入力科目A"): MappingValue(
                    DEFAULT_SUBACCOUNT_SOURCE_VALUE, "補助甲", MappingStatus.USER_CONFIRMED,
                    parent_account="入力科目A",
                    metadata={"target_code": "0001", "output_code": "0001", "output_name": "補助甲",
                              "subaccount_policy": SubaccountPolicy.DEFAULT_TARGET_SUBACCOUNT.value,
                              "setup_context_sha256": context_hash}),
            },
            created_at=now, updated_at=now,
        ))
        self.companies.create(company_setting_id="company-sub", display_name="架空補助会社",
                              conversion_profile_id="profile-sub", context_source=context)
        source = self.root / "sub.csv"
        self._write(source, debit_account="入力科目A", debit_sub="", credit_account="入力科目B")

        review = self.service.review("company-sub", source, include_confirmed=True)
        account = next(i for i in review.items if i.mapping_type == "ACCOUNT" and i.source_value == "入力科目A")
        self.service.apply(review, {account.key: "科目乙"}, {account.key})

        saved = self.profiles.get(self.companies.get("company-sub").conversion_profile_id)
        self.assertEqual(saved.account_mappings["入力科目A"].target_value, "科目乙")
        self.assertFalse(saved.subaccount_context_mappings)
        self.assertFalse(self.service.review("company-sub", source).items)

    def _write(self,path,*,debit_account,debit_sub,credit_account,description="架空摘要"):
        row=["1","2026/10/14",debit_account,debit_sub,"","","対象外","","100",credit_account,"","","","","対象外","100",description,"",""]
        with path.open("w",encoding="cp932",newline="") as f:
            w=csv.writer(f,lineterminator="\n",quoting=csv.QUOTE_ALL); w.writerow(MONEYFORWARD_OBSERVED_HEADER); w.writerow(row)

if __name__=="__main__": unittest.main()
