. "$PSScriptRoot/windows-sdk.ps1"

function Write-LinnexSigningConfig([string]$Path) {
    $thumbprint = $env:WINDOWS_CERTIFICATE_THUMBPRINT
    if ($thumbprint -notmatch '^[0-9a-f]{40}$') { throw 'Expected a Windows certificate thumbprint' }
    [uri]$timestamp = $env:WINDOWS_TIMESTAMP_URL
    if (!$timestamp.IsAbsoluteUri -or $timestamp.Scheme -notin 'http','https' -or
        !$timestamp.Host -or $timestamp.UserInfo -or $timestamp.Fragment) {
        throw 'Expected an RFC 3161 timestamp service URL'
    }
    $cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
        Where-Object Thumbprint -eq $thumbprint
    if (!$cert -or !$cert.HasPrivateKey -or $cert.Subject -eq $cert.Issuer) {
        throw 'Expected a trusted code signing certificate with a private key in CurrentUser\My'
    }
    # Check Code Signing usage throughout the chain, including the issuing CA.
    $chain = [System.Security.Cryptography.X509Certificates.X509Chain]::new()
    try {
        [void]$chain.ChainPolicy.ApplicationPolicy.Add([System.Security.Cryptography.Oid]::new('1.3.6.1.5.5.7.3.3'))
        if (!$chain.Build($cert)) { throw "Invalid Code Signing chain: $($chain.ChainStatus.Status)" }
    } finally { $chain.Dispose() }
    # Tauri signs the NSIS payloads and installer before generating the updater signature.
    @{bundle=@{windows=@{
        certificateThumbprint=$cert.Thumbprint
        digestAlgorithm='sha256'
        timestampUrl=$timestamp.AbsoluteUri
        tsp=$true
    }}} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $Path -Encoding utf8NoBOM
}

function Assert-LinnexSignature([string]$File, [string]$Thumbprint) {
    $signature = Get-AuthenticodeSignature -LiteralPath $File
    Write-Host "$File — $($signature.Status) ($($signature.StatusMessage))"
    $tool = Get-WindowsSdkTool 'signtool.exe'
    & $tool verify /pa /all /tw /v $File
    if ($LASTEXITCODE -ne 0) { throw "SignTool verification failed for $File" }
    if ($signature.Status -ne 'Valid' -or $signature.SignatureType -ne 'Authenticode' -or
        $signature.SignerCertificate.Thumbprint -ne $Thumbprint -or !$signature.TimeStamperCertificate) {
        throw "Expected a trusted, timestamped Authenticode signature from the configured publisher on $File ($($signature.Status))"
    }
}

function Test-LinnexInstaller {
    param(
        [Parameter(Mandatory)][string]$Installer,
        [Parameter(Mandatory)][ValidateSet('x64','arm64')][string]$Architecture,
        [Parameter(Mandatory, ParameterSetName='Signed')][ValidatePattern('^[0-9a-fA-F]{40}$')][string]$Thumbprint,
        [Parameter(Mandatory, ParameterSetName='Unsigned')][switch]$AllowUnsigned
    )
    if (!$AllowUnsigned) { Assert-LinnexSignature $Installer $Thumbprint }
    $setup = Start-Process -FilePath $Installer -ArgumentList '/S' -Wait -PassThru
    if ($setup.ExitCode -ne 0) { throw "NSIS exited with $($setup.ExitCode)" }
    $dir = Join-Path $env:LOCALAPPDATA 'Linnex Desktop'
    foreach ($file in 'linnex-agent-app.exe','linnex-agent.exe','uninstall.exe') {
        $path = Join-Path $dir $file
        if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing $file" }
        if (!$AllowUnsigned) { Assert-LinnexSignature $path $Thumbprint }
        if ($file -ne 'uninstall.exe') { Assert-LinnexArchitecture $path $Architecture }
    }
    $app = Start-Process "$dir/linnex-agent-app.exe" -ArgumentList '--version' -Wait -PassThru
    if ($app.ExitCode -ne 0) { throw "linnex-agent-app --version exited with $($app.ExitCode)" }
}
