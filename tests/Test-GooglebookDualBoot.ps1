#requires -Version 5.1
param([string]$TempDir)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
. "$repo/tools/Install-GooglebookDualBoot.ps1"

if (-not $TempDir) {
    $TempDir = Join-Path ([IO.Path]::GetTempPath()) ('spx-dualboot-test-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
}
$null = New-Item -ItemType Directory -Path $TempDir -Force

try {
    # 1. Build a minimal valid synthetic GPT disk image (.img and .img.gz).
    $sectorSize = 512
    $totalSectors = 20480
    $rawPath = Join-Path $TempDir 'fixture.img'
    $gzPath = Join-Path $TempDir 'fixture.img.gz'

    $buf = New-Object byte[] ($totalSectors * $sectorSize)
    $buf[510] = 0x55
    $buf[511] = 0xaa

    $parts = @(
        @{ Index = 1; Name = 'super';    First = 2048;  Last = 6143;  Type = $script:GptBasicDataGuid },
        @{ Index = 2; Name = 'metadata'; First = 6144;  Last = 6271;  Type = $script:GptBasicDataGuid },
        @{ Index = 3; Name = 'misc';     First = 6272;  Last = 6399;  Type = $script:GptBasicDataGuid },
        @{ Index = 4; Name = 'SQ2PROBE'; First = 8192;  Last = 12287; Type = $script:GptEspGuid },
        @{ Index = 5; Name = 'userdata'; First = 12288; Last = 20440; Type = $script:GptBasicDataGuid }
    )

    $tableBytes = New-Object byte[] (128 * 128)
    foreach ($p in $parts) {
        $pos = ($p.Index - 1) * 128
        [Buffer]::BlockCopy($p.Type.ToByteArray(), 0, $tableBytes, $pos + 0, 16)
        [Buffer]::BlockCopy([Guid]::NewGuid().ToByteArray(), 0, $tableBytes, $pos + 16, 16)
        [Buffer]::BlockCopy([BitConverter]::GetBytes([uint64]$p.First), 0, $tableBytes, $pos + 32, 8)
        [Buffer]::BlockCopy([BitConverter]::GetBytes([uint64]$p.Last), 0, $tableBytes, $pos + 40, 8)
        $nameBytes = [Text.Encoding]::Unicode.GetBytes($p.Name)
        [Buffer]::BlockCopy($nameBytes, 0, $tableBytes, $pos + 56, [Math]::Min($nameBytes.Length, 72))
    }
    $tableCrc = [SpxDualBootNative]::ComputeCrc32($tableBytes, 0, $tableBytes.Length)
    [Buffer]::BlockCopy($tableBytes, 0, $buf, 1024, $tableBytes.Length)

    $hdr = New-Object byte[] 92
    [Buffer]::BlockCopy([Text.Encoding]::ASCII.GetBytes('EFI PART'), 0, $hdr, 0, 8)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint32]0x00010000), 0, $hdr, 8, 4)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint32]92), 0, $hdr, 12, 4)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint64]1), 0, $hdr, 24, 8)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint64]($totalSectors - 1)), 0, $hdr, 32, 8)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint64]34), 0, $hdr, 40, 8)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint64]($totalSectors - 34)), 0, $hdr, 48, 8)
    [Buffer]::BlockCopy([Guid]::NewGuid().ToByteArray(), 0, $hdr, 56, 16)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint64]2), 0, $hdr, 72, 8)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint32]128), 0, $hdr, 80, 4)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint32]128), 0, $hdr, 84, 4)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint32]$tableCrc), 0, $hdr, 88, 4)
    $hdrCrc = [SpxDualBootNative]::ComputeCrc32($hdr, 0, 92)
    [Buffer]::BlockCopy([BitConverter]::GetBytes([uint32]$hdrCrc), 0, $hdr, 16, 4)
    [Buffer]::BlockCopy($hdr, 0, $buf, 512, 92)

    [IO.File]::WriteAllBytes($rawPath, $buf)
    $fsOut = [IO.File]::Create($gzPath)
    try {
        $gz = New-Object System.IO.Compression.GZipStream($fsOut, [System.IO.Compression.CompressionMode]::Compress)
        try { $gz.Write($buf, 0, $buf.Length) } finally { $gz.Dispose() }
    } finally {
        $fsOut.Dispose()
    }

    # 2. Verify GPT parsing for both .img and .img.gz.
    foreach ($imgFile in @($rawPath, $gzPath)) {
        $parsed = Get-ValidatedImageInfo $imgFile
        if ($parsed.Partitions.Count -ne 5) { throw "Expected 5 partitions in $imgFile" }
        if ($parsed.LogicalImageBytes -ne ($totalSectors * $sectorSize)) { throw "Wrong logical size in $imgFile" }
    }

    # 3. Verify SameDisk partition planning puts userdata last and respects gap bounds.
    $parsedImg = Get-ValidatedImageInfo $gzPath
    $gap = [pscustomobject]@{
        StartOffset       = [long](100 * 1MB)
        EndOffset         = [long](132 * 1MB)
        SizeBytes         = [long](32 * 1MB)
        HasPartitionAfter = $true
    }
    $plan = Build-SameDiskPartitionPlan -ImageInfo $parsedImg -Gap $gap -RequestedDataSizeGB 0
    if ($plan[-1].Name -ne 'userdata') { throw 'userdata must be placed last in plan' }
    if (($plan[-1].TargetOffsetBytes + $plan[-1].TargetSizeBytes) -gt $gap.EndOffset) {
        throw 'Planned userdata exceeds gap end'
    }
    $sq2Plan = @($plan | Where-Object { $_.Name -eq 'SQ2PROBE' })[0]
    if ($sq2Plan.InitialTypeGuid -ne $script:GptBasicDataGuid -or $sq2Plan.FinalTypeGuid -ne $script:GptEspGuid) {
        throw 'SQ2PROBE initial/final GPT type mismatch'
    }

    # 4. Verify dual-boot grub.cfg generation (theme enabled vs -NoGrubTheme, LF only, no BOM, classes & IDs).
    $cfg = New-DualBootGrubConfig -Sq2ProbeUuid '9CF3-A1A5' -WindowsEspUuid 'B027-0512' -DefaultOS 'Windows' -TimeoutSeconds 7
    if ($cfg.Contains("`r")) { throw 'grub.cfg must use LF line endings only' }
    if ($cfg -notmatch 'set default=windows' -or $cfg -notmatch 'set timeout=7') { throw 'GRUB default/timeout mismatch' }
    if ($cfg -notmatch 'bootmgfw\.efi' -or $cfg -notmatch '/EFI/SQ2Nat/start\.efi') { throw 'Missing OS menuentry' }
    if ($cfg -notmatch 'theme/theme\.txt' -or $cfg -notmatch 'set gfxmode=2880x1920,auto' -or $cfg -notmatch 'insmod gfxmenu') {
        throw 'Default grub.cfg must include guarded HiDPI theme loader'
    }
    if ($cfg -match 'background_image') {
        throw 'grub.cfg must NOT invoke unsupported background_image command'
    }
    foreach ($cls in @('--class googlebook --id spx-single-user', '--class windows --id windows', '--class rescue --id spx-rescue', '--class reboot --id reboot', '--class shutdown --id halt')) {
        if (-not $cfg.Contains($cls)) { throw "Missing expected menuentry class/id pair: $cls" }
    }

    $cfgPlain = New-DualBootGrubConfig -Sq2ProbeUuid '9CF3-A1A5' -WindowsEspUuid 'B027-0512' -DefaultOS 'GooglebookOS' -TimeoutSeconds 5 -NoGrubTheme
    if ($cfgPlain.Contains("`r")) { throw 'Plain grub.cfg must use LF line endings only' }
    if ($cfgPlain -match 'theme/theme\.txt' -or $cfgPlain -match 'insmod gfxmenu') {
        throw '-NoGrubTheme must omit theme loader block'
    }
    if ($cfgPlain -notmatch 'set default=spx-single-user') { throw 'Plain grub.cfg default mismatch' }

    $cfgOut = Join-Path $TempDir 'grub.cfg'
    Write-Utf8NoBomLf $cfgOut $cfg
    $rawBytes = [IO.File]::ReadAllBytes($cfgOut)
    if ($rawBytes.Length -ge 3 -and $rawBytes[0] -eq 0xef -and $rawBytes[1] -eq 0xbb -and $rawBytes[2] -eq 0xbf) {
        throw 'grub.cfg must NOT have a UTF-8 BOM'
    }

    # 5. Verify UEFI boot order registration keeps GRUB first by default even when -DefaultOS Windows.
    $script:MockBcdCalls = New-Object System.Collections.Generic.List[string]
    $testGuid = '{11111111-2222-3333-4444-555555555555}'
    function Invoke-BcdEdit([string[]]$Arguments) {
        $joined = ($Arguments -join ' ')
        $script:MockBcdCalls.Add($joined)
        if ($joined -eq '/enum firmware') {
            return [pscustomobject]@{
                ExitCode = 0
                Output   = "Firmware Boot Manager`nidentifier {fwbootmgr}`n`nFirmware Application (101fffff)`nidentifier $testGuid`ndescription Googlebook OS`npath \EFI\GooglebookOS\BOOTAA64.EFI"
            }
        }
        return [pscustomobject]@{ ExitCode = 0; Output = 'The operation completed successfully.' }
    }

    $script:MockBcdCalls.Clear()
    $retGuid1 = Register-GooglebookUefiBootEntry -EfiPath '\EFI\GooglebookOS\BOOTAA64.EFI' -PartitionDeviceArg $null -RecordedGuid $testGuid -DefaultOS 'Windows'
    if ($retGuid1 -ne $testGuid) { throw 'Expected existing Googlebook BCD GUID' }
    if (-not $script:MockBcdCalls.Contains("/set {fwbootmgr} displayorder $testGuid /addfirst")) {
        throw '-DefaultOS Windows with default UefiBootOrder=GrubMenu MUST keep GRUB first (/addfirst)'
    }
    if ($script:MockBcdCalls.Contains('/set {fwbootmgr} displayorder {bootmgr} /addfirst')) {
        throw '-DefaultOS Windows with default UefiBootOrder=GrubMenu must NOT put {bootmgr} first'
    }

    $script:MockBcdCalls.Clear()
    $null = Register-GooglebookUefiBootEntry -EfiPath '\EFI\GooglebookOS\BOOTAA64.EFI' -PartitionDeviceArg $null -RecordedGuid $testGuid -DefaultOS 'Windows' -UefiBootOrder 'DirectWindows'
    if (-not $script:MockBcdCalls.Contains('/set {fwbootmgr} displayorder {bootmgr} /addfirst')) {
        throw 'UefiBootOrder=DirectWindows with -DefaultOS Windows must place {bootmgr} first'
    }

    $script:MockBcdCalls.Clear()
    $null = Register-GooglebookUefiBootEntry -EfiPath '\EFI\GooglebookOS\BOOTAA64.EFI' -PartitionDeviceArg $null -RecordedGuid $testGuid -DefaultOS 'GooglebookOS' -UefiBootOrder 'DirectWindows'
    if (-not $script:MockBcdCalls.Contains("/set {fwbootmgr} displayorder $testGuid /addfirst")) {
        throw '-DefaultOS GooglebookOS must always place GRUB first'
    }

    # 6. Verify Event ID 259 volume shrink blocker parser & remediation hints.
    $sviEvt = [pscustomobject]@{
        Properties = @(
            [pscustomobject]@{ Value = 'Local Disk (C:)' },
            [pscustomobject]@{ Value = '\\?\Volume{ed7a0380-0a04-4357-a195-8b2508d0f880}' },
            [pscustomobject]@{ Value = '\System Volume Information\{3808876b-c176-4e48-b7ae-04046e6cc752}::$DATA' },
            [pscustomobject]@{ Value = '0x325974f' }
        )
        Message = 'A volume shrink analysis was initiated on volume Local Disk (C:).'
    }
    $otherDriveEvt = [pscustomobject]@{
        Properties = @(
            [pscustomobject]@{ Value = 'Data (D:)' },
            [pscustomobject]@{ Value = '\\?\Volume{11111111-1111-1111-1111-111111111111}' },
            [pscustomobject]@{ Value = '\pagefile.sys::$DATA' },
            [pscustomobject]@{ Value = '0x1111' }
        )
        Message = 'A volume shrink analysis was initiated on volume Data (D:).'
    }
    $hintSvi = Get-VolumeShrinkBlockerHint -DriveLetter 'C:' -EventsOverride @($otherDriveEvt, $sviEvt)
    if ($hintSvi -notmatch 'vssadmin delete shadows' -or $hintSvi -notmatch '0x325974f') {
        throw "Unexpected System Volume Information shrink hint: $hintSvi"
    }

    $msgOnlyEvt = [pscustomobject]@{
        Properties = @()
        Message    = "A volume shrink analysis was initiated on volume Local Disk (C:).`r`n - The last unmovable file appears to be: \ProgramData\Microsoft\ClickToRun\ProductReleases\activeoperations.db::`$DATA`r`n - The last cluster of the file is: 0x33715cf"
    }
    $hintC2r = Get-VolumeShrinkBlockerHint -DriveLetter 'C' -EventsOverride @($msgOnlyEvt)
    if ($hintC2r -notmatch 'ClickToRunSvc' -or $hintC2r -notmatch 'activeoperations\.db') {
        throw "Unexpected ClickToRun message-fallback shrink hint: $hintC2r"
    }

    if ((Format-VolumeShrinkBlockerHint -UnmovablePath '\pagefile.sys::$DATA' -DriveLetter 'C') -notmatch 'No paging file') {
        throw 'Missing pagefile.sys remediation hint'
    }
    if ((Format-VolumeShrinkBlockerHint -UnmovablePath '\hiberfil.sys::$DATA' -DriveLetter 'C') -notmatch 'powercfg /h off') {
        throw 'Missing hiberfil.sys remediation hint'
    }
    if ((Format-VolumeShrinkBlockerHint -UnmovablePath '\Users\test\OneDrive\vault.vhdx::$DATA' -DriveLetter 'C') -notmatch 'onedrive\.exe /shutdown') {
        throw 'Missing OneDrive remediation hint'
    }

    # 7. Verify BitLocker helper predicates and GRUB theme directory sync.
    if (-not (Test-BitLockerProtectionActive 'On') -or -not (Test-BitLockerProtectionActive 'Protection On') -or (Test-BitLockerProtectionActive 'Off')) {
        throw 'Test-BitLockerProtectionActive predicate mismatch'
    }
    Assert-SameDiskBitLockerSafe -DiskNumber 0 -SkipCheck

    $themeSrc = Resolve-GrubThemeSourceDir
    if (-not $themeSrc) { throw 'Expected assets\grub-theme to be discovered by Resolve-GrubThemeSourceDir' }
    $themeSize = Get-DirectoryTotalBytes $themeSrc
    if ($themeSize -le 0 -or $themeSize -ge 1048576) {
        throw "Unexpected GRUB theme size: $themeSize bytes"
    }
    $themeDst = Join-Path $TempDir 'esp-theme'
    Sync-GrubThemeDirectory -SourceDir $themeSrc -DestinationDir $themeDst
    $syncedThemeBytes = [IO.File]::ReadAllBytes((Join-Path $themeDst 'theme.txt'))
    if ($syncedThemeBytes[0] -eq 0xef -or ([Text.Encoding]::UTF8.GetString($syncedThemeBytes)).Contains("`r")) {
        throw 'Synced theme.txt must remain UTF-8 without BOM and LF-only'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $themeDst 'icons\googlebook.png'))) {
        throw 'Synced theme directory is missing icons\googlebook.png'
    }

    Write-Output 'PASS: Googlebook dual-boot PowerShell/C# parser, planner, UEFI boot order, shrink diagnostics, and GRUB theme tests passed'
} finally {
    Remove-Item -LiteralPath $TempDir -Recurse -Force -ErrorAction SilentlyContinue
}
