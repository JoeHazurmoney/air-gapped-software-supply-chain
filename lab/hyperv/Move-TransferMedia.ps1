#Requires -Modules Hyper-V
<#
.SYNOPSIS
  Moves the transfer media (a VHDX "drive") one way, from vetting to a target, with a custody log.
.DESCRIPTION
  P1-F0-S5. The media (m2) is in one place at a time. It goes only from the vetting host to its
  target host. It comes back only through -Wipe, which deletes the VHDX and makes a new empty one,
  so nothing from a target flows back into vetting. Every move appends one hash-chained line to
  $LabRoot\media\custody.jsonl, naming the bundle by the SHA-256 of its BUNDLE-MANIFEST.
  The rules, tables and the log are in TransferMedia.ps1.

  The guest steps (release, arrive, format) run on the PXE VM's Ansible, never by SSH from Windows:
  lab/playbooks/transfer_media_guest.yml. The script detaches the disk only after "release" said ok,
  because a hot-remove of a mounted XFS can hang the guest.

  A move changes nothing if any check fails first. A failed move writes no custody line. It writes
  $LabRoot\media\custody-errors.log, beside the custody log, with the step that failed, and it says
  where the media is now. Run the move again after fixing the cause.

  Do not move to or from vet-git01 from minute 47 to 58 of an hour, or while lab-running-jobs.sh lists a
  job: the vetting pipelines run there.
.PARAMETER Media
  The media name, m2.
.PARAMETER To
  The VM that receives the media: vet-git01 (vetting) or tgta-import01 (target A).
.PARAMETER Wipe
  Required to put media into vetting (first creation, or the way back from a target). Refused toward a target.
.PARAMETER Status
  Say where the media is and show the last custody line. Reads Hyper-V and the log only.
.PARAMETER Verify
  Check the custody log's hash chain. Reads the log only. Exit code 1 if the chain is broken.
.PARAMETER LabRoot
  The lab folder. Default %USERPROFILE%\HyperV\supply-chain, as New-SupplyChainVm.ps1 uses.
.PARAMETER PxeLabDir
  The lab copy on the PXE VM that holds lab/playbooks/transfer_media_guest.yml.
.PARAMETER BootcAirgapRoot
  The bootc-airgap checkout (for the PXE SSH key). Default: ..\..\..\architecture-bootc-airgap.
.EXAMPLE
  .\Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe        # create the media in vetting
.EXAMPLE
  .\Move-TransferMedia.ps1 -Media m2 -To tgta-import01          # deliver it to target A
.EXAMPLE
  .\Move-TransferMedia.ps1 -Media m2 -To vet-git01 -Wipe        # bring it back, wiped
.EXAMPLE
  .\Move-TransferMedia.ps1 -Media m2 -Status                    # where is it, and the last custody line
.EXAMPLE
  .\Move-TransferMedia.ps1 -Media m2 -Verify                    # check the custody log
.EXAMPLE
  .\Move-TransferMedia.ps1 -Media m2 -To tgta-import01 -WhatIf  # show the plan, change nothing
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$Media,
    [string]$To,
    [switch]$Wipe,
    [switch]$Status,
    [switch]$Verify,
    [string]$LabRoot = (Join-Path $env:USERPROFILE 'HyperV\supply-chain'),
    [string]$PxeLabDir = '~/supply-chain',
    [string]$BootcAirgapRoot
)

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $here 'LabCommon.ps1')
. (Join-Path $here 'TransferMedia.ps1')

# What the operator should do about each refusal from the guest steps.
$MediaErrorHints = @{
    PARTIAL       = 'A .partial folder is on the media, so a bundle is half written.'
    MANY_BUNDLES  = 'The media holds more than one bundle. One bundle per trip: remove the extra ones, then move again.'
    BUSY          = 'Something still uses the media. Stop it, then move again.'
    NOT_WRITER    = 'Only the vetting host formats the media.'
    WRONG_DEVICE  = 'The slot-2 disk is not the disk the guest expected.'
    WRONG_SIZE    = 'The disk is not the media size, so it is not touched.'
    NO_DEVICE     = 'The guest does not see the media disk.'
    WRONG_LABEL   = 'The disk does not carry the media label.'
    UNEXPECTED    = 'The playbook failed in a way it does not name. Read its output on the PXE VM.'
}

function ConvertFrom-MediaResult {
    # The MEDIA_RESULT line of one guest step, or $null. Ansible's JSON result format puts it on one
    # line inside a quoted "msg", with escapes; the plain form is handled too. The last one wins.
    [OutputType([pscustomobject])]
    param([string]$Output)
    $found = $null
    foreach ($raw in ($Output -split "`r?`n")) {
        $line = $raw -replace '\x1b\[[0-9;]*m', ''
        $m = [regex]::Match($line, '^\s*"msg":\s*"MEDIA_RESULT (?<j>.*)"\s*,?\s*$')
        if ($m.Success) {
            try { $found = ('"MEDIA_RESULT ' + $m.Groups['j'].Value + '"' | ConvertFrom-Json) -replace '^MEDIA_RESULT ', '' | ConvertFrom-Json } catch { }
            continue
        }
        $m = [regex]::Match($line, 'MEDIA_RESULT (?<j>\{.*\})\s*$')
        if ($m.Success) {
            try { $found = $m.Groups['j'].Value | ConvertFrom-Json } catch { }
        }
    }
    $found
}

function Invoke-MediaGuestStep {
    # Runs one tag of transfer_media_guest.yml on the PXE VM. Throws if the result line is missing,
    # is for another step or host, or says ok = false.
    [OutputType([pscustomobject])]
    param(
        [Parameter(Mandatory)][ValidateSet('release', 'arrive', 'format')][string]$Step,
        [Parameter(Mandatory)][string]$VmName,
        [string]$BootcAirgapRoot = $script:MediaPxeRoot,
        [string]$Ip = $script:MediaPxeIp,
        [string]$PxeLabDir = $script:MediaPxeLabDir
    )
    if (-not $MediaHosts.ContainsKey($VmName)) { throw "$VmName is not a media host." }
    if ($PxeLabDir -notmatch '^[~/\w.-]+$') { throw "Bad PxeLabDir '$PxeLabDir'." }
    # The JSON result format keeps the result on one line; the default format folds long lines.
    $cmd = "cd $PxeLabDir && timeout 900 lab/run-tools.sh env ANSIBLE_CALLBACK_RESULT_FORMAT=json ANSIBLE_NOCOLOR=1 ANSIBLE_FORCE_COLOR=0 " +
        "ansible-playbook lab/playbooks/transfer_media_guest.yml --tags $Step -l $VmName"
    $r = Invoke-PxeSsh -BootcAirgapRoot $BootcAirgapRoot -Ip $Ip -Command $cmd
    $res = ConvertFrom-MediaResult -Output ([string]$r.Output)
    if (-not $res) {
        $tail = (([string]$r.Output -split "`r?`n") | Select-Object -Last 6) -join "`n"
        throw "Step '$Step' on $VmName gave no MEDIA_RESULT line (ssh exit $($r.ExitCode)). Last output:`n$tail"
    }
    if ($res.step -ne $Step -or $res.host -ne $VmName) {
        throw "Step '$Step' on $VmName answered for step '$($res.step)' on '$($res.host)'."
    }
    if (-not $res.ok) {
        $hint = $MediaErrorHints[[string]$res.error]
        throw "Step '$Step' on $VmName refused ($($res.error)): $($res.detail) $hint"
    }
    if ([int]$r.ExitCode -ne 0) {
        throw "Step '$Step' on $VmName said ok but the playbook exited with $($r.ExitCode)."
    }
    $res
}

function Get-MediaSlotDrive {
    # The drive at media slot 2 on a VM, or nothing.
    param([Parameter(Mandatory)][string]$VmName)
    @(Get-VMHardDiskDrive -VMName $VmName -ControllerType $MediaSlot.ControllerType `
            -ControllerNumber $MediaSlot.ControllerNumber -ControllerLocation $MediaSlot.ControllerLocation)
}

function Get-MediaWhereText {
    # Where the media is, in words, for messages. Never throws.
    param([string]$VhdPath, [string]$Media)
    try {
        $h = @(Get-MediaHolders -Path $VhdPath)
        if ($h.Count -eq 0) { return "$Media is attached to no VM" }
        "$Media is attached to $($h -join ', ')"
    } catch {
        "where $Media is could not be read ($($_.Exception.Message))"
    }
}

function Invoke-TransferMediaMain {
    [CmdletBinding(SupportsShouldProcess)]
    param(
        [Parameter(Mandatory)][string]$Media,
        [string]$To,
        [switch]$Wipe,
        [switch]$Status,
        [switch]$Verify,
        [string]$LabRoot = (Join-Path $env:USERPROFILE 'HyperV\supply-chain'),
        [string]$PxeLabDir = '~/supply-chain',
        [string]$BootcAirgapRoot
    )
    if (-not $TransferMedia.ContainsKey($Media)) {
        throw "Unknown media '$Media'. Known media: $(($TransferMedia.Keys | Sort-Object) -join ', ')."
    }
    $mediaInfo = $TransferMedia[$Media]
    $vhd = Get-TransferMediaPath -Media $Media -LabRoot $LabRoot
    $logPath = Join-Path (Join-Path $LabRoot 'media') 'custody.jsonl'
    $errPath = Join-Path (Join-Path $LabRoot 'media') 'custody-errors.log'

    if ($Verify) {
        $v = Test-CustodyLog -LogPath $logPath
        if ($v.Ok) {
            Write-Host "Custody log OK: $($v.Lines) line(s), chain intact ($logPath)."
            return 0
        }
        Write-Host "Custody log BROKEN at line $($v.BadLine) of $($v.Lines) ($logPath)."
        return 1
    }

    $holders = @(Get-MediaHolders -Path $vhd)

    if ($Status) {
        if ($holders.Count -eq 0) { Write-Host "$Media is attached to no VM." }
        else { Write-Host "$Media is on $($holders -join ', ')." }
        if ($holders.Count -gt 1) { Write-Warning "More than one VM holds $Media. That must never be." }
        if ([IO.File]::Exists($vhd)) {
            $len = (New-Object IO.FileInfo $vhd).Length
            Write-Host ("File: {0} ({1:N1} MB on disk)" -f $vhd, ($len / 1MB))
        } else {
            Write-Host "File: $vhd does not exist yet."
        }
        $tail = Get-CustodyTail -LogPath $logPath
        if ($tail.Last) { Write-Host "Last custody line (#$($tail.Seq)): $($tail.Last | ConvertTo-Json -Compress)" }
        else { Write-Host 'No custody lines yet.' }
        return 0
    }

    # ---- Checks. Nothing changes until all of them pass. ----
    if (-not $To) { throw 'Say where to move the media: -To <vm>. (-Status shows where it is.)' }
    if ($holders.Count -gt 1) {
        throw "More than one VM holds $Media ($($holders -join ', ')). Detach it from all but one by hand, then run the move again."
    }
    $from = $null
    if ($holders.Count -eq 1) { $from = [string]$holders[0] }

    $verdict = Test-TransferMove -Media $Media -From $from -To $To -Wipe ([bool]$Wipe)
    if (-not $verdict.Allowed) { throw $verdict.Reason }
    $action = $verdict.Action

    $destVm = Get-VM -Name $To -ErrorAction Stop
    if ([string]$destVm.State -ne 'Running') {
        throw "$To is $($destVm.State). Start the lab first (Start-Lab.ps1): the guest must see the media arrive."
    }
    $held = @(Get-MediaSlotDrive -VmName $To)
    if ($held.Count -gt 0) {
        throw "SCSI slot 2 on $To already holds $($held[0].Path). The media needs that slot."
    }
    $sourceRunning = $false
    if ($from) {
        $srcDrive = @(Get-VMHardDiskDrive -VMName $from | Where-Object { $_.Path -ieq $vhd })
        $atSlot = ($srcDrive.Count -eq 1 -and [string]$srcDrive[0].ControllerType -eq $MediaSlot.ControllerType -and
            [int]$srcDrive[0].ControllerNumber -eq $MediaSlot.ControllerNumber -and [int]$srcDrive[0].ControllerLocation -eq $MediaSlot.ControllerLocation)
        if (-not $atSlot) {
            throw "$Media is attached to $from, but not at SCSI controller 0, location 2. The guest steps only handle slot 2, so fix it by hand first."
        }
        # Only an Off VM can be moved from without "release": nothing is mounted. Any other state
        # that is not Running (Paused, Saved, Starting...) may hold the disk open, so it is refused.
        $srcState = [string](Get-VM -Name $from -ErrorAction Stop).State
        if ($srcState -ne 'Running' -and $srcState -ne 'Off') {
            throw "$from is $srcState. Start it (Start-Lab.ps1) or shut it down, then move again. The guest must be Running to release the media, or Off."
        }
        $sourceRunning = ($srcState -eq 'Running')
    }

    $plan = @()
    if ($from -and $sourceRunning) { $plan += "release on $from (no .partial, hash the manifest, unmount, drop the disk)" }
    elseif ($from) { $plan += "$from is off: skip release" }
    if ($from) { $plan += "detach from $from" }
    if ($action -ne 'deliver') { $plan += "delete $vhd and make a new dynamic $($mediaInfo.MaxGB) GB VHDX" }
    $plan += "attach to $To at SCSI 0 location 2"
    $plan += "arrive on $To"
    if ($action -ne 'deliver') { $plan += "format on $To (XFS, label $($mediaInfo.Label))" }
    $plan += "append a custody line to $logPath"
    Write-Host "Move $Media ($action): $(if ($from) { $from } else { 'no VM' }) -> $To"
    foreach ($p in $plan) { Write-Host "  - $p" }

    if (-not $PSCmdlet.ShouldProcess("$Media ($(if ($from) { $from } else { 'no VM' }) -> $To)", "move: $($plan -join '; ')")) { return 0 }

    # ---- The PXE VM runs the guest steps. Look before anything is changed. ----
    $root = Get-BootcAirgapRoot -Path $BootcAirgapRoot
    $ip = Get-PxeUplinkIp -BootcAirgapRoot $root
    $script:MediaPxeRoot = $root
    $script:MediaPxeIp = $ip
    $script:MediaPxeLabDir = $PxeLabDir
    $t = Invoke-PxeSsh -BootcAirgapRoot $root -Ip $ip -Command "test -f $PxeLabDir/lab/playbooks/transfer_media_guest.yml"
    if ($t.ExitCode -ne 0) {
        throw "transfer_media_guest.yml is not in $PxeLabDir on the PXE VM ($ip). Copy the lab first (lab/README.md step 2). Nothing was changed."
    }

    $operator = "$env:USERDOMAIN\$env:USERNAME"
    $step = 'start'
    $recorded = $false
    $release = $null
    try {
        if ($from -and $sourceRunning) {
            $step = "release on $from"
            $release = Invoke-MediaGuestStep -Step release -VmName $from
        } elseif ($from) {
            Write-Warning "$from is off, so release was skipped. The custody line will name no bundle or hash."
        }

        if ($from) {
            $step = "detach from $from"
            try {
                Remove-VMHardDiskDrive -VMName $from -ControllerType $MediaSlot.ControllerType `
                    -ControllerNumber $MediaSlot.ControllerNumber -ControllerLocation $MediaSlot.ControllerLocation -ErrorAction Stop
            } catch {
                throw "Hyper-V could not detach the media from ${from}: $($_.Exception.Message). The media is still attached to $from, but the guest already dropped it, so restart $from before using it."
            }
            $after = @(Get-MediaHolders -Path $vhd)
            if ($after.Count -ne 0) { throw "After the detach, $($after -join ', ') still holds $Media. Not attaching it anywhere." }
        }

        if ($action -ne 'deliver') {
            $step = 'make the new VHDX'
            if ([IO.File]::Exists($vhd)) { Remove-Item -LiteralPath $vhd -Force -ErrorAction Stop }
            [void][IO.Directory]::CreateDirectory((Split-Path -Parent $vhd))
            [void](New-VHD -Path $vhd -Dynamic -SizeBytes ([int64]$mediaInfo.MaxGB * 1GB) -ErrorAction Stop)
        }

        $step = "attach to $To"
        try {
            Add-VMHardDiskDrive -VMName $To -Path $vhd -ControllerType $MediaSlot.ControllerType `
                -ControllerNumber $MediaSlot.ControllerNumber -ControllerLocation $MediaSlot.ControllerLocation -ErrorAction Stop
        } catch {
            throw "Hyper-V could not attach the media to ${To}: $($_.Exception.Message)"
        }

        # The media is on its new VM now, so this is when the move is recorded. A failure in the
        # guest steps after this is a separate problem, reported on its own.
        $step = 'write the custody line'
        $tail = Get-CustodyTail -LogPath $logPath
        $bundle = $null
        $manifest = $null
        if ($release) { $bundle = $release.bundle; $manifest = $release.manifest_sha256 }
        $line = New-CustodyEntry -Seq ($tail.Seq + 1) -Media $Media -From $from -To $To -Operator $operator `
            -Wiped ($action -ne 'deliver') -Bundle $bundle -ManifestSha256 $manifest -PrevSha256 $tail.Sha256 -Time ([datetime]::UtcNow)
        try {
            Add-CustodyEntry -LogPath $logPath -Line $line
        } catch {
            throw "The media is attached to $To, but the custody line could not be written: $($_.Exception.Message). Append this line to $logPath by hand: $line`nThe guest steps (arrive, then format after a wipe) have not run yet."
        }
        $recorded = $true

        $step = "arrive on $To"
        $arrive = Invoke-MediaGuestStep -Step arrive -VmName $To
        if ($action -ne 'deliver' -and $arrive.formatted) {
            throw "The new drive on $To already has a filesystem. A new VHDX must be blank, so it is not formatted. Something is wrong."
        }
        if ($action -eq 'deliver' -and -not $arrive.formatted) {
            throw "The drive that arrived on $To has no filesystem."
        }

        if ($action -ne 'deliver') {
            $step = "format on $To"
            [void](Invoke-MediaGuestStep -Step format -VmName $To)
        }
    } catch {
        $msg = $_.Exception.Message
        $where = Get-MediaWhereText -VhdPath $vhd -Media $Media
        try {
            Add-CustodyErrorEntry -LogPath $errPath -Media $Media -From $from -To $To -Operator $operator -Step $step -Message $msg
        } catch {
            Write-Warning "Could not write $errPath ($($_.Exception.Message))."
        }
        if ($recorded) {
            throw "The media moved and custody line #$($tail.Seq + 1) is written, but '$step' failed: $msg`nNow, $where. Do not move it again. Fix the cause and run that guest step by hand on the PXE VM (lab/README.md, section 18). $errPath has the step."
        }
        throw "Move failed at '$step': $msg`nNow, $where. No custody line was written. Fix the cause, then run the same move again ($errPath has the step)."
    }

    Write-Host ''
    Write-Host "$Media is on $To."
    Write-Host "Custody line #$($tail.Seq + 1): $line"
    [pscustomobject]@{ Media = $Media; From = $from; To = $To; Action = $action; CustodyLine = $line }
}

if ($MyInvocation.InvocationName -ne '.') {
    $result = Invoke-TransferMediaMain -Media $Media -To $To -Wipe:$Wipe -Status:$Status -Verify:$Verify -LabRoot $LabRoot `
        -PxeLabDir $PxeLabDir -BootcAirgapRoot $BootcAirgapRoot -WhatIf:$WhatIfPreference
    if ($result -is [int]) { exit $result }
}
