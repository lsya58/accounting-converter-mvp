; 仕訳コンバーターのインストーラー（NSIS。zlib/libpng ライセンスで、商用でも無料）
;
; 作り方（Windows。scripts\build_installer.ps1 がこの順で呼ぶ）:
;   1. scripts\build_windows.ps1 で dist\AccountingConverter を作る
;   2. scripts\verify_trial_package.ps1 で中身を確かめる（顧客データの混入・SHA-256・Defender）
;   3. makensis /DVERSION=0.1.0 /DSOURCE_DIR=..\dist\AccountingConverter installer\accounting_converter.nsi
;
; 方針:
;   - 管理者の権限は求めない（その人のアカウントの %LOCALAPPDATA%\Programs に入れる）。事務所の PC で管理者に頼まずに入れられる
;   - 入れる場所は固定（選ばせない）。アンインストールでこのフォルダだけを消すため
;   - 設定・会社設定・顧問先の記憶（%LOCALAPPDATA%\AccountingConverter）は、入れ直しても、アンインストールしても消さない
;   - インストーラーはインターネットにつながない。署名はしていない（署名は Reo さんの判断）
;   - アプリの「更新する」から開かれたときは /UPDATE が付く。アプリが閉じ終わるのを少し待ってから入れる

Unicode true
ManifestDPIAware true
SetCompressor /SOLID lzma

!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!ifndef SOURCE_DIR
  !define SOURCE_DIR "..\dist\AccountingConverter"
!endif
!ifndef OUT_FILE
  !define OUT_FILE "..\dist\ShiwakeConverter-Setup-${VERSION}.exe"
!endif

!define APP_NAME "仕訳コンバーター"
!define APP_EXE "AccountingConverter.exe"
!define APP_DIR_NAME "ShiwakeConverter"
!ifndef PUBLISHER
  !define PUBLISHER "${APP_NAME}"  ; 発行元の表示名（屋号が決まったら /DPUBLISHER=... で変える）
!endif
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\ShiwakeConverter"

Name "${APP_NAME}"
OutFile "${OUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\${APP_DIR_NAME}"
RequestExecutionLevel user
ShowInstDetails show
ShowUninstDetails show
BrandingText "${APP_NAME} ${VERSION}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1041 "ProductName" "${APP_NAME}"
VIAddVersionKey /LANG=1041 "FileDescription" "${APP_NAME} のインストーラー"
VIAddVersionKey /LANG=1041 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1041 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1041 "LegalCopyright" ""

!include "MUI2.nsh"
!include "FileFunc.nsh"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "${APP_NAME} を入れます"
!define MUI_WELCOMEPAGE_TEXT "このパソコンのあなたのアカウントに ${APP_NAME} を入れます。管理者の権限は要りません。$\r$\n$\r$\n入れる前に、${APP_NAME} を開いていたら閉じてください。$\r$\n$\r$\n設定や顧問先の記憶は、入れ直しても消えません。仕訳データをインターネットに送ることはありません。"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP_EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "${APP_NAME} を開く"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Japanese"

Function .onInit
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/UPDATE" $R1
  IfErrors +2
    Sleep 2000  ; アプリの「更新する」から: アプリが閉じ終わるのを待つ
FunctionEnd

Section "${APP_NAME}" SecMain
  SetShellVarContext current
  ; 入れ直し（新しい版への上書き）: 前の版の部品が残らないように、このアプリのフォルダの中身だけを消してから入れる
  IfFileExists "$INSTDIR\${APP_EXE}" 0 +2
    RMDir /r "$INSTDIR\_internal"
  SetOutPath "$INSTDIR"
  File /r "${SOURCE_DIR}\*"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  CreateDirectory "$SMPROGRAMS\${APP_NAME}"
  CreateShortCut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}"
  CreateShortCut "$SMPROGRAMS\${APP_NAME}\${APP_NAME} をアンインストール.lnk" "$INSTDIR\uninstall.exe"
  CreateShortCut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\${APP_EXE}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  ; 「設定→アプリ」に出る大きさ（KB）
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" "$0"
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$DESKTOP\${APP_NAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APP_NAME}"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  ; 消すのは、このアプリを入れた固定のフォルダだけ（アプリの本体があるときだけ）。
  ; %LOCALAPPDATA%\AccountingConverter（設定・会社設定・顧問先の記憶・作業の記録）は消さない
  IfFileExists "$INSTDIR\${APP_EXE}" 0 +2
    RMDir /r "$INSTDIR"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
