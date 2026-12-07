# 仕訳コンバーターのインストーラーを作る（NSIS。無料・商用可の zlib/libpng ライセンス）。
# 先に scripts\build_windows.ps1 と scripts\verify_trial_package.ps1 を通しておくこと。
# 手順と確認の表: docs/operator/installer.md
param(
  [string]$MakeNsis = ""
)

$ErrorActionPreference = "Stop"
$RepositoryRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepositoryRoot

$Source = "dist\AccountingConverter"
if (-not (Test-Path "$Source\AccountingConverter.exe")) {
  throw "$Source\AccountingConverter.exe がありません。先に scripts\build_windows.ps1 を実行してください。"
}
if (-not (Test-Path "$Source\release_manifest.json")) {
  throw "$Source\release_manifest.json がありません。build_windows.ps1 で作った dist だけを使ってください。"
}

if (-not $MakeNsis) {
  $Found = Get-Command makensis -ErrorAction SilentlyContinue
  if ($Found) {
    $MakeNsis = $Found.Source
  } else {
    foreach ($Candidate in @("${env:ProgramFiles(x86)}\NSIS\makensis.exe", "$env:ProgramFiles\NSIS\makensis.exe")) {
      if (Test-Path $Candidate) { $MakeNsis = $Candidate; break }
    }
  }
}
if (-not $MakeNsis -or -not (Test-Path $MakeNsis)) {
  throw "makensis が見つかりません。NSIS（https://nsis.sourceforge.io/）を入れるか、-MakeNsis でパスを指定してください。"
}

$Version = (Get-Content "$Source\release_manifest.json" -Raw | ConvertFrom-Json).project_version
$Output = "dist\ShiwakeConverter-Setup-$Version.exe"
if (Test-Path $Output) {
  throw "$Output がもうあります。上書きしません。消してよいか確かめてから、もう一度実行してください。"
}

& $MakeNsis "/DVERSION=$Version" "/DSOURCE_DIR=..\$Source" "/DOUT_FILE=..\$Output" "installer\accounting_converter.nsi"
if ($LASTEXITCODE -ne 0) {
  throw "makensis が失敗しました（終了コード $LASTEXITCODE）。"
}

$Hash = (Get-FileHash -Algorithm SHA256 $Output).Hash
Write-Host "インストーラーを作りました: $Output"
Write-Host "SHA-256: $Hash"
Write-Host "配る前に: Defender で検査し、docs/operator/installer.md の「入れて確かめる表」を通してください。"
