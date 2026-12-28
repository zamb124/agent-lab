# Use only the Store binaries. The NSIS updater must never run inside an MSIX.
[CmdletBinding(DefaultParameterSetName='Pack')]
param(
    [Parameter(Mandatory, ParameterSetName='Pack')]
    [ValidateSet('x64','arm64')][string]$Architecture,
    [Parameter(Mandatory, ParameterSetName='Bundle')][switch]$Bundle,
    [Parameter(Mandatory)][string]$Packages,
    [switch]$Submission
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. "$PSScriptRoot/windows-sdk.ps1"
$makeAppx = Get-WindowsSdkTool 'makeappx.exe'
$tauri = Split-Path $PSScriptRoot
$desktop = Split-Path $tauri
[version]$Version = python -c "import sys,tomllib; print(tomllib.load(open(sys.argv[1], 'rb'))['workspace']['package']['version'])" "$desktop/Cargo.toml"
$config = Get-Content "$tauri/tauri.conf.json" -Raw | ConvertFrom-Json
# The Store requires a nonzero major number and reserves the fourth component.
$storeVersion = "$($Version.Major + 1).$($Version.Minor).$($Version.Build).0"
if ($Submission) {
    $name = $env:WINDOWS_STORE_NAME
    $publisher = $env:WINDOWS_STORE_PUBLISHER
    $displayName = $env:WINDOWS_STORE_DISPLAY_NAME
    if (!$name -or !$publisher -or !$displayName) { throw 'Set all three Partner Center identity variables' }
} else {
    $name = 'Linnex.Desktop.Validation'
    $publisher = 'CN=Linnex Desktop Validation'
    $displayName = 'Linnex Desktop Validation'
}

if ($Bundle) {
    $staging = Join-Path $env:RUNNER_TEMP 'bundle-input'
    New-Item -ItemType Directory -Path $staging | Out-Null
    foreach ($arch in 'x64','arm64') {
        $package = "Linnex-$arch.msix"
        $unpacked = Join-Path $env:RUNNER_TEMP "unpacked-$arch"
        Copy-Item -LiteralPath "$Packages/$package" -Destination $staging
        & $makeAppx unpack /p "$staging/$package" /d $unpacked
        [xml]$xml = Get-Content "$unpacked/AppxManifest.xml" -Raw
        $id = $xml.Package.Identity
        if ($id.Name -cne $name -or $id.Publisher -cne $publisher -or
            $id.Version -ne $storeVersion -or $id.ProcessorArchitecture -ne $arch) {
            throw "Unexpected MSIX identity for $arch"
        }
        foreach ($file in 'linnex-agent-app.exe','linnex-agent.exe') {
            Assert-LinnexArchitecture "$unpacked/$file" $arch
        }
        if ($arch -eq 'x64') {
            $process = Start-Process "$unpacked/linnex-agent-app.exe" -ArgumentList '--version' -Wait -PassThru
            if ($process.ExitCode -ne 0) { throw 'MSIX main executable failed' }
        }
    }
    $output = Join-Path $Packages "Linnex-$Version.msixbundle"
    & $makeAppx bundle /d $staging /p $output /bv $storeVersion
    & $makeAppx unbundle /p $output /d "$env:RUNNER_TEMP/bundle-check"
    foreach ($file in Get-ChildItem $staging -File) {
        $copy = Join-Path "$env:RUNNER_TEMP/bundle-check" $file.Name
        if ((Get-FileHash $file.FullName).Hash -ne (Get-FileHash $copy).Hash) { throw "Bundle mismatch for $file" }
    }
    Get-FileHash $output
    return
}

$triple = if ($Architecture -eq 'x64') { 'x86_64-pc-windows-msvc' } else { 'aarch64-pc-windows-msvc' }
$stage = Join-Path $env:RUNNER_TEMP "store-$Architecture"
New-Item -ItemType Directory -Path "$stage/Assets",$Packages | Out-Null
Copy-Item "$desktop/target/$triple/release/linnex-agent-app.exe" $stage
Copy-Item "$tauri/binaries/linnex-agent-$triple.exe" "$stage/linnex-agent.exe"
[xml]$xml = Get-Content "$PSScriptRoot/AppxManifest.xml" -Raw
$id = $xml.DocumentElement.SelectSingleNode("*[local-name()='Identity']")
$id.SetAttribute('Name', $name)
$id.SetAttribute('Publisher', $publisher)
$id.SetAttribute('Version', $storeVersion)
$id.SetAttribute('ProcessorArchitecture', $Architecture)
$xml.Package.Properties.DisplayName = $config.productName
$xml.Package.Properties.PublisherDisplayName = $displayName
$visuals = $xml.SelectSingleNode("//*[local-name()='VisualElements']")
$visuals.SetAttribute('DisplayName', $config.productName)
$visuals.SetAttribute('Description', $config.productName)
$xml.Save("$stage/AppxManifest.xml")

Add-Type -AssemblyName System.Drawing
$icon = [System.Drawing.Image]::FromFile("$tauri/icons/icon.png")
try {
    foreach ($asset in @{StoreLogo=50; Square44=44; Square150=150}.GetEnumerator()) {
        $image = [System.Drawing.Bitmap]::new($icon, $asset.Value, $asset.Value)
        try { $image.Save("$stage/Assets/$($asset.Key).png", [System.Drawing.Imaging.ImageFormat]::Png) }
        finally { $image.Dispose() }
    }
} finally { $icon.Dispose() }
& $makeAppx pack /d $stage /p "$Packages/Linnex-$Architecture.msix"
