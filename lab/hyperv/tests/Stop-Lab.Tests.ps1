# Pester 3.4. Run: Invoke-Pester lab/hyperv/tests/Stop-Lab.Tests.ps1
# Every test mocks Get-VM / Stop-VM: no real VM is touched.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $here '..\LabCommon.ps1')
. (Join-Path $here '..\Stop-Lab.ps1')   # dot-sourced: main body does not run

function New-VmNotFoundError([string]$Name) {
    # Shaped like the real Get-VM not-found error (measured 2026-11-26)
    New-Object System.Management.Automation.ErrorRecord ((New-Object System.InvalidOperationException "Hyper-V was unable to find a virtual machine with name '$Name'.")), 'InvalidParameter,Microsoft.HyperV.PowerShell.Commands.GetVM', ([System.Management.Automation.ErrorCategory]::InvalidArgument), $Name
}
function New-VmAccessDeniedError([string]$Name) {
    New-Object System.Management.Automation.ErrorRecord ((New-Object System.UnauthorizedAccessException "You do not have the required permission to complete this task.")), 'AccessDenied,Microsoft.HyperV.PowerShell.Commands.GetVM', ([System.Management.Automation.ErrorCategory]::PermissionDenied), $Name
}
function Set-FakeLab([hashtable]$States) { $script:vmState = $States }
function New-AllRunning { $h = @{}; foreach ($v in $LabVms) { $h[$v.Name] = 'Running' }; $h }

Describe 'Invoke-LabStop' {
    Mock Get-VM {
        if ($script:missingVm -eq $Name) { throw (New-VmNotFoundError $Name) }
        if ($script:deniedVm -eq $Name) { throw (New-VmAccessDeniedError $Name) }
        [pscustomobject]@{ Name = $Name; State = $script:vmState[$Name] }
    }
    Mock Stop-VM { if ($Name) { $script:stopped += $Name } }
    Mock Wait-LabVmOff { $script:vmState[$Name] = 'Off'; 'off' }

    BeforeEach { $script:stopped = @(); $script:missingVm = $null; $script:deniedVm = $null }

    It 'stops in Get-LabStopOrder order, never -Save or -TurnOff' {
        Set-FakeLab (New-AllRunning)
        $r = @(Invoke-LabStop -Vms $LabVms)
        ($script:stopped -join ',') | Should Be ((@(Get-LabStopOrder)) -join ',')
        Assert-MockCalled Stop-VM -Exactly 8 -Scope It
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It -ParameterFilter { $Save -or $TurnOff }
        @($r | Where-Object { $_.Action -eq 'shut down' }).Count | Should Be 8
        $r[0].Name | Should Be 'tgta-pilot02'
        $r[0].After | Should Be 'Off'
    }
    It 'does not stop a VM that is already off' {
        $s = New-AllRunning; $s['vet-git01'] = 'Off'; Set-FakeLab $s
        $r = @(Invoke-LabStop -Vms $LabVms)
        ($r | Where-Object Name -eq 'vet-git01').Action | Should Be 'already off'
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It -ParameterFilter { $Name -eq 'vet-git01' }
        Assert-MockCalled Stop-VM -Exactly 7 -Scope It
    }
    It 're-throws a Get-VM error that is not a missing VM, and stops nothing after it' {
        Set-FakeLab (New-AllRunning)
        $script:deniedVm = 'tgta-pilot02'
        { Invoke-LabStop -Vms $LabVms } | Should Throw 'required permission'
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
    }
    It 'marks a missing VM absent and stops the rest' {
        Set-FakeLab (New-AllRunning)
        $script:missingVm = 'tgta-pilot02'
        $r = @(Invoke-LabStop -Vms $LabVms)
        $r.Count | Should Be 8
        ($r | Where-Object Name -eq 'tgta-pilot02').Action | Should Be 'absent'
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It -ParameterFilter { $Name -eq 'tgta-pilot02' }
        Assert-MockCalled Stop-VM -Exactly 7 -Scope It
        (($script:stopped) -join ',') | Should Be 'tgta-pilot01,tgta-import01,acquire01,dmz-git01,vet-git01,vet-store01,bootc-lab-pxe'
        @($r | Where-Object { $_.Action -eq 'shut down' }).Count | Should Be 7
        (Get-LabStopExitCode $r) | Should Be 0
    }
    It 'on timeout without -Force stops the sequence' {
        Set-FakeLab (New-AllRunning)
        Mock Wait-LabVmOff { if ($Name -eq 'dmz-git01') { return 'timeout' }; $script:vmState[$Name] = 'Off'; 'off' }
        $r = @(Invoke-LabStop -Vms $LabVms)
        ($r | Where-Object Name -eq 'dmz-git01').Action | Should Be 'timed out'
        foreach ($n in 'vet-git01', 'vet-store01', 'bootc-lab-pxe') {
            ($r | Where-Object Name -eq $n).Action | Should Be 'not reached'
            Assert-MockCalled Stop-VM -Exactly 0 -Scope It -ParameterFilter { $Name -eq $n }
        }
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It -ParameterFilter { $TurnOff }
        (Get-LabStopExitCode $r) | Should Not Be 0
    }
    It 'on timeout with -Force turns off that VM only and continues' {
        Set-FakeLab (New-AllRunning)
        Mock Wait-LabVmOff { if ($Name -eq 'dmz-git01') { return 'timeout' }; $script:vmState[$Name] = 'Off'; 'off' }
        $r = @(Invoke-LabStop -Vms $LabVms -Force)
        ($r | Where-Object Name -eq 'dmz-git01').Action | Should Be 'turned off (-Force)'
        Assert-MockCalled Stop-VM -Exactly 1 -Scope It -ParameterFilter { $TurnOff -and $Name -eq 'dmz-git01' }
        Assert-MockCalled Stop-VM -Exactly 1 -Scope It -ParameterFilter { $TurnOff }
        ($r | Where-Object Name -eq 'bootc-lab-pxe').Action | Should Be 'shut down'
        Assert-MockCalled Stop-VM -Exactly 1 -Scope It -ParameterFilter { $Name -eq 'bootc-lab-pxe' }
        (Get-LabStopExitCode $r) | Should Be 0
    }
    It 'with -WhatIf stops nothing' {
        Set-FakeLab (New-AllRunning)
        $r = @(Invoke-LabStop -Vms $LabVms -WhatIf)
        @($r | Where-Object { $_.Action -eq 'planned (-WhatIf)' }).Count | Should Be 8
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
        @($r).Count | Should Be 8
    }
}

Describe 'Invoke-LabStop with a failed Stop-VM job' {
    Mock Get-VM { [pscustomobject]@{ Name = $Name; State = $script:vmState[$Name] } }
    Mock Wait-LabVmOff { if ($Name -eq 'dmz-git01') { return 'failed' }; $script:vmState[$Name] = 'Off'; 'off' }
    # A real (harmless, VM-free) background job that fails, so Receive-Job/Remove-Job are real.
    Mock Stop-VM {
        if ($TurnOff) { return }
        $script:stopped += $Name
        $j = Start-Job { throw 'no integration services' }
        $null = Wait-Job $j
        $script:lastJobId = $j.Id
        $j
    }
    Mock Write-Warning { }
    BeforeEach { $script:stopped = @(); $script:lastJobId = 0 }

    It 'records the reason, halts, shows the error and removes the job' {
        Set-FakeLab (New-AllRunning)
        $r = @(Invoke-LabStop -Vms $LabVms)
        ($r | Where-Object Name -eq 'dmz-git01').Action | Should Match '^stop failed: .*no integration services'
        foreach ($n in 'vet-git01', 'vet-store01', 'bootc-lab-pxe') {
            ($r | Where-Object Name -eq $n).Action | Should Be 'not reached'
        }
        Assert-MockCalled Write-Warning -Scope It -ParameterFilter { $Message -like '*no integration services*' }
        @(Get-Job -Id $script:lastJobId -ErrorAction SilentlyContinue).Count | Should Be 0
        (Get-LabStopExitCode $r) | Should Not Be 0
    }
    It 'never turns off for a failed job, even with -Force' {
        Set-FakeLab (New-AllRunning)
        $r = @(Invoke-LabStop -Vms $LabVms -Force)
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It -ParameterFilter { $TurnOff }
        ($r | Where-Object Name -eq 'vet-git01').Action | Should Be 'not reached'
    }
}

Describe 'Wait-LabVmOff' {
    It 'returns failed as soon as the job has failed' {
        Mock Get-VM { [pscustomobject]@{ State = 'Running' } }
        Wait-LabVmOff -Name x -TimeoutSec 600 -Job ([pscustomobject]@{ State = 'Failed' }) | Should Be 'failed'
    }
    It 'returns off when the VM is off' {
        Mock Get-VM { [pscustomobject]@{ State = 'Off' } }
        Wait-LabVmOff -Name x -TimeoutSec 600 -Job ([pscustomobject]@{ State = 'Running' }) | Should Be 'off'
    }
    It 'returns timeout when the deadline has passed' {
        Mock Get-VM { [pscustomobject]@{ State = 'Running' } }
        Wait-LabVmOff -Name x -TimeoutSec 0 | Should Be 'timeout'
    }
}

Describe 'Invoke-LabStopMain' {
    # SAFETY: Set-LabVmPolicy and Set-VM are mocked so no test can ever reconfigure a real VM.
    Mock Set-LabVmPolicy { [pscustomobject]@{ Name = 'x'; StartWas = 'Nothing'; StopWas = 'ShutDown'; Changed = $false } }
    Mock Set-VM { throw 'Set-VM must never be called for real' }
    Mock Get-VM { [pscustomobject]@{ Name = $Name; State = $script:vmState[$Name] } }
    Mock Stop-VM { }
    Mock Wait-LabVmOff { $script:vmState[$Name] = 'Off'; 'off' }
    Mock Get-BootcAirgapRoot { 'C:\fake' }
    Mock Get-PxeUplinkIp { '1.2.3.4' }
    Mock Write-Host { }
    Mock Format-Table { }
    # Pester 3 keeps a Mock made inside an It for the rest of the Describe: restore the defaults each time.
    BeforeEach {
        Mock Get-BootcAirgapRoot { 'C:ake' }
        Mock Get-PxeUplinkIp { '1.2.3.4' }
    }

    It 'runs Set-LabVmPolicy first, once, and never reaches Set-VM' {
        Set-FakeLab (New-AllRunning)
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 0; Output = '' } }
        Invoke-LabStopMain | Should Be 0
        Assert-MockCalled Set-LabVmPolicy -Exactly 1 -Scope It
        Assert-MockCalled Set-VM -Exactly 0 -Scope It
    }
    It 'with -WhatIf calls Set-LabVmPolicy (which only plans) and stops nothing' {
        Set-FakeLab (New-AllRunning)
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 0; Output = '' } }
        Invoke-LabStopMain -WhatIf | Out-Null
        Assert-MockCalled Set-LabVmPolicy -Exactly 1 -Scope It
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
    }
    It 'refuses (no stop) when the PXE uplink IP cannot be found' {
        Set-FakeLab (New-AllRunning)
        Mock Get-PxeUplinkIp { throw 'PXE VM uplink IP not found within 30 s' }
        Mock Invoke-PxeSsh { throw 'must not be called' }
        Mock Write-Warning { }
        Invoke-LabStopMain | Should Not Be 0
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
        Assert-MockCalled Write-Host -Scope It -ParameterFilter { "$Object" -like '*uplink IP*' }
    }
    It 'with -Force warns about an uplink IP that cannot be found and stops all eight' {
        Set-FakeLab (New-AllRunning)
        Mock Get-PxeUplinkIp { throw 'PXE VM uplink IP not found within 30 s' }
        Mock Invoke-PxeSsh { throw 'must not be called' }
        Mock Write-Warning { }
        Invoke-LabStopMain -Force | Should Be 0
        Assert-MockCalled Write-Warning -Scope It -ParameterFilter { $Message -like '*uplink IP*' }
        Assert-MockCalled Stop-VM -Exactly 8 -Scope It
    }
    It 'refuses when the bootc-airgap checkout is missing, and goes on with -Force' {
        Set-FakeLab (New-AllRunning)
        Mock Get-BootcAirgapRoot { throw 'bootc-airgap checkout not found: C:\nope' }
        Mock Invoke-PxeSsh { throw 'must not be called' }
        Mock Write-Warning { }
        Invoke-LabStopMain | Should Not Be 0
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
        Set-FakeLab (New-AllRunning)
        Invoke-LabStopMain -Force | Should Be 0
        Assert-MockCalled Stop-VM -Exactly 8 -Scope It
    }
    It 'asks Get-PxeUplinkIp for a short wait' {
        Set-FakeLab (New-AllRunning)
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 0; Output = '' } }
        Invoke-LabStopMain | Out-Null
        Assert-MockCalled Get-PxeUplinkIp -Scope It -ParameterFilter { $TimeoutSec -le 30 }
    }
    It 'refuses and stops nothing when a job is running' {
        Set-FakeLab (New-AllRunning)
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 0; Output = 'vet-git01 7 job 42 grp/proj' } }
        $code = Invoke-LabStopMain
        $code | Should Not Be 0
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
        Assert-MockCalled Write-Host -Scope It -ParameterFilter { "$Object" -like '*job 42*' }
    }
    It 'with -Force warns about the running job and goes on' {
        Set-FakeLab (New-AllRunning)
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 0; Output = 'vet-git01 7 job 42 grp/proj' } }
        Mock Write-Warning { }
        $code = Invoke-LabStopMain -Force
        $code | Should Be 0
        Assert-MockCalled Stop-VM -Exactly 8 -Scope It
        Assert-MockCalled Write-Warning -Scope It -ParameterFilter { $Message -like '*job 42*' }
    }
    It 'warns on UNKNOWN but does not refuse' {
        Set-FakeLab (New-AllRunning)
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 0; Output = 'UNKNOWN dmz-git01' } }
        Mock Write-Warning { }
        $code = Invoke-LabStopMain
        $code | Should Be 0
        Assert-MockCalled Write-Warning -Scope It -ParameterFilter { $Message -like '*UNKNOWN dmz-git01*' }
        Assert-MockCalled Stop-VM -Exactly 8 -Scope It
    }
    It 'skips the job check when the PXE VM is off' {
        $s = New-AllRunning; $s['bootc-lab-pxe'] = 'Off'; Set-FakeLab $s
        Mock Invoke-PxeSsh { throw 'must not be called' }
        $code = Invoke-LabStopMain
        $code | Should Be 0
        Assert-MockCalled Invoke-PxeSsh -Exactly 0 -Scope It
        Assert-MockCalled Stop-VM -Exactly 7 -Scope It
    }
    It 'refuses when the job check cannot run (ssh fails) unless -Force' {
        Set-FakeLab (New-AllRunning)
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 255; Output = 'Connection refused' } }
        Mock Write-Warning { }
        Invoke-LabStopMain | Should Not Be 0
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
    }
    It 'ignores a stray stderr line (warns, does not refuse)' {
        Set-FakeLab (New-AllRunning)
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 0; Output = "Warning: Permanently added 'x' to the list of known hosts." } }
        Mock Write-Warning { }
        Invoke-LabStopMain | Should Be 0
        Assert-MockCalled Stop-VM -Exactly 8 -Scope It
        Assert-MockCalled Write-Warning -Scope It -ParameterFilter { $Message -like '*Permanently added*' }
    }
    It 'refuses on a real job line even among stray lines' {
        Set-FakeLab (New-AllRunning)
        Mock Invoke-PxeSsh { [pscustomobject]@{ ExitCode = 0; Output = "Warning: noise`ndmz-git01 3 job 99 grp/proj" } }
        Mock Write-Warning { }
        Invoke-LabStopMain | Should Not Be 0
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
    }
}
