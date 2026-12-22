[CmdletBinding()]
param(
    [ValidateSet('install','doctor','bind','uninstall','open')][string]$Action = 'install',
    [ValidateSet('codex','antigravity','both')][string]$Clients,
    [ValidateSet('gemini','browser-control')][string]$Transport,
    [ValidateSet('auto','chrome','edge')][string]$Browser,
    [ValidateSet('auto','tab','manual')][string]$Startup,
    [ValidateSet('existing','dedicated')][string]$Profile,
    [ValidateSet('fallback','never')][string]$Focus,
    [ValidatePattern('^[0-9]*$')][string]$AccountSlot,
    [string]$HomeDirectory,
    [ValidateRange(0,65535)][int]$Port,
    [switch]$DryRun,
    [switch]$Live,
    [switch]$ChangeAccount,
    [switch]$InstallMissing
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$setup = Join-Path $PSScriptRoot 'setup.py'

function Find-GeminiPython {
    $items = @()
    foreach ($program in @('py.exe','python.exe')) {
        foreach ($item in @(Get-Command $program -All -CommandType Application -ErrorAction SilentlyContinue)) {
            if ($item.Source -notmatch '\\WindowsApps\\python.exe$') { $items += $item.Source }
        }
    }
    $items += @(Get-ChildItem -Path "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe","$env:ProgramFiles\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object { $_.FullName })
    foreach ($item in $items) {
        $pyArgs = @()
        if ((Split-Path -Leaf $item) -ieq 'py.exe') { $pyArgs += '-3' }
        $path = & $item @pyArgs -I -B -c 'import sys; print(sys.executable) if sys.version_info >= (3,11) else None'
        if ($LASTEXITCODE -eq 0 -and $path -and (Test-Path -LiteralPath $path -PathType Leaf)) { return $path }
    }
}

function Find-GeminiNode {
    $apps = @(Get-Command node.exe -All -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object { $_.Source })
    $apps += @("$env:ProgramFiles\nodejs\node.exe","$env:LOCALAPPDATA\Programs\nodejs\node.exe")
    foreach ($app in $apps) {
        if (Test-Path -LiteralPath $app -PathType Leaf) {
            $version = & $app --version
            if ($LASTEXITCODE -eq 0 -and $version -match '^v(\d+)\.' -and [int]$Matches[1] -ge 22) { return $app }
        }
    }
}

function Install-GeminiPrerequisite([string]$PackageId) {
    if (-not $InstallMissing -or $DryRun -or $Action -ne 'install') {
        throw "缺少 $PackageId。请先安装，或检查后使用 .\install.ps1 -InstallMissing"
    }
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) { throw '未找到 winget，请按 README 从软件官网安装。' }
    & winget.exe install --id $PackageId --exact --source winget
    if ($LASTEXITCODE -ne 0) { throw "安装 $PackageId 未完成。请按 README 手动安装。" }
}

$python = Find-GeminiPython
if (-not $python) {
    Install-GeminiPrerequisite 'Python.Python.3.12'
    $python = Find-GeminiPython
    if (-not $python) { throw '请重新打开终端后重试，需要 Python 3.11 或更高版本。' }
}
if ($Action -eq 'install') {
    $node = Find-GeminiNode
    if (-not $node) {
        Install-GeminiPrerequisite 'OpenJS.NodeJS.LTS'
        $node = Find-GeminiNode
        if (-not $node) { throw '请重新打开终端后重试，需要 Node.js 22 或更高版本。' }
    }
}
$argvList = @('-I','-B','-X','utf8',$setup,$Action)
if ($Browser) { $argvList += @('--browser',$Browser) }
if ($Startup) { $argvList += @('--startup',$Startup) }
if ($Profile) { $argvList += @('--profile',$Profile) }
if ($Focus) { $argvList += @('--focus',$Focus) }
if ($PSBoundParameters.ContainsKey('AccountSlot')) { $argvList += "--account-slot=$AccountSlot" }
if ($HomeDirectory) { $argvList += @('--home',$HomeDirectory) }
if ($Clients) { $argvList += @('--clients',$Clients) }
if ($Transport) { $argvList += @('--transport',$Transport) }
if ($PSBoundParameters.ContainsKey('Port')) { $argvList += @('--port',[string]$Port) }
if ($DryRun) { $argvList += '--dry-run' }
if ($Live) { $argvList += '--live' }
if ($ChangeAccount) { $argvList += '--change-account' }
$priorPath = $env:Path
try {
    if ($node) { $env:Path = (Split-Path -Parent $node) + ';' + $priorPath }
    & $python @argvList
    $result = $LASTEXITCODE
} finally {
    $env:Path = $priorPath
}
exit $result
