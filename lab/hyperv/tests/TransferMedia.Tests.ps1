# Pester 3.4. Run: Invoke-Pester lab/hyperv/tests/TransferMedia.Tests.ps1
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $here '..\TransferMedia.ps1')

function New-TempLogPath {
    $dir = Join-Path ([IO.Path]::GetTempPath()) ('tm-test-' + [guid]::NewGuid().ToString('N'))
    Join-Path $dir 'custody.jsonl'
}
function Add-TestEntries([string]$LogPath, [int]$Count) {
    # Writes $Count real entries the way Move-TransferMedia.ps1 will: tail, build, append.
    for ($i = 1; $i -le $Count; $i++) {
        $tail = Get-CustodyTail -LogPath $LogPath
        $line = New-CustodyEntry -Seq ($tail.Seq + 1) -Media 'm2' -From 'vet-git01' -To 'tgta-import01' -Operator 'PC\user' `
            -Wiped $false -Bundle 'target-a-test-1' -ManifestSha256 ('ab' * 32) -PrevSha256 $tail.Sha256 -Time ([datetime]'2026-12-02T15:04:05Z')
        Add-CustodyEntry -LogPath $LogPath -Line $line
    }
}

Describe 'tables' {
    It 'm2 is a 64 GB media for target A with label SC-M2' {
        $TransferMedia['m2'].Label | Should Be 'SC-M2'
        $TransferMedia['m2'].Target | Should Be 'target_a'
        $TransferMedia['m2'].MaxGB | Should Be 64
    }
    It 'names the two media hosts and their enclaves' {
        $MediaHosts['vet-git01'] | Should Be 'vetting'
        $MediaHosts['tgta-import01'] | Should Be 'target_a'
        $MediaHosts.Count | Should Be 2
    }
    It 'uses SCSI controller 0, location 2' {
        $MediaSlot.ControllerType | Should Be 'SCSI'
        $MediaSlot.ControllerNumber | Should Be 0
        $MediaSlot.ControllerLocation | Should Be 2
    }
    It 'puts the VHDX under the lab root media folder' {
        Get-TransferMediaPath -Media m2 -LabRoot 'C:\lab' | Should Be 'C:\lab\media\m2.vhdx'
    }
    It 'refuses a media name that is not plain' {
        { Get-TransferMediaPath -Media '..\x' -LabRoot 'C:\lab' } | Should Throw
    }
}

Describe 'Test-TransferMove' {
    It 'allows vetting to target A' {
        $r = Test-TransferMove -Media m2 -From vet-git01 -To tgta-import01 -Wipe $false
        $r.Allowed | Should Be $true
        $r.Action | Should Be 'deliver'
    }
    It 'refuses -Wipe toward a target' {
        $r = Test-TransferMove -Media m2 -From vet-git01 -To tgta-import01 -Wipe $true
        $r.Allowed | Should Be $false
    }
    It 'refuses target to vetting without -Wipe, and says -Wipe' {
        $r = Test-TransferMove -Media m2 -From tgta-import01 -To vet-git01 -Wipe $false
        $r.Allowed | Should Be $false
        $r.Reason | Should Match '-Wipe'
    }
    It 'allows target to vetting with -Wipe' {
        $r = Test-TransferMove -Media m2 -From tgta-import01 -To vet-git01 -Wipe $true
        $r.Allowed | Should Be $true
        $r.Action | Should Be 'return'
    }
    It 'allows a first move to vetting only with -Wipe' {
        $ok = Test-TransferMove -Media m2 -From $null -To vet-git01 -Wipe $true
        $ok.Allowed | Should Be $true
        $ok.Action | Should Be 'create'
        $no = Test-TransferMove -Media m2 -From $null -To vet-git01 -Wipe $false
        $no.Allowed | Should Be $false
        $no.Reason | Should Match '-Wipe'
    }
    It 'treats an empty From like no source' {
        (Test-TransferMove -Media m2 -From '' -To vet-git01 -Wipe $true).Action | Should Be 'create'
    }
    It 'refuses a first move to a target' {
        (Test-TransferMove -Media m2 -From $null -To tgta-import01 -Wipe $false).Allowed | Should Be $false
        (Test-TransferMove -Media m2 -From $null -To tgta-import01 -Wipe $true).Allowed | Should Be $false
    }
    It 'refuses vetting to vetting' {
        $hosts = @{ 'vet-git01' = 'vetting'; 'vet-git02' = 'vetting'; 'tgta-import01' = 'target_a' }
        foreach ($w in $true, $false) {
            (Test-TransferMove -Media m2 -From vet-git01 -To vet-git02 -Wipe $w -HostTable $hosts).Allowed | Should Be $false
        }
        (Test-TransferMove -Media m2 -From vet-git01 -To vet-git01 -Wipe $false).Allowed | Should Be $false
    }
    It 'refuses target to target' {
        $hosts = @{ 'vet-git01' = 'vetting'; 'tgta-import01' = 'target_a'; 'tgta-import02' = 'target_a' }
        foreach ($w in $true, $false) {
            (Test-TransferMove -Media m2 -From tgta-import01 -To tgta-import02 -Wipe $w -HostTable $hosts).Allowed | Should Be $false
        }
        (Test-TransferMove -Media m2 -From tgta-import01 -To tgta-import01 -Wipe $true).Allowed | Should Be $false
    }
    It 'refuses any host outside the table, as source or destination' {
        foreach ($h in 'acquire01', 'vet-store01', 'tgta-pilot02') {
            (Test-TransferMove -Media m2 -From vet-git01 -To $h -Wipe $false).Allowed | Should Be $false
            (Test-TransferMove -Media m2 -From $h -To vet-git01 -Wipe $true).Allowed | Should Be $false
            (Test-TransferMove -Media m2 -From $null -To $h -Wipe $true).Allowed | Should Be $false
        }
    }
    It 'refuses a target that is not the media''s own' {
        $hosts = @{ 'vet-git01' = 'vetting'; 'tgta-import01' = 'target_a'; 'tgtb-import01' = 'target_b' }
        $r = Test-TransferMove -Media m2 -From vet-git01 -To tgtb-import01 -Wipe $false -HostTable $hosts
        $r.Allowed | Should Be $false
        $r.Reason | Should Match 'target_b'
        # and back from it
        (Test-TransferMove -Media m2 -From tgtb-import01 -To vet-git01 -Wipe $true -HostTable $hosts).Allowed | Should Be $false
    }
    It 'refuses an unknown media name' {
        $r = Test-TransferMove -Media m9 -From vet-git01 -To tgta-import01 -Wipe $false
        $r.Allowed | Should Be $false
        $r.Reason | Should Match 'm9'
    }
    It 'gives every refusal a reason that names the allowed moves' {
        $r = Test-TransferMove -Media m2 -From vet-git01 -To acquire01 -Wipe $false
        $r.Reason | Should Match 'Allowed moves'
    }
}

Describe 'custody log' {
    It 'builds a line with the keys in the spec order' {
        $line = New-CustodyEntry -Seq 3 -Media m2 -From vet-git01 -To tgta-import01 -Operator 'DESKTOP\user' -Wiped $false `
            -Bundle 'target-a-2026.12-1' -ManifestSha256 ('ab' * 32) -PrevSha256 ('cd' * 32) -Time ([datetime]'2026-12-02T15:04:05Z')
        $keys = ($line | ConvertFrom-Json).psobject.Properties.Name -join ','
        $keys | Should Be 'seq,time,media,from,to,operator,wiped,bundle,manifest_sha256,prev_sha256'
        $o = $line | ConvertFrom-Json
        $o.seq | Should Be 3
        $o.time | Should Be '2026-12-02T15:04:05Z'
        $o.operator | Should Be 'DESKTOP\user'
        $o.wiped | Should Be $false
        $o.manifest_sha256 | Should Be ('ab' * 32)
        $line | Should Not Match "`n"
    }
    It 'writes the time in UTC' {
        $local = [datetime]::SpecifyKind([datetime]'2026-12-02T15:04:05', 'Utc').ToLocalTime()
        $line = New-CustodyEntry -Seq 1 -Media m2 -From $null -To vet-git01 -Operator x -Wiped $true -Bundle $null -ManifestSha256 $null -PrevSha256 ('0' * 64) -Time $local
        ($line | ConvertFrom-Json).time | Should Be '2026-12-02T15:04:05Z'
    }
    It 'keeps null for a new media with no bundle' {
        $line = New-CustodyEntry -Seq 1 -Media m2 -From $null -To vet-git01 -Operator x -Wiped $true -Bundle $null -ManifestSha256 '' -PrevSha256 ('0' * 64) -Time ([datetime]'2026-12-02T15:04:05Z')
        $line | Should Match '"from":null'
        $line | Should Match '"bundle":null'
        $line | Should Match '"manifest_sha256":null'
        $line | Should Match '"wiped":true'
    }
    It 'builds a line whose prev is the hash of the previous line''s bytes' {
        $log = New-TempLogPath
        Add-TestEntries $log 2
        $bytes = [IO.File]::ReadAllBytes($log)
        $firstLf = [Array]::IndexOf($bytes, [byte]10)
        $first = New-Object byte[] $firstLf
        [Array]::Copy($bytes, $first, $firstLf)
        # Independent hash of those exact bytes
        $sha = [Security.Cryptography.SHA256]::Create()
        $expected = ([BitConverter]::ToString($sha.ComputeHash($first)) -replace '-', '').ToLower()
        $second = ([IO.File]::ReadAllLines($log))[1] | ConvertFrom-Json
        $second.prev_sha256 | Should Be $expected
        (([IO.File]::ReadAllLines($log))[0] | ConvertFrom-Json).prev_sha256 | Should Be ('0' * 64)
        Remove-Item -LiteralPath (Split-Path -Parent $log) -Recurse -Force
    }
    It 'hashes the same bytes that it appends' {
        $log = New-TempLogPath
        Add-TestEntries $log 1
        $line = ([IO.File]::ReadAllLines($log))[0]
        (Get-CustodyTail -LogPath $log).Sha256 | Should Be (Get-CustodyLineHash -Line $line)
        Remove-Item -LiteralPath (Split-Path -Parent $log) -Recurse -Force
    }
    It 'Test-CustodyLog passes a good log and names the edited line' {
        $log = New-TempLogPath
        Add-TestEntries $log 3
        $good = Test-CustodyLog -LogPath $log
        $good.Ok | Should Be $true
        $good.Lines | Should Be 3
        $good.BadLine | Should Be $null
        # Edit line 2 (change the destination). Line 3's prev_sha256 no longer matches.
        $lines = [IO.File]::ReadAllLines($log)
        $lines[1] = $lines[1] -replace 'tgta-import01', 'vet-git01'
        [IO.File]::WriteAllText($log, (($lines -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
        $bad = Test-CustodyLog -LogPath $log
        $bad.Ok | Should Be $false
        $bad.BadLine | Should Be 3
        Remove-Item -LiteralPath (Split-Path -Parent $log) -Recurse -Force
    }
    It 'Test-CustodyLog catches a deleted first line and a deleted middle line' {
        $log = New-TempLogPath
        Add-TestEntries $log 3
        $lines = [IO.File]::ReadAllLines($log)
        $enc = New-Object System.Text.UTF8Encoding($false)
        [IO.File]::WriteAllText($log, (($lines[1], $lines[2]) -join "`n") + "`n", $enc)
        (Test-CustodyLog -LogPath $log).BadLine | Should Be 1
        [IO.File]::WriteAllText($log, (($lines[0], $lines[2]) -join "`n") + "`n", $enc)
        $r = Test-CustodyLog -LogPath $log
        $r.Ok | Should Be $false
        $r.BadLine | Should Be 2
        Remove-Item -LiteralPath (Split-Path -Parent $log) -Recurse -Force
    }
    It 'Test-CustodyLog flags a line that is not JSON' {
        $log = New-TempLogPath
        Add-TestEntries $log 1
        [IO.File]::AppendAllText($log, "not json`n")
        $r = Test-CustodyLog -LogPath $log
        $r.Ok | Should Be $false
        $r.BadLine | Should Be 2
        Remove-Item -LiteralPath (Split-Path -Parent $log) -Recurse -Force
    }
    It 'Test-CustodyLog passes when there is no log yet' {
        $r = Test-CustodyLog -LogPath (New-TempLogPath)
        $r.Ok | Should Be $true
        $r.Lines | Should Be 0
    }
    It 'writes no BOM and LF endings' {
        $log = New-TempLogPath
        Add-TestEntries $log 2
        $bytes = [IO.File]::ReadAllBytes($log)
        ($bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) | Should Be $false
        $bytes -contains 13 | Should Be $false
        $bytes[$bytes.Length - 1] | Should Be 10
        @($bytes | Where-Object { $_ -eq 10 }).Count | Should Be 2
        Remove-Item -LiteralPath (Split-Path -Parent $log) -Recurse -Force
    }
    It 'writes a failed move to the errors log, one line, not into the chain' {
        $err = Join-Path (Split-Path -Parent (New-TempLogPath)) 'custody-errors.log'
        Add-CustodyErrorEntry -LogPath $err -Media m2 -From vet-git01 -To tgta-import01 -Operator 'PC	aylo' -Step 'release' -Message "PARTIAL: half-written`nbundle" -Time ([datetime]'2026-12-02T15:04:05Z')
        Add-CustodyErrorEntry -LogPath $err -Media m2 -From $null -To vet-git01 -Operator 'PC	aylo' -Step 'attach' -Message 'x'
        $lines = [IO.File]::ReadAllLines($err)
        $lines.Count | Should Be 2
        $o = $lines[0] | ConvertFrom-Json
        $o.step | Should Be 'release'
        $o.error | Should Match 'PARTIAL'
        $o.time | Should Be '2026-12-02T15:04:05Z'
        ($lines[1] | ConvertFrom-Json).from | Should Be $null
        Remove-Item -LiteralPath (Split-Path -Parent $err) -Recurse -Force
    }
    It 'refuses a line with a line break in it' {
        { Add-CustodyEntry -LogPath (New-TempLogPath) -Line "a`nb" } | Should Throw
    }
}

Describe 'Get-MediaHolders' {
    $path = 'C:\lab\media\m2.vhdx'
    It 'returns every VM holding the path' {
        Mock Get-VM { @([pscustomobject]@{ Name = 'vet-git01' }, [pscustomobject]@{ Name = 'tgta-import01' }, [pscustomobject]@{ Name = 'acquire01' }) }
        Mock Get-VMHardDiskDrive {
            switch ($VMName) {
                'vet-git01'     { [pscustomobject]@{ Path = 'C:\lab\vet-git01.vhdx' }; [pscustomobject]@{ Path = 'C:\LAB\media\m2.vhdx' } }
                'tgta-import01' { [pscustomobject]@{ Path = 'C:\lab\media\m2.vhdx' } }
                default         { [pscustomobject]@{ Path = 'C:\lab\acquire01.vhdx' } }
            }
        }
        $h = @(Get-MediaHolders -Path $path)
        $h.Count | Should Be 2
        ($h | Sort-Object) -join ',' | Should Be 'tgta-import01,vet-git01'
    }
    It 'returns nothing when no VM holds it' {
        Mock Get-VM { @([pscustomobject]@{ Name = 'vet-git01' }) }
        Mock Get-VMHardDiskDrive { [pscustomobject]@{ Path = 'C:\lab\vet-git01.vhdx' } }
        @(Get-MediaHolders -Path $path).Count | Should Be 0
    }
    It 'copes with a VM that has a drive with no path' {
        Mock Get-VM { @([pscustomobject]@{ Name = 'vet-git01' }) }
        Mock Get-VMHardDiskDrive { [pscustomobject]@{ Path = $null } }
        @(Get-MediaHolders -Path $path).Count | Should Be 0
    }
}
