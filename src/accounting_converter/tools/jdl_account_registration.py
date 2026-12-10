"""JDL に科目・補助を追加する準備（予定表 → 手順書）と、追加後の照合（科目一覧PDF の前後比較）。

0. 科目対応シート（変換の確認シート）から、追加が必要なものの予定表の下書きを作る
     python -m accounting_converter.tools.jdl_account_registration plan 科目対応シート.csv --before 追加前.pdf --out 予定表.csv
1. 手順書を作る（予定表を確かめてから。問題があれば何も作らない）
     python -m accounting_converter.tools.jdl_account_registration guide 予定表.csv --before 追加前.pdf --out 手順書.txt
2. JDL で手順書どおりに追加し、「科目印刷」で追加後の PDF を保存する
3. 照合する（PASS のときだけ終了コード 0）
     python -m accounting_converter.tools.jdl_account_registration verify 予定表.csv --before 追加前.pdf --after 追加後.pdf

（試作）2 の代わりに自動入力する。--run を付けないときは、打つ内容を表示するだけで何もしない
     python -m accounting_converter.tools.jdl_account_registration autoinput 予定表.csv --before 追加前.pdf --company 0002 [--run --step]（試作中は --run に --step が必須）

予定表.csv の見出し: 種類,親科目コード,親科目名,名前,略名称,補助コード
  種類は「科目」か「補助」。科目は 略名称 を空にすると名前の先頭4文字。補助は 補助コード（1〜9999）が必要。
変換エンジンには何も手を入れない。照合が PASS しなくても、変換先の科目が完全に一致しなければ変換は止まる。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from accounting_converter.application import jdl_account_registration as reg
from accounting_converter.application.jdl_account_list_pdf import JdlAccountListPdfTextParser, JdlAccountListTextPage

PLAN_HEADER = reg.PLAN_HEADER


def _text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"文字コードを読めません: {path}")


def read_plan(path: Path) -> tuple[list[reg.AccountRequest], list[reg.SubaccountRequest]]:
    return reg.parse_plan(_text(path))


def read_master(pdf: Path):
    from accounting_converter.infrastructure.jdl_account_pdf_draft import PypdfTextExtractor

    pages = PypdfTextExtractor().extract_pages(pdf)
    return JdlAccountListPdfTextParser().parse_pages(
        tuple(JdlAccountListTextPage(index, text) for index, text in enumerate(pages, 1)),
        source_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
        acquisition_method="JDL 科目印刷 PDF（科目追加の照合）",
        human_observed=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JDL への科目・補助の追加の準備と照合")
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="科目対応シートから、追加が必要なものの予定表（下書き）を作る")
    plan.add_argument("sheet", type=Path)
    plan.add_argument("--before", type=Path, required=True)
    plan.add_argument("--out", type=Path, required=True)
    guide = sub.add_parser("guide")
    guide.add_argument("plan", type=Path)
    guide.add_argument("--before", type=Path, required=True)
    guide.add_argument("--out", type=Path, required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("plan", type=Path)
    verify.add_argument("--before", type=Path, required=True)
    verify.add_argument("--after", type=Path, required=True)
    verify.add_argument("--company", help="（自動入力のあと）会社コード。照合が PASS したら、この会社の PASS を記録する（次からまとめて入れられる）")
    auto = sub.add_parser("autoinput", help="（試作）予定表どおりに JDL の画面へ入力する。--run なしは内容の表示だけ")
    auto.add_argument("plan", type=Path)
    auto.add_argument("--before", type=Path, required=True)
    auto.add_argument("--company", required=True, help="JDL のウィンドウの見出しに出る会社コード（例: 0002）")
    auto.add_argument("--company-name", default="", help="JDL のウィンドウの見出しに出る会社名（見出しと照合する。記録には残さない）")
    auto.add_argument("--run", action="store_true", help="本当に JDL を操作する（Windows・pywinauto が必要）")
    auto.add_argument("--step", action="store_true", help="人が確認しながら操作する（1件ごとに1回、確定・実行の直前に画面を見てもう1回）")
    auto.add_argument(
        "--terminal-confirm",
        action="store_true",
        help="確認を、マウスで押す確認の窓ではなく、この黒い窓（Enter と y）で受ける（前のやり方）",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            draft = reg.draft_plan_from_sheet(_text(args.sheet), read_master(args.before))
            if args.out.exists():
                raise ValueError(f"同じ名前のファイルがあるため上書きしません: {args.out}")
            args.out.write_text("\ufeff" + draft.render(), encoding="utf-8", newline="")
            print(f"予定表の下書きを作りました: {args.out}（科目 {len(draft.accounts)} 件・補助 {len(draft.subaccounts)} 件）")
            for problem in draft.problems:
                print(f"  - {problem}")
            print("内容を確かめて（必要なら直して）から、guide で手順書を作ってください。")
            return 0
        accounts, subs = read_plan(args.plan)
        before = read_master(args.before)
        if args.command == "autoinput":
            return _autoinput(args, accounts, subs, before)
        if args.command == "guide":
            problems = reg.check_requests(accounts, subs, before)
            if problems:
                print("予定表に直すところがあります。手順書は作りません。", file=sys.stderr)
                for problem in problems:
                    print(f"  - {problem}", file=sys.stderr)
                return 1
            if args.out.exists():
                raise ValueError(f"同じ名前のファイルがあるため上書きしません: {args.out}")
            args.out.write_text(reg.render_entry_guide(accounts, subs, before=before), encoding="utf-8-sig")
            print(f"手順書を作りました: {args.out}（科目 {len(accounts)} 件・補助 {len(subs)} 件）")
            return 0
        result = reg.verify_registration(before, read_master(args.after), accounts, subs)
        print(result.summary())
        for problem in result.problems:
            print(f"  - {problem}")
        if result.passed and args.company:
            from accounting_converter.application.jdl_autoinput_guard import (
                CompanyHistory,
                default_history_path,
                normalize_company_name,
            )

            # 別の会社の PDF で PASS を記録しない: 前後の PDF の会社名がどちらも読めて、同じときだけ記録する
            names = [_pdf_company_name(args.before), _pdf_company_name(args.after)]
            if None in names or normalize_company_name(names[0]) != normalize_company_name(names[1]):
                print(
                    "追加前と追加後の PDF の会社名が読めないか、違います（別の会社の PDF ではありませんか）。"
                    "照合の結果は上のとおりですが、この会社の PASS は記録しません。",
                    file=sys.stderr,
                )
                return 1
            CompanyHistory(default_history_path()).record_pass(args.company)
            print(f"会社コード {args.company} で照合が PASS したことを記録しました（次からは1回に複数件を入れられます）。")
        return 0 if result.passed else 1
    except Exception as error:  # noqa: BLE001 - shown to the person, never hidden
        print(f"エラー: {error}", file=sys.stderr)
        return 2


def _environment_ok(driver, company: str) -> bool:
    """確かめた環境の一覧と比べる。合わなければ、エビデンス用の会社（試し）でだけ続ける。"""
    from accounting_converter.application import jdl_autoinput_environment as env

    fingerprint = driver.fingerprint()
    blocking = fingerprint.blocking_problems()
    if blocking:
        for problem in blocking:
            print(f"自動入力を使えません: {problem}", file=sys.stderr)
        return False
    verified, skipped = env.load_verified((Path(env.__file__).with_name("jdl_autoinput_verified_environments.json")).read_text(encoding="utf-8"))
    for note in skipped:
        print(f"確かめた環境の一覧の読み飛ばし: {note}", file=sys.stderr)
    matched, differences = env.match_environment(fingerprint, verified)
    print("この PC の環境: " + json.dumps(fingerprint.key(), ensure_ascii=False))
    if matched:
        print(f"確かめた環境の一覧に合いました（{matched.verified_on}、会社 {matched.company_code} で照合 PASS）。")
        return True
    print("この PC の環境は、まだ確かめた環境の一覧にありません:", file=sys.stderr)
    for difference in differences:
        print(f"  - {difference}", file=sys.stderr)
    from accounting_converter.application.jdl_account_autoinput import EVIDENCE_COMPANY_CODES

    if company in EVIDENCE_COMPANY_CODES:
        print("エビデンス用の会社なので、確かめるための試しとして続けます。照合 PASS したら、一覧に足す候補を表示します。")
        return True
    print("顧問先の会社では、手順書で登録してください（guide）。", file=sys.stderr)
    return False


def _autoinput(args, accounts, subs, before) -> int:
    import json

    from accounting_converter.application.jdl_account_autoinput import RECOVERY_STEPS, build_actions

    plan = build_actions(accounts, subs, before, args.company, args.company_name)
    print(plan.render())
    if not args.run:
        print("内容の表示だけです（JDL は操作していません）。動かすときは --run --step を付けてください。")
        return 0
    if not args.step:
        print("試作のあいだは --run と一緒に --step を付けてください（1件ごとと、確定・実行の直前に確認します）。JDL は操作していません。", file=sys.stderr)
        return 1
    # G5（2026-12-07 Reo 決定「推奨の守り一式」）: 件数の上限・会社コードの打ち込み・その日の退避の申告
    if not _g5_preflight(args, plan):
        return 1
    # 二重登録を防ぐ: 同じ予定表と同じ追加前 PDF の組では、一度しか動かさない
    run_key = hashlib.sha256(args.plan.read_bytes()).hexdigest() + ":" + hashlib.sha256(args.before.read_bytes()).hexdigest()
    log_path = args.plan.with_name(args.plan.name + ".autoinput_log.json")
    # 記録には予定表のファイル名を残さない（ファイル名に顧問先名が入ることがあるため）。予定表はハッシュで指す
    log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {}
    if run_key in log:
        print(
            "この予定表と追加前 PDF の組では、もう一度動かしたことがあります（二重に登録しないため動かしません）。\n" + RECOVERY_STEPS,
            file=sys.stderr,
        )
        return 1
    from accounting_converter.infrastructure.jdl_ui_driver import JdlUiDriver

    # 環境の確認は JDL に何も打たないので、実行記録より前に行う（ここで止まっても、同じ組でやり直せる）
    if not _environment_ok(JdlUiDriver(), args.company):
        return 1
    def started() -> None:
        # 自己点検に合格してから記録する（自己点検で止まった場合は何も保存していないので、同じ組でやり直せる）
        log[run_key] = {"plan_sha256": run_key.split(":", 1)[0][:16], "company": args.company, "done": 0, "total": len(plan.actions), "status": "started"}
        log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")

    if not args.terminal_confirm:
        return _autoinput_with_window(args, plan, log, log_path, run_key, started)

    _enable_console_colors()
    print("これから JDL に入力します。Enter を押すのは「いま Enter を押してください」と出たときだけです。")
    print("それ以外のときは、マウスとキーボードに触らないでください。ほかの人もこの会社の科目設定を触らないでください。")
    print(BUSY_BANNER)

    def ask(prompt: str) -> bool:
        # 待っているあいだに押されたキーは捨てる（先に押した Enter が、次の確認の「はい」に使われないように）
        _discard_pending_keys()
        print(f"\n{prompt}\n{ASK_BANNER}")
        answer = input("  Enter で進める、q で止める: ").strip().lower() != "q"
        print(BUSY_BANNER if answer else "")
        return answer

    def ask_save(prompt: str) -> bool:
        # 取り消せない確定・実行は、Enter だけでは進めない（うっかりの Enter で目視を飛ばさないため）。y を打ったときだけ
        _discard_pending_keys()
        print(f"\n{prompt}\n{SAVE_BANNER}")
        answer = input("  予定どおりなら y と Enter、違っていれば q と Enter: ").strip().lower() == "y"
        print(BUSY_BANNER if answer else "")
        return answer

    try:
        driver = JdlUiDriver(confirm=ask, confirm_save=ask_save, image_dir=args.plan.parent / "確定前の画面")
        done = driver.run(plan, step=args.step, evidence_only=True, on_started=started)
    except Exception as error:  # noqa: BLE001 - 止まった理由と戻し方を必ず見せる
        if run_key in log:
            log[run_key].update(status=f"stopped: {error}", done=getattr(locals().get("driver"), "done", 0))
            log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
        print(DONE_BANNER)
        print(f"止めました: {error}\n{RECOVERY_STEPS}", file=sys.stderr)
        return 2
    log.setdefault(run_key, {"plan_sha256": run_key.split(":", 1)[0][:16], "company": args.company, "total": len(plan.actions)})
    log[run_key].update(done=done, status="finished" if done == len(plan.actions) else "stopped by person")
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(DONE_BANNER)
    print(f"{done}/{len(plan.actions)} 手を実行しました。「科目印刷」で追加後の PDF を保存し、verify で照合してください。")
    print("（入力前の自己点検では何も保存していません。照合で「予定にない変化」が出たら、退避から戻してください。）")
    if done != len(plan.actions):
        print(RECOVERY_STEPS)
        return 1
    return 0


def _ask_line(prompt: str) -> str:
    """始める前の質問（G5）。確認の窓とキーの見張りは、まだ動いていない。"""
    return input(prompt)


def _pdf_company_name(pdf: Path) -> str | None:
    """科目一覧 PDF の1ページ目に印字された会社名（読めなければ None）。記録には残さない。"""
    from accounting_converter.application.jdl_autoinput_guard import company_name_from_pdf_first_page
    from accounting_converter.infrastructure.jdl_account_pdf_draft import PypdfTextExtractor

    try:
        pages = PypdfTextExtractor().extract_pages(pdf)
    except Exception:  # noqa: BLE001 - 読めなければ止める側
        return None
    return company_name_from_pdf_first_page(pages[0]) if pages else None


def _g5_preflight(args, plan) -> bool:
    """打ち始める前の守り（G5）。だめなら理由を出して False。JDL には何も打っていない。"""
    from accounting_converter.application.jdl_autoinput_guard import (
        CompanyHistory,
        default_history_path,
        item_limit_problem,
        typed_code_problem,
    )

    from accounting_converter.application.jdl_account_autoinput import EVIDENCE_COMPANY_CODES
    from accounting_converter.application.jdl_autoinput_guard import pdf_company_name_problem

    # 追加前 PDF の会社名も照合する（別の会社の PDF の取り違えを止める）。顧問先の会社では必須
    if args.company_name or args.company not in EVIDENCE_COMPANY_CODES:
        problem = pdf_company_name_problem(_pdf_company_name(args.before), args.company_name)
        if problem:
            print(f"{problem}（JDL は操作していません）", file=sys.stderr)
            return False
    problem = item_limit_problem(args.company, plan.accounts + plan.subaccounts, CompanyHistory(default_history_path()))
    if problem:
        print(f"{problem}（JDL は操作していません）", file=sys.stderr)
        return False
    print("始める前に、2つ確かめます（ここではキーボードを使います。入力が始まったら、キーボードは使いません）。")
    problem = typed_code_problem(_ask_line("  JDL で開いている会社の会社コード（4桁）を打って Enter: "), args.company)
    if problem:
        print(f"{problem}（JDL は操作していません）", file=sys.stderr)
        return False
    if _ask_line("  今日、この会社を退避（バックアップ）しましたか。済んでいれば y と Enter: ").strip().lower() != "y":
        print("先に、この会社を退避してください（科目の追加は取り消せないため）。JDL は操作していません。", file=sys.stderr)
        return False
    return True


def _autoinput_with_window(args, plan, log, log_path, run_key, started) -> int:
    """マウスで押す確認の窓で確認を受ける（前面を奪わない・キーでは押せない・人のキーで止まる）。"""
    import json

    from accounting_converter.application.jdl_account_autoinput import RECOVERY_STEPS
    from accounting_converter.infrastructure.jdl_ui_driver import JdlUiDriver

    print("これから JDL に入力します。答えは、画面の端に出る小さい確認の窓のボタンを、マウスで押してください。")
    print("キーボードは使いません（入力のあいだにキーを押すと、そこで止まります）。ほかの人もこの会社の科目設定を触らないでください。")
    outcome: dict[str, object] = {}

    def work(window) -> str:
        # ドライバーは別のスレッドで動く。UI Automation（COM）はスレッドごとに初期化が要る
        with _com_for_this_thread():
            return _drive(window)

    def _drive(window) -> str:
        driver = JdlUiDriver(
            confirm=window.confirm,
            confirm_save=window.confirm_save,
            image_dir=args.plan.parent / "確定前の画面",
            should_stop=window.session.should_stop,
            bring_terminal=False,
        )
        outcome["driver"] = driver
        window.jdl_root = lambda: getattr(driver, "_main_handle", 0)  # JDL 本体の画面だけを避ける
        done = driver.run(plan, step=args.step, evidence_only=True, on_started=started)
        outcome["done"] = done
        if done == len(plan.actions):
            return f"{done}/{len(plan.actions)} 手を実行しました。科目一覧の PDF を保存して照合してください。"
        reason = window.session.should_stop()
        because = f"（{reason}）" if reason else ""
        return f"{done + 1} 手目の前で止めました{because}。黒い窓の戻し方を見てください。"

    try:
        _run_with_confirm_window(work)
    except Exception as error:  # noqa: BLE001 - 止まった理由と戻し方を必ず見せる
        if run_key in log:
            log[run_key].update(status=f"stopped: {error}", done=getattr(outcome.get("driver"), "done", 0))
            log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"止めました: {error}\n{RECOVERY_STEPS}", file=sys.stderr)
        return 2
    if "done" not in outcome:
        # 窓が閉じられて、ドライバーが何も返さずに終わった（ふつうは例外になる）
        print(f"止めました: 確認の窓が閉じられました\n{RECOVERY_STEPS}", file=sys.stderr)
        return 2
    done = int(outcome["done"])  # type: ignore[arg-type]
    log.setdefault(run_key, {"plan_sha256": run_key.split(":", 1)[0][:16], "company": args.company, "total": len(plan.actions)})
    log[run_key].update(done=done, status="finished" if done == len(plan.actions) else "stopped by person")
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{done}/{len(plan.actions)} 手を実行しました。「科目印刷」で追加後の PDF を保存し、verify で照合してください。")
    print("（入力前の自己点検では何も保存していません。照合で「予定にない変化」が出たら、退避から戻してください。）")
    if done != len(plan.actions):
        print(RECOVERY_STEPS)
        return 1
    return 0


class _com_for_this_thread:
    """このスレッドで COM を使えるようにする（Windows だけ。ほかでは何もしない）。"""

    def __enter__(self):
        self._done = False
        if sys.platform == "win32":
            import ctypes

            result = ctypes.windll.ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED（comtypes の既定と同じ）
            self._done = result in (0, 1)  # S_OK / S_FALSE のときだけ後で戻す
        return self

    def __exit__(self, *_exc):
        if self._done:
            import ctypes

            ctypes.windll.ole32.CoUninitialize()
        return False


def _run_with_confirm_window(work) -> None:
    """確認の窓（Qt）を出して work を動かす。テストでは差し替える。"""
    from accounting_converter.ui_qt.jdl_autoinput_confirm_window import run_with_confirm_window

    win32 = None
    if sys.platform == "win32":
        from accounting_converter.infrastructure.jdl_confirm_window_win32 import Win32ForConfirmWindow

        win32 = Win32ForConfirmWindow()
    run_with_confirm_window(work, win32=win32)


# 「いま押す」と「いまは触らない」を、ひと目で分かるように分ける（2026-12-06 G2: いつ押してよいか分からない、と Reo）
ASK_BANNER = "\033[30;42m ■■■ いま Enter を押してください（違っていれば q） ■■■ \033[0m\a"
SAVE_BANNER = "\033[30;43m ■■■ JDL の画面を見てから、y を押して Enter（保存します。取り消せません） ■■■ \033[0m\a"
BUSY_BANNER = "\033[37;41m ▶▶▶ 入力中です。マウスとキーボードに触らないでください ◀◀◀ \033[0m"
DONE_BANNER = "\033[30;47m ●●● 終わりました（止まりました）。もう触って大丈夫です ●●● \033[0m"


def _enable_console_colors() -> None:
    """Windows の古いコンソールでも色付きの表示が出るようにする（失敗しても文字は出る）。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:  # noqa: BLE001 - 色が出ないだけ
        pass


def _discard_pending_keys() -> None:
    """待っているあいだに押されたキーを捨てる（Windows のコンソールだけ。ほかでは何もしない）。"""
    try:
        import msvcrt
    except ImportError:
        return
    while msvcrt.kbhit():
        msvcrt.getwch()


if __name__ == "__main__":
    raise SystemExit(main())
