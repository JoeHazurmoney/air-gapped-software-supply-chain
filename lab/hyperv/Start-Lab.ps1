#Requires -Modules Hyper-V
<#
.SYNOPSIS
  Starts the eight lab VMs, PXE VM first, waits until each answers, then runs lab_health.
.DESCRIPTION
  Order: bootc-lab-pxe, vet-store01, vet-git01, dmz-git01, acquire01, tgta-import01, tgta-pilot01, tgta-pilot02.
  If a lab VM does not exist yet, nothing is started and the script says so. Only VMs whose State is Off
  are started; nothing is ever stopped. The PXE VM must be ready (ssh hostname, dnsmasq active,
  registry on 10.77.0.10:5000 answers 200/401) before any other VM is started. Each other host
  must answer a ping from the PXE VM (up to 300 s each). Then ~/supply-chain/lab/playbooks/lab_health.yml
  runs on the PXE VM with its output streamed; the script exits with its exit code.
  The testable core is Invoke-LabStartMain; the main body only runs when the file is executed,
  not when it is dot-sourced (guard: $MyInvocation.InvocationName -ne '.').
.PARAMETER SkipHealth
  Do not run lab_health.yml.
.PARAMETER RecordPxeHostKey
  First contact: add the 'bootc-lab-pxe' alias line to known_hosts_windows, but only if an
  existing line there has the expected fingerprint. A mismatch stops the script.
.PARAMETER BootcAirgapRoot
  The bootc-airgap checkout (for the PXE SSH key). Default: ..\..\..\architecture-bootc-airgap.
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [switch]$SkipHealth,
    [switch]$RecordPxeHostKey,
    [string]$BootcAirgapRoot
)

. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'LabCommon.ps1')

function Invoke-PxeSshStream {
    # Like Invoke-PxeSsh but the output reaches the console as it arrives (not collected).
    param([string]$BootcAirgapRoot, [string]$Ip, [string]$Command)
    $a = @(Get-PxeSshArgs -BootcAirgapRoot $BootcAirgapRoot -Ip $Ip) + $Command
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & ssh.exe @a 2>&1 | ForEach-Object { Write-Host "$_" }
        [pscustomobject]@{ ExitCode = $LASTEXITCODE }
    } finally { $ErrorActionPreference = $old }
}

function Test-PxeReady {
    param([string]$Root, [string]$Ip)
    $checks = @(
        @{ What = 'ssh to bootc-lab-pxe'; Cmd = 'hostname'; Ok = { param($o) $o -eq 'bootc-lab-pxe' } },
        @{ What = 'dnsmasq active'; Cmd = 'systemctl is-active dnsmasq'; Ok = { param($o) $o -eq 'active' } },
        @{ What = 'registry on 10.77.0.10:5000'; Cmd = "curl -sk --max-time 10 -o /dev/null -w '%{http_code}' https://10.77.0.10:5000/v2/"; Ok = { param($o) $o -eq '200' -or $o -eq '401' } }
    )
    foreach ($c in $checks) {
        $cmd = $c.Cmd; $ok = $c.Ok
        $test = {
            $r = Invoke-PxeSsh -BootcAirgapRoot $Root -Ip $Ip -Command $cmd
            ($r.ExitCode -eq 0) -and (& $ok ([string]$r.Output).Trim())
        }
        if (-not (Wait-Until -Test $test -TimeoutSec $script:WaitSec -IntervalSec $script:IntervalSec -What $c.What)) {
            Write-Host "bootc-lab-pxe is not ready: $($c.What) did not succeed within $($script:WaitSec) s."
            return $false
        }
    }
    $true
}

function Invoke-LabStartMain {
    [CmdletBinding(SupportsShouldProcess)]
    param(
        [switch]$SkipHealth,
        [switch]$RecordPxeHostKey,
        [string]$BootcAirgapRoot,
        [int]$WaitSec = 300,
        [int]$IntervalSec = 5
    )
    $script:WaitSec = $WaitSec
    $script:IntervalSec = $IntervalSec
    $root = Get-BootcAirgapRoot -Path $BootcAirgapRoot

    # Fail fast: only Running and Off are handled. A Saved/Paused VM would resume with a stale clock.
    # A VM that does not exist also stops the run, so a half-built lab never starts.
    $odd = @()
    $missing = @()
    foreach ($v in $LabVms) {
        try {
            $st = [string](Get-VM -Name $v.Name -ErrorAction Stop).State
        } catch {
            if (-not (Test-LabVmNotFound $_)) { throw }
            $missing += "$($v.Name) does not exist"
            continue
        }
        if ($st -ne 'Running' -and $st -ne 'Off') { $odd += "$($v.Name) is $st" }
    }
    if ($missing.Count -gt 0 -or $odd.Count -gt 0) {
        Write-Host "Not starting anything: $((@($missing) + @($odd)) -join '; ')."
        if ($missing.Count -gt 0) {
            Write-Host 'Create each missing VM first. lab/README.md step 16 shows how.'
        }
        if ($odd.Count -gt 0) {
            Write-Host 'Only Running and Off VMs are handled. A saved or paused VM resumes with a stale clock, which breaks TLS against the lab CA.'
            Write-Host 'Decide what to do with each: Start-VM it deliberately and check its clock, or remove its saved state (Remove-VMSavedState -VMName <vm>), then run this again.'
        }
        return 1
    }

    if ($RecordPxeHostKey) {
        $kh = Join-Path $root 'lab\.lab-secrets\known_hosts_windows'
        if ($PSCmdlet.ShouldProcess($kh, 'Record the bootc-lab-pxe alias line if the fingerprint matches')) {
            $res = Add-PxeHostKeyAlias -KnownHosts $kh -ExpectedFingerprint $PxeHostKeyFingerprint
            Write-Host "host key alias bootc-lab-pxe in ${kh}: $res"
            if ($res -eq 'mismatch') {
                Write-Host "No line with the expected key ($PxeHostKeyFingerprint) was found, or the alias holds another key. Not going on."
                return 1
            }
        }
    }

    Set-LabVmPolicy -WhatIf:$WhatIfPreference | Format-Table Name, StartWas, StopWas, Changed -AutoSize | Out-String | Write-Host

    if ($WhatIfPreference) {
        foreach ($v in $LabVms) {
            $s = [string](Get-VM -Name $v.Name -ErrorAction Stop).State
            if ($s -eq 'Off') { Write-Host "What if: Start-VM $($v.Name)" } else { Write-Host "$($v.Name): $s, would not be started" }
        }
        return 0
    }

    $started = @{}
    function Start-LabVmIfOff([string]$Name) {
        # Returns $false when Start-VM failed (the caller skips that VM's wait).
        $s = [string](Get-VM -Name $Name -ErrorAction Stop).State
        if ($s -eq 'Off') {
            Write-Host "starting $Name..."
            try {
                Start-VM -Name $Name -ErrorAction Stop
            } catch {
                Write-Host "Start-VM failed for ${Name}: $($_.Exception.Message)"
                return $false
            }
            $started[$Name] = $true
        } elseif ($s -eq 'Running') {
            Write-Host "$Name already running"
        } else {
            Write-Warning "$Name is $s (not Off): leaving it alone"
        }
        $true
    }

    $pxe = $LabVms[0]
    if (-not (Start-LabVmIfOff $pxe.Name)) { return 1 }
    try {
        $ip = Get-PxeUplinkIp -BootcAirgapRoot $root
    } catch {
        Write-Host "Could not find the PXE VM's uplink IP: $($_.Exception.Message)"
        Write-Host 'Check that bootc-lab-pxe booted and has an address on the uplink switch.'
        return 1
    }
    if (-not (Test-PxeReady -Root $root -Ip $ip)) { return 1 }

    $others = @($LabVms | Select-Object -Skip 1)

    # One at a time: start it, wait until it answers, then start the next (spares the memory/IO peak).
    $failed = @()
    foreach ($v in $others) {
        if (-not (Start-LabVmIfOff $v.Name)) { $failed += $v.Name; continue }
        $vmIp = $v.Ip
        $test = {
            (Invoke-PxeSsh -BootcAirgapRoot $root -Ip $ip -Command "ping -c1 -W2 $vmIp").ExitCode -eq 0
        }
        if (Wait-Until -Test $test -TimeoutSec $WaitSec -IntervalSec $IntervalSec -What "$($v.Name) ($vmIp) to answer") {
            Write-Host "$($v.Name) answers on $vmIp"
        } else {
            $state = [string](Get-VM -Name $v.Name -ErrorAction Stop).State
            if ($state -eq 'Running') { $hint = "Try: Restart-VM -Name $($v.Name)" } else { $hint = "It is $state; check why it stopped (Start-VM -Name $($v.Name) once the cause is fixed)." }
            Write-Host "$($v.Name) ($vmIp) did not answer within $WaitSec s. $hint"
            $failed += $v.Name
        }
    }

    $code = 0
    if ($failed.Count -gt 0) {
        Write-Host "Not answering: $($failed -join ', ')"
        $code = 1
    } elseif (-not $SkipHealth) {
        $t = Invoke-PxeSsh -BootcAirgapRoot $root -Ip $ip -Command 'test -f ~/supply-chain/lab/playbooks/lab_health.yml'
        if ($t.ExitCode -ne 0) {
            Write-Host 'lab_health.yml is not on the PXE VM: copy the lab first (lab/README.md step 2).'
            $code = 1
        } else {
            Write-Host 'running lab_health.yml...'
            $h = Invoke-PxeSshStream -BootcAirgapRoot $root -Ip $ip -Command 'cd ~/supply-chain && lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml'
            $code = [int]$h.ExitCode
            if ($code -ne 0) { Write-Host "lab_health exited with $code" }
        }
    }

    $sshArgs = (@(Get-PxeSshArgs -BootcAirgapRoot $root -Ip $ip) | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }) -join ' '
    Write-Host ''
    Write-Host "PXE VM uplink IP: $ip"
    Write-Host "SSH:    ssh.exe $sshArgs"
    Write-Host "Tunnel: ssh.exe -N -D 127.0.0.1:1080 $sshArgs"
    $code
}

if ($MyInvocation.InvocationName -ne '.') {
    $code = Invoke-LabStartMain -SkipHealth:$SkipHealth -RecordPxeHostKey:$RecordPxeHostKey -BootcAirgapRoot $BootcAirgapRoot -WhatIf:$WhatIfPreference
    exit $code
}
