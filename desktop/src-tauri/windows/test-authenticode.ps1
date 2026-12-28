# Never trust a test certificate on a developer or release machine.
param(
    [Parameter(Mandatory)][string]$Architecture,
    [Parameter(Mandatory)][string]$Target
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:GITHUB_WORKFLOW -ne 'desktop-authenticode') {
    throw 'Only run on an isolated GitHub-hosted Windows test runner'
}
. "$PSScriptRoot/authenticode.ps1"

function Assert-Rejected([scriptblock]$Action) {
    try { & $Action } catch { Write-Host "Rejected as expected: $_"; return }
    throw "Invalid input was accepted: $Action"
}

# Exercise the real Tauri/NSIS pipeline with two tiny PE fixtures and no production code.
$release = "../target/$Target/release"
New-Item -ItemType Directory -Force -Path $release,'binaries' | Out-Null
'int mainCRTStartup(void) { return 0; }' | Set-Content "$env:RUNNER_TEMP/fixture.c"
clang "--target=$Target" -fuse-ld=lld -nostdlib -Xlinker /entry:mainCRTStartup -Xlinker /subsystem:windows "$env:RUNNER_TEMP/fixture.c" -o "$release/linnex-agent-app.exe"
Copy-Item "$release/linnex-agent-app.exe" "binaries/linnex-agent-$Target.exe"
$config = "$env:RUNNER_TEMP/authenticode.json"
$env:WINDOWS_TIMESTAMP_URL = 'http://timestamp.digicert.com'
$env:WINDOWS_CERTIFICATE_THUMBPRINT = '0' * 40
Assert-Rejected { Write-LinnexSigningConfig $config }

$store = 'Cert:\CurrentUser\My'
$validFrom = (Get-Date).AddDays(-1)
$rootParams = @{
    Type = 'Custom'
    Subject = 'CN=Linnex CI temporary root'
    NotBefore = $validFrom
    CertStoreLocation = $store
    KeyExportPolicy = 'NonExportable'
    KeyUsage = 'CertSign','CRLSign','DigitalSignature'
    TextExtension = '2.5.29.19={critical}{text}ca=1&pathlength=0','2.5.29.37={text}1.3.6.1.5.5.7.3.3'
}
$ca = New-SelfSignedCertificate @rootParams
try {
    # The same online chain checks apply in CI. Supply a short-lived, empty CRL for the test CA.
    $crl = [System.Security.Cryptography.X509Certificates.CertificateRevocationListBuilder]::new()
    $crlPath = "$env:RUNNER_TEMP/ci.crl"
    [IO.File]::WriteAllBytes($crlPath, $crl.Build($ca, [bigint]1, [DateTimeOffset]::UtcNow.AddHours(1),
        [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1))
    $point = [System.Security.Cryptography.X509Certificates.CertificateRevocationListBuilder]::BuildCrlDistributionPointExtension([string[]]@(([uri]$crlPath).AbsoluteUri), $false)
    $cert = New-SelfSignedCertificate -NotBefore $validFrom -Extension $point -Type CodeSigningCert -Subject 'CN=Linnex CI temporary signer' -Signer $ca -CertStoreLocation $store -KeyExportPolicy NonExportable
    $env:WINDOWS_CERTIFICATE_THUMBPRINT = $cert.Thumbprint
    Assert-Rejected { Write-LinnexSigningConfig $config }
    $public = Export-Certificate -Cert $ca -FilePath "$env:RUNNER_TEMP/ci.cer"
    $trust = Import-Certificate -FilePath $public.FullName -CertStoreLocation Cert:\LocalMachine\Root
    certutil -user -addstore CA $crlPath
    $chain = [System.Security.Cryptography.X509Certificates.X509Chain]::new()
    [void]$chain.ChainPolicy.ApplicationPolicy.Add([System.Security.Cryptography.Oid]::new('1.3.6.1.5.5.7.3.3'))
    if (!$chain.Build($cert)) { throw "Invalid test chain: $($chain.ChainStatus.Status)" }
    Write-LinnexSigningConfig $config
    npx tauri bundle --ci --target $Target --bundles nsis --config $config --config '{"bundle":{"createUpdaterArtifacts":false}}'
    $installer = (Get-Item "$release/bundle/nsis/*-setup.exe").FullName
    Assert-Rejected { Assert-LinnexSignature $installer $ca.Thumbprint }
    $bytes = [IO.File]::ReadAllBytes($installer)
    $bytes[1024] = $bytes[1024] -bxor 1
    $broken = "$env:RUNNER_TEMP/tampered.exe"
    [IO.File]::WriteAllBytes($broken, $bytes)
    Assert-Rejected { Assert-LinnexSignature $broken $cert.Thumbprint }
    Test-LinnexInstaller -Installer $installer -Architecture $Architecture -Thumbprint $cert.Thumbprint
} finally {
    if ($trust) { Remove-Item "Cert:\LocalMachine\Root\$($ca.Thumbprint)" }
    if ($cert) { Remove-Item "$store\$($cert.Thumbprint)" -DeleteKey }
    Remove-Item "$store\$($ca.Thumbprint)" -DeleteKey
}
