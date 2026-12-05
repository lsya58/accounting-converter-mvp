"""JDL IBEX 出納帳の「売掛先登録」「買掛先登録」CSV（CSV入力）を書き出す.

JDL では科目・補助科目をファイルで登録できない。ただし売掛先・買掛先は CSV で
一括登録でき、それぞれ売掛金・買掛金の補助になる（実機で確認、2026-12-05）。
形式の根拠: docs/research/jdl_ibex_csv_manual_evidence.md と
tests/evidence/jdl_partner_master_t1/（JDL が書き出したファイルと、取込に成功したファイル）。

ここで書くのは実機で確かめた形だけ:
- Shift_JIS・CRLF・BOM なし。最終行のあとにも CRLF
- 1行目 `// 会社コード 会社名 和暦の決算日決算`、2行目は空行、3行目が見出し
- 文字列の列だけ引用符を付ける。数値はそのまま、割合は小数1桁
- 支払・入金の条件は「都度・現金」（JDL が書き出した既定）だけ。他の条件は未確認なので書かない
- 買掛先の登録番号は空欄、事業者区分は 0（設定なし）だけ。それ以外の書き方は未確認
JDL の取込は追加のみで、同じコードの既存データは変わらず、取込後は元に戻せない。
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Sequence


class PartnerKind(Enum):
    RECEIVABLE = "売掛先"
    PAYABLE = "買掛先"


_RECEIVABLE_HEADER = (
    "売掛先コード", "名称", "略名", "締日", "決済月", "決済日", "入金種別",
    "回収割合現金小切手", "回収割合振込", "回収割合手形", "回収割合買掛相殺",
    "手形回収基準金額", "手形回収方法", "開始残高",
)
_PAYABLE_HEADER = (
    "買掛先コード", "名称", "略名", "締日", "決済月", "決済日", "支払種別",
    "支払割合現金小切手", "支払割合振込", "支払割合手形", "支払割合売掛相殺",
    "手形支払基準金額", "手形支払方法", "開始残高", "登録番号", "事業者区分",
)
HEADERS = {PartnerKind.RECEIVABLE: _RECEIVABLE_HEADER, PartnerKind.PAYABLE: _PAYABLE_HEADER}

# 「都度・現金」: 締日0・決済月0・決済日0・種別1・現金小切手100%・手形基準0・手形方法1（JDL の書き出しで確認）
_TERMS_AS_NEEDED_CASH = ("0", "0", "0", "1", "100.0", "0.0", "0.0", "0.0", "0", "1")

SHORT_NAME_LIMIT = 10  # JDL の書き出しは略名を全角10文字まで全角スペースで埋める
CODE_PATTERN = re.compile(r"\d{1,4}")


class PartnerMasterError(ValueError):
    pass


@dataclass(frozen=True)
class Partner:
    code: str
    name: str
    short_name: str = ""
    opening_balance: int = 0


@dataclass(frozen=True)
class JdlCompany:
    code: str
    name: str
    fiscal_year_end: date


def reiwa_year_end(day: date) -> str:
    """`令和 9年 3月31日決算` の形（1桁の数字の前は半角スペース）。"""
    year = day.year - 2018
    if year < 1:
        raise PartnerMasterError("令和より前の決算日には対応していません")
    return f"令和{year:2d}年{day.month:2d}月{day.day:2d}日決算"


def _check(kind: PartnerKind, company: JdlCompany, partners: Sequence[Partner]) -> list[str]:
    problems: list[str] = []
    if not CODE_PATTERN.fullmatch(company.code):
        problems.append(f"会社コード「{company.code}」は4桁以内の数字にしてください")
    if not partners:
        problems.append(f"{kind.value}が1件もありません")
    seen: set[str] = set()
    for partner in partners:
        label = f"{kind.value}「{partner.name or partner.code}」"
        if not CODE_PATTERN.fullmatch(partner.code):
            problems.append(f"{label}: コードは4桁以内の数字にしてください")
            continue
        code = partner.code.zfill(4)
        if code == "0000":
            problems.append(f"{label}: コード 0000 は使えません")
        if code in seen:
            problems.append(f"{label}: コード {code} が重複しています")
        seen.add(code)
        if not partner.name.strip():
            problems.append(f"{label}: 名称が空です")
        short = partner.short_name or partner.name
        if len(short) > SHORT_NAME_LIMIT and not partner.short_name:
            problems.append(f"{label}: 名称が{SHORT_NAME_LIMIT}文字を超えるので、略名（{SHORT_NAME_LIMIT}文字以内）を指定してください")
        elif len(short) > SHORT_NAME_LIMIT:
            problems.append(f"{label}: 略名は{SHORT_NAME_LIMIT}文字以内にしてください")
        for text in (partner.name, short):
            if '"' in text or "\n" in text or "\r" in text:
                problems.append(f"{label}: 名称・略名に「\"」や改行は使えません")
            try:
                text.encode("cp932")
            except UnicodeEncodeError:
                problems.append(f"{label}: Shift_JIS にない文字が含まれています（{text}）")
        if partner.opening_balance < 0:
            problems.append(f"{label}: 開始残高が負です（JDL での扱いが未確認のため止めます）")
    return problems


def render(kind: PartnerKind, company: JdlCompany, partners: Sequence[Partner]) -> bytes:
    problems = _check(kind, company, partners)
    if problems:
        raise PartnerMasterError("\n".join(problems))
    buffer = io.StringIO()
    buffer.write(f"// {company.code.zfill(4)} {company.name} {reiwa_year_end(company.fiscal_year_end)}\r\n\r\n")
    buffer.write(",".join(f'"{name}"' for name in HEADERS[kind]) + "\r\n")
    for partner in partners:
        cells = [f'"{partner.code.zfill(4)}"', f'"{partner.name}"', f'"{partner.short_name or partner.name}"']
        cells += list(_TERMS_AS_NEEDED_CASH) + [str(partner.opening_balance)]
        if kind is PartnerKind.PAYABLE:
            cells += ['""', "0"]
        buffer.write(",".join(cells) + "\r\n")
    try:
        return buffer.getvalue().encode("cp932")
    except UnicodeEncodeError as error:
        raise PartnerMasterError(f"Shift_JIS にない文字が含まれています: {error}") from error


def default_file_name(kind: PartnerKind, company: JdlCompany) -> str:
    return f"JDL取込用-{company.code.zfill(4)}-{kind.value}登録.csv"


def write(kind: PartnerKind, company: JdlCompany, partners: Sequence[Partner], destination: Path) -> None:
    data = render(kind, company, partners)
    if destination.exists():
        raise PartnerMasterError(f"同じ名前のファイルがあるため上書きしません: {destination}")
    destination.write_bytes(data)


# ---------------------------------------------------------------- 登録一覧

MANUAL_STEPS_SUB = "JDL の「科目設定・残高入力」で科目を選び、「補助追加」で登録（ファイル取込はない）"
MANUAL_STEPS_DEPARTMENT = "JDL の部門設定で手入力（部門のファイル取込は画面の選択肢にない）"


@dataclass(frozen=True)
class RegistrationPlan:
    receivables: tuple[Partner, ...]
    payables: tuple[Partner, ...]
    manual: tuple[tuple[str, str, str], ...]  # (科目, 補助科目または部門, 登録のしかた)


def plan_registration(
    sub_accounts: Sequence[tuple[str, str]],
    *,
    first_receivable_code: int | None,
    first_payable_code: int | None,
    departments: Sequence[str] = (),
    receivable_account: str = "売掛金",
    payable_account: str = "買掛金",
) -> RegistrationPlan:
    """JDL に無い補助（科目, 補助科目）を、CSV で入れられるもの（売掛金・買掛金）と手入力のものに分ける。

    JDL の取込は追加のみで、同じコードがあると黙って既存のままになる。だからコードの開始番号は
    利用者が JDL で空いている番号を確認して渡す（None ならその種類は手入力に回す）。"""
    receivables: list[Partner] = []
    payables: list[Partner] = []
    manual: list[tuple[str, str, str]] = []
    for account, sub in dict.fromkeys(sub_accounts):
        if account == receivable_account and first_receivable_code is not None:
            receivables.append(Partner(str(first_receivable_code + len(receivables)).zfill(4), sub))
        elif account == payable_account and first_payable_code is not None:
            payables.append(Partner(str(first_payable_code + len(payables)).zfill(4), sub))
        else:
            manual.append((account, sub, MANUAL_STEPS_SUB))
    for department in dict.fromkeys(departments):
        manual.append(("（部門）", department, MANUAL_STEPS_DEPARTMENT))
    for partner in receivables + payables:
        if int(partner.code) > 9999:
            raise PartnerMasterError("コードが 9999 を超えます。開始番号を見直してください")
    return RegistrationPlan(tuple(receivables), tuple(payables), tuple(manual))


def render_manual_list(plan: RegistrationPlan) -> str:
    """手入力が要る補助・部門の一覧（Excel で開ける CSV。保存は BOM 付き UTF-8 を想定）。"""
    rows = ['"科目","補助科目・部門","登録のしかた","登録した（はい/空欄）"']
    for account, name, steps in plan.manual:
        rows.append(",".join(f'"{cell}"' for cell in (account, name, steps, "")))
    return "\r\n".join(rows) + "\r\n"
