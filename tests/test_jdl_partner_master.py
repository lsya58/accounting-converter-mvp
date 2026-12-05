import tempfile
import unittest
from datetime import date
from pathlib import Path

from accounting_converter.adapters.output.jdl import partner_master as pm

EVIDENCE = Path(__file__).parent / "evidence" / "jdl_partner_master_t1"
COMPANY = pm.JdlCompany("2", "エビデンス用テスト01", date(2027, 3, 31))
PAD = "　"


def _unpad(data: bytes) -> str:
    return data.decode("cp932").replace(PAD, "")


class JdlPartnerMasterTest(unittest.TestCase):
    def test_receivable_matches_jdl_export_except_short_name_padding(self) -> None:
        written = pm.render(pm.PartnerKind.RECEIVABLE, COMPANY, [pm.Partner("1", "架空商事テスト")])
        exported = (EVIDENCE / "export_urikake_0002.csv").read_bytes()
        self.assertEqual(_unpad(exported), written.decode("cp932"))
        # 先頭3行（コメント・空行・見出し）はバイト単位で一致
        self.assertEqual(exported.split(b"\r\n")[:3], written.split(b"\r\n")[:3])
        self.assertTrue(written.endswith(b"\r\n"))

    def test_header_lines_match_the_file_jdl_accepted(self) -> None:
        written = pm.render(pm.PartnerKind.RECEIVABLE, COMPANY, [pm.Partner("2", "架空工業テスト", "架空工業", 50000)])
        accepted = (EVIDENCE / "import_urikake_0002_accepted.csv").read_bytes()
        self.assertEqual(accepted.split(b"\r\n")[:3], written.split(b"\r\n")[:3])
        self.assertTrue(written.split(b"\r\n")[3].startswith(b'"0002","'))
        self.assertTrue(written.split(b"\r\n")[3].endswith(b",50000"))

    def test_payable_matches_jdl_export_except_short_name_padding(self) -> None:
        written = pm.render(pm.PartnerKind.PAYABLE, COMPANY, [pm.Partner("0001", "架空仕入テスト", opening_balance=30000)])
        exported = (EVIDENCE / "export_kaikake_0002.csv").read_bytes()
        self.assertEqual(_unpad(exported), written.decode("cp932"))

    def test_reiwa_year_end(self) -> None:
        self.assertEqual("令和 9年 3月31日決算", pm.reiwa_year_end(date(2027, 3, 31)))
        self.assertEqual("令和10年12月31日決算", pm.reiwa_year_end(date(2028, 12, 31)))

    def test_rejects_unsafe_input(self) -> None:
        bad = [
            [pm.Partner("1", "A"), pm.Partner("0001", "B")],      # duplicate code
            [pm.Partner("12345", "A")],                          # 5 digits
            [pm.Partner("1", "")],                               # empty name
            [pm.Partner("1", "あいうえおかきくけこさ")],          # long name without short name
            [pm.Partner("1", 'A"B')],                            # quote
            [pm.Partner("1", "A\U0001F600")],                    # not cp932
            [pm.Partner("1", "A", opening_balance=-1)],
            [],
        ]
        for partners in bad:
            with self.assertRaises(pm.PartnerMasterError, msg=partners):
                pm.render(pm.PartnerKind.RECEIVABLE, COMPANY, partners)

    def test_write_refuses_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / pm.default_file_name(pm.PartnerKind.RECEIVABLE, COMPANY)
            pm.write(pm.PartnerKind.RECEIVABLE, COMPANY, [pm.Partner("1", "架空")], path)
            with self.assertRaises(pm.PartnerMasterError):
                pm.write(pm.PartnerKind.RECEIVABLE, COMPANY, [pm.Partner("1", "架空")], path)

    def test_registration_plan_splits_csv_and_manual(self) -> None:
        plan = pm.plan_registration(
            [("売掛金", "架空A"), ("買掛金", "架空B"), ("普通預金", "架空銀行"), ("売掛金", "架空A"), ("売掛金", "架空C")],
            first_receivable_code=10, first_payable_code=None, departments=["本社"],
        )
        self.assertEqual([("0010", "架空A"), ("0011", "架空C")], [(p.code, p.name) for p in plan.receivables])
        self.assertEqual((), plan.payables)
        self.assertEqual(["買掛金", "普通預金", "（部門）"], [row[0] for row in plan.manual])
        text = pm.render_manual_list(plan)
        self.assertIn('"普通預金","架空銀行","JDL の「科目設定・残高入力」', text)


if __name__ == "__main__":
    unittest.main()


class JdlPartnerMasterToolTest(unittest.TestCase):
    def test_tool_writes_files_and_refuses_overwrite(self) -> None:
        import contextlib
        import io as _io
        from accounting_converter.tools import jdl_partner_master as tool
        with tempfile.TemporaryDirectory() as tmp:
            subs = Path(tmp) / "subs.csv"
            subs.write_text("科目,補助科目\n売掛金,架空A\n買掛金,架空B\n普通預金,架空銀行\n", encoding="cp932")
            argv = [str(subs), "--company-code", "2", "--company-name", "エビデンス用テスト01",
                    "--fiscal-year-end", "2027-03-31", "--first-receivable-code", "3",
                    "--first-payable-code", "2", "--out-dir", str(Path(tmp) / "out")]
            with contextlib.redirect_stdout(_io.StringIO()):
                self.assertEqual(0, tool.main(argv))
            names = sorted(p.name for p in (Path(tmp) / "out").iterdir())
            self.assertEqual(["JDL取込用-0002-売掛先登録.csv", "JDL取込用-0002-買掛先登録.csv", "手入力が要る補助・部門の一覧.csv"], names)
            payable = (Path(tmp) / "out" / "JDL取込用-0002-買掛先登録.csv").read_bytes().decode("cp932")
            self.assertIn('"0002","架空B","架空B",0,0,0,1,100.0,0.0,0.0,0.0,0,1,0,"",0\r\n', payable)
            with contextlib.redirect_stdout(_io.StringIO()), contextlib.redirect_stderr(_io.StringIO()):
                self.assertEqual(2, tool.main(argv))


class JdlPartnerMasterRoundTripTest(unittest.TestCase):
    """T2: 書き出し器の出力を JDL（エビデンス用の会社 0002）に取り込み、もう一度書き出したファイルと比べる。"""

    def test_written_rows_come_back_unchanged_except_padding(self) -> None:
        t2 = Path(__file__).parent / "evidence" / "jdl_partner_master_t2"
        cases = (
            (pm.PartnerKind.RECEIVABLE, pm.Partner("3", "架空販売テスト", opening_balance=12000), "reexport_urikake_0002.csv"),
            (pm.PartnerKind.PAYABLE, pm.Partner("2", "架空外注テスト", opening_balance=8000), "reexport_kaikake_0002.csv"),
        )
        for kind, partner, name in cases:
            written = pm.render(kind, COMPANY, [partner]).decode("cp932").split("\r\n")
            exported = (t2 / name).read_bytes().decode("cp932").split("\r\n")
            self.assertEqual(exported[:3], written[:3])
            self.assertIn(written[3], [line.replace(PAD, "") for line in exported[3:]])
