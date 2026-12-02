# Pester 3.4. Run: Invoke-Pester lab/hyperv/tests/Start-Lab.Tests.ps1
# Every test mocks Get-VM / Start-VM / SSH: no real VM or host is touched.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $here '..\LabCommon.ps1')
. (Join-Path $here '..\Start-Lab.ps1')   # dot-sourced: main body does not run

function New-VmNotFoundError([string]$Name) {
    # Shaped like the real Get-VM not-found error (measured 2026-11-26)
    New-Object System.Management.Automation.ErrorRecord ((New-Object System.InvalidOperationException "Hyper-V was unable to find a virtual machine with name '$Name'.")), 'InvalidParameter,Microsoft.HyperV.PowerShell.Commands.GetVM', ([System.Management.Automation.ErrorCategory]::InvalidArgument), $Name
}
function New-VmAccessDeniedError([string]$Name) {
    New-Object System.Management.Automation.ErrorRecord ((New-Object System.UnauthorizedAccessException "You do not have the required permission to complete this task.")), 'AccessDenied,Microsoft.HyperV.PowerShell.Commands.GetVM', ([System.Management.Automation.ErrorCategory]::PermissionDenied), $Name
}
function Set-FakeLab([hashtable]$States) { $script:vmState = $States }
function New-AllState([string]$S) { $h = @{}; foreach ($v in $LabVms) { $h[$v.Name] = $S }; $h }

Describe 'Invoke-LabStartMain' {
    Mock Get-VM {
        if ($script:missingVm -eq $Name) { throw (New-VmNotFoundError $Name) }
        if ($script:deniedVm -eq $Name) { throw (New-VmAccessDeniedError $Name) }
        [pscustomobject]@{ Name = $Name; State = $script:vmState[$Name] }
    }
    Mock Start-VM {
        if ($script:failStart -eq $Name) { Write-Error 'not enough memory'; return }
        if ($script:noopStart) { return }
        $script:started += $Name; $script:vmState[$Name] = 'Running'; $script:events += "start:$Name"
    }
    Mock Stop-VM { throw 'Stop-VM must never be called' }
    Mock Start-Sleep { }
    Mock Set-LabVmPolicy { [pscustomobject]@{ Name = 'x'; StartWas = 'Nothing'; StopWas = 'ShutDown'; Changed = $false } }
    Mock Set-VM { throw 'Set-VM must never be called for real' }
    Mock Get-BootcAirgapRoot { 'C:\fake-airgap' }
    Mock Get-PxeUplinkIp { '172.29.233.45' }
    Mock Add-PxeHostKeyAlias { 'present' }
    Mock Invoke-PxeSshStream { [pscustomobject]@{ ExitCode = $script:healthExit } }
    Mock Invoke-PxeSsh {
        $c = $Command
        if ($c -eq 'hostname') { return [pscustomobject]@{ ExitCode = 0; Output = 'bootc-lab-pxe' } }
        if ($c -like 'systemctl is-active dnsmasq*') { return [pscustomobject]@{ ExitCode = 0; Output = $script:dnsmasq } }
        if ($c -like 'curl*') { return [pscustomobject]@{ ExitCode = 0; Output = '401' } }
        if ($c -like 'test -f*') { return [pscustomobject]@{ ExitCode = $script:playbookExit; Output = '' } }
        if ($c -like 'ping*') {
            $script:events += $c
            $bad = $script:deadIp -and $c -like "*$($script:deadIp)*"
            return [pscustomobject]@{ ExitCode = [int][bool]$bad; Output = '' }
        }
        [pscustomobject]@{ ExitCode = 0; Output = '' }
    }

    BeforeEach {
        $script:missingVm = $null; $script:deniedVm = $null; $script:events = @(); $script:failStart = $null; $script:noopStart = $false; $script:started = @(); $script:dnsmasq = 'active'; $script:deadIp = $null; $script:playbookExit = 0; $script:healthExit = 0
    }
    function Run([hashtable]$p = @{}) { @(Invoke-LabStartMain -WaitSec 0 -IntervalSec 1 @p) | Select-Object -Last 1 }

    It 'starts all eight in order when all are off' {
        Set-FakeLab (New-AllState 'Off')
        $code = Run
        ($script:started -join ',') | Should Be 'bootc-lab-pxe,vet-store01,vet-git01,dmz-git01,acquire01,tgta-import01,tgta-pilot01,tgta-pilot02'
        $code | Should Be 0
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
    }
    It 'starts each VM only after the previous one answers on its lab address' {
        Set-FakeLab (New-AllState 'Off')
        Run | Out-Null
        $ev = @($script:events)
        $ix = { param($e) [array]::IndexOf($ev, $e) }
        $pg = { param($ip) [array]::IndexOf($ev, "ping -c1 -W2 $ip") }
        (& $ix 'start:vet-store01') | Should BeLessThan (& $pg '10.77.0.131')
        (& $pg '10.77.0.131') | Should BeLessThan (& $ix 'start:vet-git01')
        (& $ix 'start:vet-git01') | Should BeLessThan (& $pg '10.77.0.130')
        (& $pg '10.77.0.130') | Should BeLessThan (& $ix 'start:dmz-git01')
        (& $ix 'start:dmz-git01') | Should BeLessThan (& $pg '10.77.0.121')
        (& $pg '10.77.0.121') | Should BeLessThan (& $ix 'start:acquire01')
        (& $ix 'start:acquire01') | Should BeLessThan (& $pg '10.77.0.120')
        (& $pg '10.77.0.120') | Should BeLessThan (& $ix 'start:tgta-import01')
        (& $ix 'start:tgta-import01') | Should BeLessThan (& $pg '10.77.0.140')
        (& $pg '10.77.0.140') | Should BeLessThan (& $ix 'start:tgta-pilot01')
        (& $ix 'start:tgta-pilot01') | Should BeLessThan (& $pg '10.77.0.141')
        (& $pg '10.77.0.141') | Should BeLessThan (& $ix 'start:tgta-pilot02')
    }
    It 'waits for a silent VM before starting the next, then keeps going and reports it' {
        Set-FakeLab (New-AllState 'Off')
        $script:deadIp = '10.77.0.131'
        $code = Run
        $ev = @($script:events)
        $ev[[array]::IndexOf($ev, 'start:vet-store01') + 1] | Should Be 'ping -c1 -W2 10.77.0.131'
        ($script:started -join ',') | Should Be 'bootc-lab-pxe,vet-store01,vet-git01,dmz-git01,acquire01,tgta-import01,tgta-pilot01,tgta-pilot02'
        $code | Should Not Be 0
    }
    It 'prints the Set-LabVmPolicy result' {
        Set-FakeLab (New-AllState 'Running')
        Mock Format-Table { }
        Run | Out-Null
        Assert-MockCalled Set-LabVmPolicy -Exactly 1 -Scope It
        Assert-MockCalled Format-Table -Scope It -ParameterFilter { $Property -contains 'StartWas' }
    }
    It 'a failing Start-VM is reported, that VM is not waited for, and the run exits non-zero' {
        Set-FakeLab (New-AllState 'Off')
        $script:failStart = 'vet-git01'
        Mock Write-Host { $script:said += "$Object`n" }
        $script:said = ''
        $code = Run
        $script:said | Should Match 'Start-VM failed for vet-git01'
        Assert-MockCalled Invoke-PxeSsh -Exactly 0 -Scope It -ParameterFilter { $Command -eq 'ping -c1 -W2 10.77.0.130' }
        $code | Should Not Be 0
    }
    It 'a failing Start-VM on the PXE VM stops at once' {
        Set-FakeLab (New-AllState 'Off')
        $script:failStart = 'bootc-lab-pxe'
        $code = Run
        Assert-MockCalled Get-PxeUplinkIp -Exactly 0 -Scope It
        $code | Should Not Be 0
    }
    It 'does not suggest Restart-VM for a host that is Off' {
        $s = New-AllState 'Running'; $s['vet-git01'] = 'Off'; Set-FakeLab $s
        $script:deadIp = '10.77.0.130'
        # Start-VM does nothing here, so the VM stays Off and never answers.
        $script:noopStart = $true
        Mock Write-Host { $script:said += "$Object`n" }
        $script:said = ''
        Run | Out-Null
        $script:said | Should Not Match 'Restart-VM'
        $script:said | Should Match 'vet-git01 .*It is Off'
    }
    It 'starts no other VM until the PXE VM is ready; dnsmasq never active exits non-zero' {
        Set-FakeLab (New-AllState 'Off')
        $script:dnsmasq = 'inactive'
        $code = Run
        ($script:started -join ',') | Should Be 'bootc-lab-pxe'
        $code | Should Not Be 0
    }
    It 'does not start running VMs but still waits for their addresses' {
        Set-FakeLab (New-AllState 'Running')
        $code = Run
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
        foreach ($ip in '10.77.0.131', '10.77.0.130', '10.77.0.121', '10.77.0.120', '10.77.0.140', '10.77.0.141', '10.77.0.142') {
            Assert-MockCalled Invoke-PxeSsh -Exactly 1 -Scope It -ParameterFilter ([scriptblock]::Create("`$Command -eq 'ping -c1 -W2 $ip'"))
        }
        $code | Should Be 0
    }
    It 'names a host that never answers, suggests Restart-VM, and exits non-zero' {
        Set-FakeLab (New-AllState 'Running')
        $script:deadIp = '10.77.0.130'
        Mock Write-Host { $script:said += "$Object`n" }
        $script:said = ''
        $code = Run
        $script:said | Should Match 'vet-git01'
        $script:said | Should Match 'Restart-VM -Name vet-git01'
        $code | Should Not Be 0
    }
    It 'with -SkipHealth makes no run-tools.sh call' {
        Set-FakeLab (New-AllState 'Running')
        $code = Run @{ SkipHealth = $true }
        Assert-MockCalled Invoke-PxeSshStream -Exactly 0 -Scope It
        $code | Should Be 0
    }
    It 'runs the health playbook and passes on its exit code 0' {
        Set-FakeLab (New-AllState 'Running')
        $code = Run
        Assert-MockCalled Invoke-PxeSshStream -Exactly 1 -Scope It -ParameterFilter { $Command -like '*lab/run-tools.sh ansible-playbook lab/playbooks/lab_health.yml*' }
        $code | Should Be 0
    }
    It 'returns non-zero when the health run exits 2' {
        Set-FakeLab (New-AllState 'Running')
        $script:healthExit = 2
        (Run) | Should Not Be 0
    }
    It 'says to copy the lab first when lab_health.yml is missing' {
        Set-FakeLab (New-AllState 'Running')
        $script:playbookExit = 1
        Mock Write-Host { $script:said += "$Object`n" }
        $script:said = ''
        $code = Run
        $script:said | Should Match 'copy the lab first'
        Assert-MockCalled Invoke-PxeSshStream -Exactly 0 -Scope It
        $code | Should Not Be 0
    }
    It '-RecordPxeHostKey calls Add-PxeHostKeyAlias' {
        Set-FakeLab (New-AllState 'Running')
        $code = Run @{ RecordPxeHostKey = $true }
        Assert-MockCalled Add-PxeHostKeyAlias -Exactly 1 -Scope It
        $code | Should Be 0
    }
    It 'a mismatch stops before any SSH call' {
        Set-FakeLab (New-AllState 'Running')
        Mock Add-PxeHostKeyAlias { 'mismatch' }
        $code = Run @{ RecordPxeHostKey = $true }
        Assert-MockCalled Invoke-PxeSsh -Exactly 0 -Scope It
        Assert-MockCalled Invoke-PxeSshStream -Exactly 0 -Scope It
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
        $code | Should Not Be 0
    }
    It 'with -WhatIf starts nothing and makes no SSH call' {
        Set-FakeLab (New-AllState 'Off')
        $code = Run @{ WhatIf = $true }
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
        Assert-MockCalled Invoke-PxeSsh -Exactly 0 -Scope It
        $code | Should Be 0
    }
    It 'with -WhatIf -RecordPxeHostKey never calls Add-PxeHostKeyAlias' {
        Set-FakeLab (New-AllState 'Running')
        $code = Run @{ WhatIf = $true; RecordPxeHostKey = $true }
        Assert-MockCalled Add-PxeHostKeyAlias -Exactly 0 -Scope It
        $code | Should Be 0
    }
    It 'a Saved PXE VM fails fast with no Start-VM call' {
        $s = New-AllState 'Off'; $s['bootc-lab-pxe'] = 'Saved'; Set-FakeLab $s
        Mock Write-Host { $script:said += "$Object`
" }
        $script:said = ''
        $code = Run
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
        Assert-MockCalled Invoke-PxeSsh -Exactly 0 -Scope It
        $script:said | Should Match 'bootc-lab-pxe is Saved'
        $code | Should Not Be 0
    }
    It 'a Paused non-PXE VM fails fast with no Start-VM call' {
        $s = New-AllState 'Off'; $s['vet-git01'] = 'Paused'; Set-FakeLab $s
        Mock Write-Host { $script:said += "$Object`
" }
        $script:said = ''
        $code = Run
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
        $script:said | Should Match 'vet-git01 is Paused'
        $code | Should Not Be 0
    }
    It 're-throws a Get-VM error that is not a missing VM, and starts nothing' {
        Set-FakeLab (New-AllState 'Off')
        $script:deniedVm = 'tgta-pilot02'
        { Run } | Should Throw 'required permission'
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
        Assert-MockCalled Invoke-PxeSsh -Exactly 0 -Scope It
    }
    It 'refuses before starting anything when a lab VM does not exist' {
        Set-FakeLab (New-AllState 'Off')
        $script:missingVm = 'tgta-pilot02'
        Mock Write-Host { $script:said += "$Object`n" }
        $script:said = ''
        $code = Run
        $code | Should Be 1
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
        Assert-MockCalled Invoke-PxeSsh -Exactly 0 -Scope It
        $script:said | Should Match 'tgta-pilot02 does not exist'
        $script:said | Should Match 'step 16'
    }
    It 'a Get-PxeUplinkIp timeout gives a clear message and non-zero exit' {
        Set-FakeLab (New-AllState 'Running')
        Mock Get-PxeUplinkIp { throw 'PXE VM uplink IP not found within 300 s' }
        Mock Write-Host { $script:said += "$Object`
" }
        $script:said = ''
        $code = Run
        $script:said | Should Match 'uplink IP'
        $code | Should Not Be 0
    }
}
