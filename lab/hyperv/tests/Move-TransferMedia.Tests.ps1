# Pester 3.4. Run: Invoke-Pester lab/hyperv/tests/Move-TransferMedia.Tests.ps1
# Every Hyper-V cmdlet and Invoke-PxeSsh is mocked. A fake lab keeps the state, so a test can check
# the ORDER of the calls: nothing is detached before the guest said "release" is ok.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $here '..\LabCommon.ps1')
. (Join-Path $here '..\Move-TransferMedia.ps1') -Media m2   # dot-sourced: main body does not run

function New-Drive([string]$Path, [int]$Loc) {
    [pscustomobject]@{ Path = $Path; ControllerType = 'SCSI'; ControllerNumber = 0; ControllerLocation = $Loc }
}
function New-StepResult([string]$Step, [string]$VmName, [hashtable]$Extra = @{}) {
    $r = [ordered]@{ ok = $true; step = $Step; host = $VmName }
    foreach ($k in $Extra.Keys) { $r[$k] = $Extra[$k] }
    $r
}
function ConvertTo-CallbackLine($Result) {
    # The way Ansible's JSON result format prints a debug msg: one line, quotes escaped.
    $json = ([pscustomobject]$Result | ConvertTo-Json -Compress)
    '        "msg": "MEDIA_RESULT ' + $json.Replace('\', '\\').Replace('"', '\"') + '"'
}
function Reset-World {
    param([string]$Holder, [string]$HolderState = 'Running', [string]$DestState = 'Running')
    $root = Join-Path ([IO.Path]::GetTempPath()) ('mv-test-' + [guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory((Join-Path $root 'media'))
    $script:root = $root
    $script:vhd = Join-Path $root 'media\m2.vhdx'
    [IO.File]::WriteAllText($script:vhd, 'tiny')
    $script:vms = @{
        'vet-git01'     = [pscustomobject]@{ Name = 'vet-git01'; State = 'Running'; Drives = @() }
        'tgta-import01' = [pscustomobject]@{ Name = 'tgta-import01'; State = 'Running'; Drives = @((New-Drive 'C:\lab\tgta-data.vhdx' 1)) }
        'vet-store01'   = [pscustomobject]@{ Name = 'vet-store01'; State = 'Running'; Drives = @() }
    }
    if ($Holder) { $script:vms[$Holder].Drives += (New-Drive $script:vhd 2); $script:vms[$Holder].State = $HolderState }
    $dest = if ($Holder -eq 'vet-git01') { 'tgta-import01' } else { 'vet-git01' }
    $script:vms[$dest].State = $DestState
    $script:calls = New-Object System.Collections.ArrayList
    $script:stepResults = @{}
    $script:failAttach = $false
    $script:newVhdArgs = $null
    $script:preflightExit = 0
    $script:custodyAtArrive = $null
}
function Get-Thrown([scriptblock]$Block) {
    try { & $Block; $null } catch { $_.Exception.Message }
}
function Get-Calls { @($script:calls) }

Describe 'ConvertFrom-MediaResult' {
    It 'reads the line from the JSON callback form, with escaped quotes' {
        $out = "PLAY [x]`n" + (ConvertTo-CallbackLine (New-StepResult 'arrive' 'vet-git01' @{ formatted = $true; note = 'a "b"' })) + "`n}"
        $r = ConvertFrom-MediaResult -Output $out
        $r.ok | Should Be $true
        $r.step | Should Be 'arrive'
        $r.formatted | Should Be $true
        $r.note | Should Be 'a "b"'
    }
    It 'reads the plain form and strips colour codes' {
        $esc = [char]27
        $out = "$esc[0;32mok: [vet-git01] => MEDIA_RESULT {`"ok`": true, `"step`": `"release`", `"host`": `"vet-git01`"}$esc[0m"
        $out = $out -replace "\}$esc\[0m$", '}'
        (ConvertFrom-MediaResult -Output $out).step | Should Be 'release'
    }
    It 'strips a real ESC colour code in front of a plain result line' {
        $esc = [char]27
        $out = "$esc[0;32m" + 'MEDIA_RESULT {"ok": true, "step": "arrive", "host": "vet-git01"}'
        (ConvertFrom-MediaResult -Output $out).step | Should Be 'arrive'
    }
    It 'takes the last result when there are two' {
        $out = (ConvertTo-CallbackLine (New-StepResult 'release' 'a')) + "`n" + (ConvertTo-CallbackLine (New-StepResult 'arrive' 'a'))
        (ConvertFrom-MediaResult -Output $out).step | Should Be 'arrive'
    }
    It 'gives nothing when there is no result line' {
        ConvertFrom-MediaResult -Output "PLAY RECAP`nfailed=1" | Should BeNullOrEmpty
        ConvertFrom-MediaResult -Output '' | Should BeNullOrEmpty
    }
}

Describe 'Invoke-TransferMediaMain' {
    Mock Write-Host { }
    Mock Get-BootcAirgapRoot { 'C:\fake\bootc' }
    Mock Get-PxeUplinkIp { '172.20.209.115' }
    Mock Get-VM {
        if ($Name) { return $script:vms[$Name] }
        @($script:vms.Values)
    }
    Mock Get-VMHardDiskDrive {
        $n = [string]($VMName | Select-Object -First 1)
        $d = @($script:vms[$n].Drives)
        if ($null -ne $ControllerLocation) { $d = @($d | Where-Object { $_.ControllerLocation -eq $ControllerLocation }) }
        $d
    }
    Mock Remove-VMHardDiskDrive {
        $n = [string]($VMName | Select-Object -First 1)
        [void]$script:calls.Add("remove:$n")
        $script:vms[$n].Drives = @($script:vms[$n].Drives | Where-Object { $_.ControllerLocation -ne $ControllerLocation })
    }
    Mock Add-VMHardDiskDrive {
        $n = [string]($VMName | Select-Object -First 1)
        [void]$script:calls.Add("add:$n")
        if ($script:failAttach) { throw 'The disk is locked by another process.' }
        $script:vms[$n].Drives = @($script:vms[$n].Drives) + (New-Drive $Path $ControllerLocation)
    }
    Mock New-VHD {
        [void]$script:calls.Add('newvhd')
        $script:newVhdArgs = @{ Path = $Path; Dynamic = [bool]$Dynamic; SizeBytes = $SizeBytes }
    }
    Mock Remove-Item { [void]$script:calls.Add('rmfile') }
    Mock Invoke-PxeSsh {
        if ($Command -like 'test -f *') { [void]$script:calls.Add('ssh:preflight'); return [pscustomobject]@{ ExitCode = $script:preflightExit; Output = '' } }
        if ($Command -match '--tags (\w+) -l ([\w-]+)') {
            $step = $Matches[1]; $vm = $Matches[2]
            [void]$script:calls.Add("ssh:${step}:$vm")
            if ($step -eq 'arrive') { $script:custodyAtArrive = Test-Path -LiteralPath (Join-Path $script:root 'media\custody.jsonl') }
            $res = $script:stepResults["$step"]
            if (-not $res) { $res = New-StepResult $step $vm }
            return [pscustomobject]@{ ExitCode = $(if ($res.ok) { 0 } else { 2 }); Output = (ConvertTo-CallbackLine $res) }
        }
        throw "unexpected ssh command: $Command"
    }

    It 'moves vetting to target A in order and writes one custody line' {
        Reset-World -Holder 'vet-git01'
        $script:stepResults['release'] = New-StepResult 'release' 'vet-git01' @{ bundle = 'target-a-test-1'; manifest_sha256 = ('ab' * 32) }
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'tgta-import01' @{ formatted = $true }
        $r = Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root
        (Get-Calls) -join ',' | Should Be 'ssh:preflight,ssh:release:vet-git01,remove:vet-git01,add:tgta-import01,ssh:arrive:tgta-import01'
        $r.Action | Should Be 'deliver'
        $lines = @(Get-Content -LiteralPath (Join-Path $script:root 'media\custody.jsonl'))
        $lines.Count | Should Be 1
        $e = $lines[0] | ConvertFrom-Json
        $e.seq | Should Be 1
        $e.from | Should Be 'vet-git01'
        $e.to | Should Be 'tgta-import01'
        $e.bundle | Should Be 'target-a-test-1'
        $e.manifest_sha256 | Should Be ('ab' * 32)
        $e.wiped | Should Be $false
        $e.prev_sha256 | Should Be $CustodyGenesisHash
        (Test-CustodyLog -LogPath (Join-Path $script:root 'media\custody.jsonl')).Ok | Should Be $true
    }

    It 'chains a second move to the first' {
        Reset-World -Holder 'vet-git01'
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'tgta-import01' @{ formatted = $true }
        [void](Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root)
        $script:calls.Clear()
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'vet-git01' @{ formatted = $false }
        [void](Invoke-TransferMediaMain -Media m2 -To vet-git01 -Wipe -LabRoot $script:root)
        $log = Join-Path $script:root 'media\custody.jsonl'
        @(Get-Content -LiteralPath $log).Count | Should Be 2
        (Test-CustodyLog -LogPath $log).Ok | Should Be $true
    }

    It 'never detaches when release refuses, and the error names the .partial folder' {
        Reset-World -Holder 'vet-git01'
        $script:stepResults['release'] = [ordered]@{ ok = $false; step = 'release'; host = 'vet-git01'; error = 'PARTIAL'; detail = 'a .partial folder is on the media' }
        $msg = Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }
        $msg | Should Match '\.partial'
        $msg | Should Match 'attached to vet-git01'
        @(Get-Calls | Where-Object { $_ -like 'remove:*' -or $_ -like 'add:*' }).Count | Should Be 0
        Test-Path (Join-Path $script:root 'media\custody.jsonl') | Should Be $false
        $err = Get-Content -LiteralPath (Join-Path $script:root 'media\custody-errors.log') -Raw
        $err | Should Match 'release on vet-git01'
        $err | Should Match 'PARTIAL'
    }

    It 'says the PARTIAL action once, even when the guest detail already says it' {
        Reset-World -Holder 'vet-git01'
        $script:stepResults['release'] = [ordered]@{ ok = $false; step = 'release'; host = 'vet-git01'; error = 'PARTIAL'; detail = 'half-written bundle on the media (x.partial). Finish or remove it, then move again.' }
        $msg = Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }
        @([regex]::Matches($msg, 'Finish or remove it')).Count | Should Be 1
    }

    It 'refuses when a VM that is not a media host holds the media' {
        Reset-World -Holder 'vet-store01'
        { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root } | Should Throw
        @(Get-Calls).Count | Should Be 0
    }

    It 'refuses when two VMs hold the media' {
        Reset-World -Holder 'vet-git01'
        $script:vms['tgta-import01'].Drives += (New-Drive $script:vhd 3)
        (Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }) | Should Match 'More than one'
        @(Get-Calls).Count | Should Be 0
    }

    It 'refuses when slot 2 on the destination is taken' {
        Reset-World -Holder 'vet-git01'
        $script:vms['tgta-import01'].Drives += (New-Drive 'C:\lab\other.vhdx' 2)
        (Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }) | Should Match 'slot 2'
        @(Get-Calls).Count | Should Be 0
    }

    It 'refuses when the media is not at slot 2 on its source' {
        Reset-World -Holder 'vet-git01'
        $script:vms['vet-git01'].Drives = @((New-Drive $script:vhd 5))
        (Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }) | Should Match 'location 2'
        @(Get-Calls).Count | Should Be 0
    }

    It 'refuses when the destination VM is not running' {
        Reset-World -Holder 'vet-git01' -DestState 'Off'
        (Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }) | Should Match 'Start the lab'
        @(Get-Calls).Count | Should Be 0
    }

    It 'refuses the way back without -Wipe, and changes nothing' {
        Reset-World -Holder 'tgta-import01'
        (Get-Thrown { Invoke-TransferMediaMain -Media m2 -To vet-git01 -LabRoot $script:root }) | Should Match 'Wipe'
        @(Get-Calls).Count | Should Be 0
    }

    It 'refuses to create the media without -Wipe' {
        Reset-World
        { Invoke-TransferMediaMain -Media m2 -To vet-git01 -LabRoot $script:root } | Should Throw
        @(Get-Calls).Count | Should Be 0
    }

    It 'refuses to put the media into vetting from vetting, and into target A from nothing' {
        Reset-World -Holder 'vet-git01'
        $script:vms['vet-git01'].State = 'Running'
        { Invoke-TransferMediaMain -Media m2 -To vet-git01 -Wipe -LabRoot $script:root } | Should Throw
        Reset-World
        { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root } | Should Throw
        @(Get-Calls).Count | Should Be 0
    }

    It 'brings the media back with -Wipe: release, detach, delete, new 64 GB dynamic VHDX, attach, arrive, format' {
        Reset-World -Holder 'tgta-import01'
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'vet-git01' @{ formatted = $false }
        $r = Invoke-TransferMediaMain -Media m2 -To vet-git01 -Wipe -LabRoot $script:root
        (Get-Calls) -join ',' | Should Be 'ssh:preflight,ssh:release:tgta-import01,remove:tgta-import01,rmfile,newvhd,add:vet-git01,ssh:arrive:vet-git01,ssh:format:vet-git01'
        $script:newVhdArgs.Dynamic | Should Be $true
        $script:newVhdArgs.SizeBytes | Should Be (64GB)
        $script:newVhdArgs.Path | Should Be $script:vhd
        $r.Action | Should Be 'return'
        $e = (Get-Content -LiteralPath (Join-Path $script:root 'media\custody.jsonl') | Select-Object -First 1) | ConvertFrom-Json
        $e.wiped | Should Be $true
        $e.from | Should Be 'tgta-import01'
    }

    It 'creates the media from nothing with -Wipe, with no release and a null from' {
        Reset-World
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'vet-git01' @{ formatted = $false }
        $r = Invoke-TransferMediaMain -Media m2 -To vet-git01 -Wipe -LabRoot $script:root
        (Get-Calls) -join ',' | Should Be 'ssh:preflight,rmfile,newvhd,add:vet-git01,ssh:arrive:vet-git01,ssh:format:vet-git01'
        $r.Action | Should Be 'create'
        $e = (Get-Content -LiteralPath (Join-Path $script:root 'media\custody.jsonl') | Select-Object -First 1) | ConvertFrom-Json
        $e.from | Should BeNullOrEmpty
        $e.wiped | Should Be $true
    }

    It 'does not format a new drive that already has a filesystem' {
        Reset-World
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'vet-git01' @{ formatted = $true }
        (Get-Thrown { Invoke-TransferMediaMain -Media m2 -To vet-git01 -Wipe -LabRoot $script:root }) | Should Match 'already has a filesystem'
        @(Get-Calls | Where-Object { $_ -like 'ssh:format*' }).Count | Should Be 0
    }

    It 'changes nothing under -WhatIf: no ssh, no Hyper-V change, no log' {
        Reset-World -Holder 'vet-git01'
        $r = Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root -WhatIf
        @(Get-Calls).Count | Should Be 0
        Test-Path (Join-Path $script:root 'media\custody.jsonl') | Should Be $false
    }

    It 'skips release when the source VM is off, and the custody line names no bundle' {
        Reset-World -Holder 'vet-git01' -HolderState 'Off'
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'tgta-import01' @{ formatted = $true }
        [void](Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root 3>$null)
        (Get-Calls) -join ',' | Should Be 'ssh:preflight,remove:vet-git01,add:tgta-import01,ssh:arrive:tgta-import01'
        $e = (Get-Content -LiteralPath (Join-Path $script:root 'media\custody.jsonl') | Select-Object -First 1) | ConvertFrom-Json
        $e.bundle | Should BeNullOrEmpty
        $e.manifest_sha256 | Should BeNullOrEmpty
    }

    It 'writes the custody line right after the attach, before arrive runs' {
        Reset-World -Holder 'vet-git01'
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'tgta-import01' @{ formatted = $true }
        [void](Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root)
        $script:custodyAtArrive | Should Be $true
    }

    It 'keeps the custody line and logs the error when arrive fails after the attach' {
        Reset-World -Holder 'vet-git01'
        $script:stepResults['arrive'] = [ordered]@{ ok = $false; step = 'arrive'; host = 'tgta-import01'; error = 'NO_DEVICE'; detail = 'the disk did not appear' }
        $msg = Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }
        $msg | Should Match 'custody line #1'
        $msg | Should Match 'attached to tgta-import01'
        $msg | Should Match 'arrive on tgta-import01'
        $msg | Should Not Match 'No custody line was written'
        $log = Join-Path $script:root 'media\custody.jsonl'
        @(Get-Content -LiteralPath $log).Count | Should Be 1
        (Test-CustodyLog -LogPath $log).Ok | Should Be $true
        $err = Get-Content -LiteralPath (Join-Path $script:root 'media\custody-errors.log') -Raw
        $err | Should Match 'arrive on tgta-import01'
        $err | Should Match 'NO_DEVICE'
        # The media is not moved back or detached by the script
        @(Get-Calls | Where-Object { $_ -like 'remove:tgta*' }).Count | Should Be 0
    }

    It 'keeps the custody line and logs the error when format fails after a create' {
        Reset-World
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'vet-git01' @{ formatted = $false }
        $script:stepResults['format'] = [ordered]@{ ok = $false; step = 'format'; host = 'vet-git01'; error = 'WRONG_DEVICE'; detail = 'already has a signature' }
        $msg = Get-Thrown { Invoke-TransferMediaMain -Media m2 -To vet-git01 -Wipe -LabRoot $script:root }
        $msg | Should Match 'custody line #1'
        $msg | Should Match 'format on vet-git01'
        @(Get-Content -LiteralPath (Join-Path $script:root 'media\custody.jsonl')).Count | Should Be 1
        (Get-Content -LiteralPath (Join-Path $script:root 'media\custody-errors.log') -Raw) | Should Match 'format on vet-git01'
    }

    It 'refuses a source VM that is Paused, Saved or Starting, and changes nothing' {
        foreach ($state in 'Paused', 'Saved', 'Starting', 'Stopping') {
            Reset-World -Holder 'vet-git01' -HolderState $state
            $msg = Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }
            $msg | Should Match $state
            @(Get-Calls).Count | Should Be 0
        }
    }

    It 'says the media is attached to no VM when the attach fails, and writes no custody line' {
        Reset-World -Holder 'vet-git01'
        $script:failAttach = $true
        $msg = Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }
        $msg | Should Match 'attached to no VM'
        $msg | Should Match 'attach to tgta-import01'
        Test-Path (Join-Path $script:root 'media\custody.jsonl') | Should Be $false
    }

    It 'stops before any change when the playbook is not on the PXE VM' {
        Reset-World -Holder 'vet-git01'
        $script:preflightExit = 1
        (Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }) | Should Match 'not in'
        (Get-Calls) -join ',' | Should Be 'ssh:preflight'
    }

    It 'rejects a result for the wrong step' {
        Reset-World -Holder 'vet-git01'
        $script:stepResults['release'] = New-StepResult 'arrive' 'vet-git01'
        (Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }) | Should Match "answered for step 'arrive'"
        @(Get-Calls | Where-Object { $_ -like 'remove:*' }).Count | Should Be 0
    }

    Context 'when only the custody write fails' {
        Mock Add-CustodyEntry { throw 'disk full' } -ParameterFilter { $LogPath -like '*custody.jsonl' }
        It 'tells the operator which line to add' {
            Reset-World -Holder 'vet-git01'
            $script:stepResults['arrive'] = New-StepResult 'arrive' 'tgta-import01' @{ formatted = $true }
            $msg = Get-Thrown { Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root }
            $msg | Should Match 'Append this line'
            $msg | Should Match 'prev_sha256'
            $msg | Should Match 'attached to tgta-import01'
            @(Get-Calls | Where-Object { $_ -like 'ssh:arrive*' }).Count | Should Be 0
        }
    }

    It '-Status reads Hyper-V and the log only: no ssh and no change' {
        Reset-World -Holder 'vet-git01'
        $r = Invoke-TransferMediaMain -Media m2 -Status -LabRoot $script:root
        $r | Should Be 0
        @(Get-Calls).Count | Should Be 0   # no ssh, no attach, no detach
    }

    It '-Status works when the media is attached to no VM and there is no log' {
        Reset-World
        (Invoke-TransferMediaMain -Media m2 -Status -LabRoot $script:root) | Should Be 0
    }

    It '-Verify returns 0 for a good log and 1 for an edited one' {
        Reset-World -Holder 'vet-git01'
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'tgta-import01' @{ formatted = $true }
        [void](Invoke-TransferMediaMain -Media m2 -To tgta-import01 -LabRoot $script:root)
        $script:calls.Clear()
        $script:stepResults['arrive'] = New-StepResult 'arrive' 'vet-git01' @{ formatted = $false }
        [void](Invoke-TransferMediaMain -Media m2 -To vet-git01 -Wipe -LabRoot $script:root)
        (Invoke-TransferMediaMain -Media m2 -Verify -LabRoot $script:root) | Should Be 0
        $log = Join-Path $script:root 'media\custody.jsonl'
        $text = [IO.File]::ReadAllText($log).Replace('"to":"tgta-import01"', '"to":"vet-store01"')
        [IO.File]::WriteAllText($log, $text, (New-Object System.Text.UTF8Encoding($false)))
        (Invoke-TransferMediaMain -Media m2 -Verify -LabRoot $script:root) | Should Be 1
    }

    It 'refuses an unknown media name and a move with no -To' {
        Reset-World
        { Invoke-TransferMediaMain -Media m9 -To vet-git01 -Wipe -LabRoot $script:root } | Should Throw
        (Get-Thrown { Invoke-TransferMediaMain -Media m2 -LabRoot $script:root }) | Should Match '-To'
    }
}

Describe 'Invoke-MediaGuestStep' {
    It 'rejects a VM that is not a media host and a bad lab folder' {
        { Invoke-MediaGuestStep -Step release -VmName 'dc01' -BootcAirgapRoot 'x' -Ip '1.2.3.4' -PxeLabDir '~/l' } | Should Throw
        { Invoke-MediaGuestStep -Step release -VmName 'vet-git01' -BootcAirgapRoot 'x' -Ip '1.2.3.4' -PxeLabDir '~/l; rm -rf /' } | Should Throw
    }
    It 'throws when the output has no result line' {
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 4; Output = 'ssh: connect to host failed' } }
        (Get-Thrown { Invoke-MediaGuestStep -Step arrive -VmName 'vet-git01' -BootcAirgapRoot 'x' -Ip '1.2.3.4' -PxeLabDir '~/l' }) | Should Match 'no MEDIA_RESULT'
    }
    It 'builds the command with the JSON result format and the tag and host' {
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 0; Output = (ConvertTo-CallbackLine (New-StepResult 'arrive' 'tgta-import01' @{ formatted = $true })) } }
        [void](Invoke-MediaGuestStep -Step arrive -VmName 'tgta-import01' -BootcAirgapRoot 'x' -Ip '1.2.3.4' -PxeLabDir '~/l')
        Assert-MockCalled Invoke-PxeSsh -Times 1 -Exactly -ParameterFilter {
            $Command -like 'cd ~/l && timeout 900 lab/run-tools.sh env ANSIBLE_CALLBACK_RESULT_FORMAT=json *--tags arrive -l tgta-import01'
        }
    }
}
