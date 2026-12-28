function Get-WindowsSdkTool([string]$Name) {
    $bin = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits/10/bin'
    $tool = Get-ChildItem $bin -Directory -Filter '10.0.*' |
        Sort-Object { [version]$_.Name } -Descending |
        ForEach-Object { Join-Path $_.FullName "x64/$Name" } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if (!$tool) { throw "Windows 10/11 SDK missing $Name" }
    return $tool
}

function Assert-LinnexArchitecture([string]$File, [string]$Architecture) {
    $expected = @{ x64=0x8664; arm64=0xAA64 }[$Architecture]
    $reader = [IO.BinaryReader]::new([IO.File]::OpenRead($File))
    try {
        $reader.BaseStream.Position = 0x3c
        $reader.BaseStream.Position = $reader.ReadUInt32()
        if ($reader.ReadUInt32() -ne 0x4550 -or $reader.ReadUInt16() -ne $expected) {
            throw "Expected $Architecture PE in $File"
        }
    } finally { $reader.Dispose() }
}
