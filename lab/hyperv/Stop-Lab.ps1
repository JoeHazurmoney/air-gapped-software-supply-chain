#Requires -Modules Hyper-V
<#
.SYNOPSIS
  Stops the eight lab VMs gracefully, in order, PXE VM last.
.DESCRIPTION
  Order: tgta-pilot02, tgta-pilot01, tgta-import01, acquire01, dmz-git01, vet-git01, vet-store01, bootc-lab-pxe.
  Never Stop-VM -Save. A VM that does not exist yet is shown as 'absent' and the run goes on.
  Before stopping, asks both GitLabs (through the PXE VM) whether any CI job is running and
  refuses if one is. A graceful stop that exceeds the VM's limit stops the run (VMs after it
  are 'not reached'); with -Force that VM is turned off and the run continues.
  The testable core is Invoke-LabStop; the main body only runs when the file is executed,
  not when it is dot-sourced (guard: $MyInvocation.InvocationName -ne '.').
.PARAMETER Force
  Go on despite running jobs, and turn off (-TurnOff) a VM whose graceful stop timed out.
.PARAMETER BootcAirgapRoot
  The bootc-airgap checkout (for the PXE SSH key). Default: ..\..\..\architecture-bootc-airgap.
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [switch]$Force,
    [string]$BootcAirgapRoot
)

. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'LabCommon.ps1')

function Wait-LabVmOff {
    # Returns 'off', 'timeout', or 'failed' (the Stop-VM job reached Failed).
    [OutputType([string])]
    param([string]$Name, [int]$TimeoutSec, $Job)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ($true) {
        if ([string](Get-VM -Name $Name -ErrorAction Stop).State -eq 'Off') { return 'off' }
        if ($Job -and [string]$Job.State -eq 'Failed') { return 'failed' }
        if ((Get-Date) -ge $deadline) { return 'timeout' }
        Start-Sleep -Seconds 5
    }
}

function Invoke-LabStop {
    [CmdletBinding(SupportsShouldProcess)]
    param([pscustomobject[]]$Vms, [switch]$Force)
    $order = @(Get-LabStopOrder)
    $halted = $false
    foreach ($n in $order) {
        $vm = $Vms | Where-Object { $_.Name -eq $n }
        $absent = $false
        try {
            $before = [string](Get-VM -Name $n -ErrorAction Stop).State
        } catch {
            if (-not (Test-LabVmNotFound $_)) { throw }
            $absent = $true
            $before = '-'
        }
        $action = ''
        $after = $before
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if ($absent) {
            $action = 'absent'
        } elseif ($halted) {
            $action = 'not reached'
        } elseif ($before -eq 'Off') {
            $action = 'already off'
        } elseif (-not $PSCmdlet.ShouldProcess($n, "Stop-VM (graceful, up to $($vm.StopTimeoutSec) s)")) {
            $action = 'planned (-WhatIf)'
        } else {
            Write-Host "stopping $n (up to $($vm.StopTimeoutSec) s)..."
            $job = Stop-VM -Name $n -AsJob
            try {
                $wait = Wait-LabVmOff -Name $n -TimeoutSec $vm.StopTimeoutSec -Job $job
                if ($wait -eq 'off') {
                    $action = 'shut down'
                } elseif ($wait -eq 'failed') {
                    # A failed job is not a timeout: never -TurnOff for it, even with -Force.
                    $err = @()
                    if ($job) { Receive-Job -Job $job -ErrorAction SilentlyContinue -ErrorVariable err | Out-Null }
                    $reason = [string]$job.JobStateInfo.Reason
                    if ($err.Count -gt 0) { $reason = (@($err) | ForEach-Object { "$_" }) -join '; ' }
                    if (-not $reason) { $reason = 'unknown error' }
                    Write-Warning "Stop-VM failed for ${n}: $reason"
                    $action = "stop failed: $reason"
                    $halted = $true
                } elseif ($Force) {
                    if ($PSCmdlet.ShouldProcess($n, 'Stop-VM -TurnOff (graceful stop timed out)')) {
                        Write-Warning "$n did not shut down in $($vm.StopTimeoutSec) s; turning it off (-Force)"
                        if ($job) { Remove-Job -Job $job -Force -ErrorAction SilentlyContinue }
                        Stop-VM -Name $n -TurnOff
                        $action = 'turned off (-Force)'
                    } else {
                        $action = 'timed out'
                        $halted = $true
                    }
                } else {
                    $action = 'timed out'
                    $halted = $true
                }
            } finally {
                if ($job) { Remove-Job -Job $job -Force -ErrorAction SilentlyContinue }
            }
            $after = [string](Get-VM -Name $n -ErrorAction Stop).State
        }
        [pscustomobject]@{ Name = $n; Before = $before; Action = $action; After = $after; Seconds = [int]$sw.Elapsed.TotalSeconds }
    }
}

function Get-LabStopExitCode {
    param($Rows)
    if (@($Rows | Where-Object { $_.Action -eq 'timed out' -or $_.Action -eq 'not reached' -or $_.Action -like 'stop failed*' }).Count -gt 0) { return 1 }
    0
}

function Invoke-LabStopMain {
    [CmdletBinding(SupportsShouldProcess)]
    param([switch]$Force, [string]$BootcAirgapRoot)

    # AC4: first make sure no VM can be saved or auto-started by Windows (honours -WhatIf).
    Set-LabVmPolicy -WhatIf:$WhatIfPreference | Format-Table Name, StartWas, StopWas, Changed -AutoSize | Out-String | Write-Host

    $pxeState = [string](Get-VM -Name 'bootc-lab-pxe' -ErrorAction Stop).State
    if ($pxeState -ne 'Running') {
        Write-Host "bootc-lab-pxe is ${pxeState}: skipping the running-jobs check (cannot ask the GitLabs)."
    } else {
        # The VM is already Running, so a short wait is enough. A failure here is "cannot check",
        # handled below like a failed ssh: refuse unless -Force.
        try {
            $root = Get-BootcAirgapRoot -Path $BootcAirgapRoot
            $ip = Get-PxeUplinkIp -BootcAirgapRoot $root -TimeoutSec 30
            $jobsScript = Join-Path ($script:LabCommonDir) 'lab-running-jobs.sh'
            $res = Invoke-PxeSsh -BootcAirgapRoot $root -Ip $ip -Command 'bash -s' -StdinFile $jobsScript
        } catch {
            $res = [pscustomobject]@{ ExitCode = -1; Output = $_.Exception.Message }
        }
        $lines = @(([string]$res.Output) -split "`r?`n" | Where-Object { $_.Trim() })
        if ($res.ExitCode -ne 0) {
            $msg = "Could not check for running CI jobs (exit $($res.ExitCode)): $($res.Output)"
            if ($Force) { Write-Warning $msg } else { Write-Host "$msg`nRefusing to stop the lab. Use -Force to go on anyway."; return 1 }
        } else {
            $unknown = @($lines | Where-Object { $_ -match '^UNKNOWN ' })
            $jobs = @($lines | Where-Object { $_ -match '^\S+ \S+ job \d+ ' })
            $other = @($lines | Where-Object { $_ -notmatch '^UNKNOWN ' -and $_ -notmatch '^\S+ \S+ job \d+ ' })
            foreach ($u in $unknown) { Write-Warning "GitLab did not answer: $u (its VM may already be off)" }
            foreach ($o in $other) { Write-Warning "Unexpected output from the jobs check (ignored): $o" }
            if ($jobs.Count -gt 0) {
                if ($Force) {
                    Write-Warning ("CI jobs are running, going on because of -Force:`n" + ($jobs -join "`n"))
                } else {
                    Write-Host "CI jobs are running; refusing to stop the lab (use -Force to override):"
                    foreach ($j in $jobs) { Write-Host "  $j" }
                    return 1
                }
            }
        }
    }

    $rows = @(Invoke-LabStop -Vms $LabVms -Force:$Force -WhatIf:$WhatIfPreference)
    $rows | Format-Table Name, Before, Action, After, Seconds -AutoSize | Out-String | Write-Host
    Get-LabStopExitCode $rows
}

if ($MyInvocation.InvocationName -ne '.') {
    $code = Invoke-LabStopMain -Force:$Force -BootcAirgapRoot $BootcAirgapRoot -WhatIf:$WhatIfPreference
    exit $code
}
