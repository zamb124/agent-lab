# Linnex Agent — установщик одной строкой для Windows:
#   irm https://linnex.io/install.ps1 | iex
#
# Почему PowerShell, а не браузер: браузер ставит на файл Mark-of-the-Web,
# и SmartScreen показывает пугающее предупреждение для любого неподписанного
# EV-сертификатом бинаря. Invoke-RestMethod MOTW не ставит — так же устроены
# scoop, chocolatey и весь современный CLI-мир. Бинарь тот же самый, байт в байт.
$ErrorActionPreference = 'Stop'

$Repo = 'zamb124/agent-lab'
$BinDir = if ($env:LINNEX_BIN_DIR) { $env:LINNEX_BIN_DIR } else { Join-Path $env:LOCALAPPDATA 'linnex\bin' }
$Bin = Join-Path $BinDir 'linnex-agent.exe'

# Архитектура: x64 или ARM64. PROCESSOR_ARCHITECTURE — совместимо и с
# Windows PowerShell 5.1, который предустановлен на каждой машине.
$arch = $env:PROCESSOR_ARCHITECTURE
switch ($arch) {
    'AMD64' { $targetArch = 'x86_64' }
    'ARM64' { $targetArch = 'aarch64' }
    default { Write-Error "архитектура $arch не поддерживается"; exit 1 }
}

$asset = "linnex-agent-$targetArch-pc-windows-msvc.zip"
$url = "https://github.com/$Repo/releases/latest/download/$asset"
Write-Host "Linnex Agent: скачиваю $asset…"

$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ([System.IO.Path]::GetRandomFileName())
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    $zipPath = Join-Path $tmp 'agent.zip'
    Invoke-RestMethod -Uri $url -OutFile $zipPath
    Expand-Archive -Path $zipPath -DestinationPath $tmp -Force

    New-Item -ItemType Directory -Path $BinDir -Force | Out-Null
    Copy-Item (Join-Path $tmp 'linnex-agent.exe') $Bin -Force
    # Страховка на случай, если файл всё же получил MOTW из другого источника.
    Unblock-File -Path $Bin -ErrorAction SilentlyContinue
    Write-Host "установлен: $Bin"

    # Регистрация в Zed: insertion-only правка settings.json с бэкапом.
    try {
        & $Bin install 2>$null
        Write-Host "зарегистрирован в Zed — перезапустите редактор"
    } catch { }

    # PATH: добавляем BinDir в пользовательский PATH, если его там нет.
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ($userPath -notlike "*$BinDir*") {
        [Environment]::SetEnvironmentVariable('Path', "$userPath;$BinDir", 'User')
        Write-Host "добавлено в PATH: $BinDir (перезапустите терминал)"
    }

    Write-Host ""
    Write-Host "Дальше: linnex-agent login — вход через браузер, и агент готов к работе."
    Write-Host "Документация: https://linnex.io/docs/desktop/linnex-agent"
} finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
