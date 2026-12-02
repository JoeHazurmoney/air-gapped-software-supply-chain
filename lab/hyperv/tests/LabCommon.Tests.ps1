# Pester 3.4. Run: Invoke-Pester lab/hyperv/tests/LabCommon.Tests.ps1
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $here '..\LabCommon.ps1')

function New-VmNotFoundError([string]$Name) {
    # Shaped like the real Get-VM not-found error (measured 2026-11-26)
    New-Object System.Management.Automation.ErrorRecord ((New-Object System.InvalidOperationException "Hyper-V was unable to find a virtual machine with name '$Name'.")), 'InvalidParameter,Microsoft.HyperV.PowerShell.Commands.GetVM', ([System.Management.Automation.ErrorCategory]::InvalidArgument), $Name
}
function New-VmAccessDeniedError([string]$Name) {
    New-Object System.Management.Automation.ErrorRecord ((New-Object System.UnauthorizedAccessException "You do not have the required permission to complete this task.")), 'AccessDenied,Microsoft.HyperV.PowerShell.Commands.GetVM', ([System.Management.Automation.ErrorCategory]::PermissionDenied), $Name
}

Describe 'lab order' {
    It 'stop order is the eight VMs, PXE last' {
        (Get-LabStopOrder) -join ',' | Should Be 'tgta-pilot02,tgta-pilot01,tgta-import01,acquire01,dmz-git01,vet-git01,vet-store01,bootc-lab-pxe'
    }
    It 'stop order enumerates as eight items' {
        @(Get-LabStopOrder).Count | Should Be 8
        (@(Get-LabStopOrder))[0] | Should Be 'tgta-pilot02'
    }
    It 'start order is the exact reverse of stop order' {
        $stop = [string[]](Get-LabStopOrder)
        [array]::Reverse($stop)
        ($LabVms.Name) -join ',' | Should Be ($stop -join ',')
    }
    It 'never contains the wd2l VMs' {
        $LabVms.Name -contains 'wd2l-logsrv' | Should Be $false
        $LabVms.Name -contains 'wd2l-recv' | Should Be $false
    }
}

Describe 'Set-LabVmPolicy' {
    Mock Set-VM { }
    It 'fixes only the VM whose start action differs' {
        Mock Get-VM {
            $start = 'Nothing'
            if ($Name -eq 'vet-git01') { $start = 'StartIfRunning' }
            [pscustomobject]@{ Name = $Name; AutomaticStartAction = $start; AutomaticStopAction = 'ShutDown' }
        }
        $r = Set-LabVmPolicy -Names $LabVms.Name
        Assert-MockCalled Set-VM -Exactly 1 -Scope It
        Assert-MockCalled Set-VM -Exactly 1 -Scope It -ParameterFilter { $Name -eq 'vet-git01' -and $AutomaticStartAction -eq 'Nothing' }
        @($r | Where-Object Changed).Count | Should Be 1
    }
    It 'does nothing when all are correct' {
        Mock Get-VM { [pscustomobject]@{ Name = $Name; AutomaticStartAction = 'Nothing'; AutomaticStopAction = 'ShutDown' } }
        $r = Set-LabVmPolicy -Names $LabVms.Name
        Assert-MockCalled Set-VM -Exactly 0 -Scope It
        @($r).Count | Should Be 8
    }
    It 'skips a VM that does not exist, with a warning, and fixes the rest' {
        Mock Write-Warning { }
        Mock Get-VM {
            if ($Name -eq 'tgta-pilot02') { throw (New-VmNotFoundError $Name) }
            [pscustomobject]@{ Name = $Name; AutomaticStartAction = 'StartIfRunning'; AutomaticStopAction = 'ShutDown' }
        }
        $r = @(Set-LabVmPolicy -Names $LabVms.Name)
        $r.Count | Should Be 7
        @($r | Where-Object Name -eq 'tgta-pilot02').Count | Should Be 0
        Assert-MockCalled Set-VM -Exactly 7 -Scope It
        Assert-MockCalled Set-VM -Exactly 0 -Scope It -ParameterFilter { $Name -eq 'tgta-pilot02' }
        Assert-MockCalled Write-Warning -Scope It -ParameterFilter { $Message -like '*tgta-pilot02*' }
    }
    It 're-throws any other Get-VM error instead of skipping the VM' {
        Mock Get-VM {
            if ($Name -eq 'tgta-pilot02') { throw (New-VmAccessDeniedError $Name) }
            [pscustomobject]@{ Name = $Name; AutomaticStartAction = 'Nothing'; AutomaticStopAction = 'ShutDown' }
        }
        { Set-LabVmPolicy -Names $LabVms.Name } | Should Throw 'required permission'
    }
}

Describe 'Test-LabVmNotFound' {
    It 'is true for the real not-found shape' {
        Test-LabVmNotFound (New-VmNotFoundError 'x') | Should Be $true
    }
    It 'is false for an access-denied error' {
        Test-LabVmNotFound (New-VmAccessDeniedError 'x') | Should Be $false
    }
    It 'is false for an InvalidOperation error from the same cmdlet' {
        $e = New-Object System.Management.Automation.ErrorRecord ((New-Object System.InvalidOperationException 'busy')), 'InvalidOperation,Microsoft.HyperV.PowerShell.Commands.GetVM', ([System.Management.Automation.ErrorCategory]::InvalidOperation), 'x'
        Test-LabVmNotFound $e | Should Be $false
    }
}

Describe 'Get-PxeSshArgs' {
    $a = Get-PxeSshArgs -BootcAirgapRoot 'C:\x' -Ip '1.2.3.4'
    It 'has the pinned host key options' {
        $a -contains 'HostKeyAlias=bootc-lab-pxe' | Should Be $true
        $a -contains 'StrictHostKeyChecking=yes' | Should Be $true
        $a -contains 'BatchMode=yes' | Should Be $true
    }
    It 'bounds every ssh call (connect timeout and keepalive)' {
        $a -contains 'ConnectTimeout=10' | Should Be $true
        $a -contains 'ServerAliveInterval=15' | Should Be $true
        $a -contains 'ServerAliveCountMax=4' | Should Be $true
    }
    It 'ends with the target' { $a[-1] | Should Be 'labadmin@1.2.3.4' }
}

Describe 'Add-PxeHostKeyAlias' {
    $k = Join-Path $TestDrive 'k'
    & ssh-keygen.exe -q -t ed25519 -f $k -N '""' | Out-Null
    $pub = (Get-Content "$k.pub" -Raw).Trim().Split(' ')
    $fp = ((& ssh-keygen.exe -l -f "$k.pub") -split ' ')[1]
    $kh = Join-Path $TestDrive 'known_hosts'
    Set-Content $kh "1.2.3.4 $($pub[0]) $($pub[1])" -Encoding ASCII

    It 'adds the alias when the fingerprint matches an IP line' {
        Add-PxeHostKeyAlias $kh $fp | Should Be 'added'
        $lines = @(Get-Content $kh)
        $lines.Count | Should Be 2
        $lines[1] | Should Be "bootc-lab-pxe $($pub[0]) $($pub[1])"
    }
    It 'reports present on a second run, file unchanged' {
        Add-PxeHostKeyAlias $kh $fp | Should Be 'present'
        @(Get-Content $kh).Count | Should Be 2
    }
    It 'reports mismatch for another fingerprint and leaves the file alone' {
        $before = [IO.File]::ReadAllBytes($kh)
        Add-PxeHostKeyAlias $kh 'SHA256:nope' | Should Be 'mismatch'
        ([IO.File]::ReadAllBytes($kh) -join ',') | Should Be ($before -join ',')
    }
    It 'compares the fingerprint case-sensitively (case-only difference is a mismatch)' {
        $kh4 = Join-Path $TestDrive 'kh4'
        Set-Content $kh4 "1.2.3.4 $($pub[0]) $($pub[1])" -Encoding ASCII
        $before = [IO.File]::ReadAllBytes($kh4)
        Add-PxeHostKeyAlias $kh4 $fp.ToLower() | Should Be 'mismatch'
        ([IO.File]::ReadAllBytes($kh4) -join ',') | Should Be ($before -join ',')
        $kh5 = Join-Path $TestDrive 'kh5'
        Set-Content $kh5 "bootc-lab-pxe $($pub[0]) $($pub[1])" -Encoding ASCII
        Add-PxeHostKeyAlias $kh5 $fp.ToLower() | Should Be 'mismatch'
    }
    It 'reports mismatch when a second alias line has another key' {
        $k2 = Join-Path $TestDrive 'k2'
        & ssh-keygen.exe -q -t ed25519 -f $k2 -N '""' | Out-Null
        $pub2 = (Get-Content "$k2.pub" -Raw).Trim().Split(' ')
        $kh3 = Join-Path $TestDrive 'kh3'
        Set-Content $kh3 @("bootc-lab-pxe $($pub[0]) $($pub[1])", "bootc-lab-pxe $($pub2[0]) $($pub2[1])") -Encoding ASCII
        $before = [IO.File]::ReadAllBytes($kh3)
        Add-PxeHostKeyAlias $kh3 $fp | Should Be 'mismatch'
        ([IO.File]::ReadAllBytes($kh3) -join ',') | Should Be ($before -join ',')
    }
    It 'reports mismatch when no line matches and no alias exists' {
        $kh2 = Join-Path $TestDrive 'kh2'
        Set-Content $kh2 "1.2.3.4 $($pub[0]) $($pub[1])" -Encoding ASCII
        $before = [IO.File]::ReadAllBytes($kh2)
        Add-PxeHostKeyAlias $kh2 'SHA256:nope' | Should Be 'mismatch'
        ([IO.File]::ReadAllBytes($kh2) -join ',') | Should Be ($before -join ',')
    }
}

Describe 'Wait-Until' {
    It 'returns true when the test passes' { (Wait-Until { $true } -TimeoutSec 5 -IntervalSec 1 -What 'x') | Should Be $true }
    It 'returns false on timeout' { (Wait-Until { $false } -TimeoutSec 2 -IntervalSec 1 -What 'x') | Should Be $false }
}

Describe 'Get-PxeStdinBytes' {
    It 'drops a BOM and CRs, keeping the script bytes' {
        $f = Join-Path $TestDrive 'bom.sh'
        [IO.File]::WriteAllBytes($f, [byte[]](0xEF,0xBB,0xBF) + [Text.Encoding]::ASCII.GetBytes("#!/bin/bash`r`necho hi`r`n"))
        $b = Get-PxeStdinBytes -Path $f
        [Text.Encoding]::ASCII.GetString($b, 0, 2) | Should Be '#!'
        ($b -contains 13) | Should Be $false
        [Text.Encoding]::ASCII.GetString($b) | Should Be "#!/bin/bash`necho hi`n"
    }
}
