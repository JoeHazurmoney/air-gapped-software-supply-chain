# Pester 3.4. Run: Invoke-Pester lab/hyperv/tests/New-SupplyChainVm.Tests.ps1
# Every Hyper-V cmdlet the script calls is mocked in every test: no real VM is touched.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$script:vmScript = Join-Path $here '..\New-SupplyChainVm.ps1'
Import-Module Hyper-V   # loads the cmdlets (to mock) and the adapter type (below)

# A mock keeps the real cmdlet's parameter binding. Set-VMFirmware wants a real
# VMNetworkAdapter, so this one is made without a constructor and has no data.
$script:fakeNic = [System.Runtime.Serialization.FormatterServices]::GetUninitializedObject(
    [Microsoft.HyperV.PowerShell.VMNetworkAdapter])

# The real Rename-VMNetworkAdapter cannot bind that empty adapter from the pipeline (its VM
# property is null). This loose stand-in has the same name, so Pester mocks it instead.
# So the real cmdlet's pipeline binding is not tested here; only that the script renames.
function Rename-VMNetworkAdapter {
    param([Parameter(ValueFromPipeline = $true)]$InputObject, $NewName)
    process { }
}

function Set-FakeHyperV {
    # $Existing: what Get-VM -Name <host> returns ($null = the VM does not exist)
    param($Existing = $null)
    $vm = $Existing; $nic = $script:fakeNic   # closures below: a mock body does not see the test file's script scope
    Mock Get-VM ({ $vm }.GetNewClosure())
    Mock Get-VMSwitch { [pscustomobject]@{ Name = $Name; SwitchType = 'Private' } }
    Mock Get-VMNetworkAdapter ({ $nic }.GetNewClosure())
    Mock New-Item { }
    Mock New-VHD { }
    Mock New-VM { }
    Mock Set-VM { }
    Mock Rename-VMNetworkAdapter { }
    Mock Set-VMNetworkAdapter { }
    Mock Connect-VMNetworkAdapter { }
    Mock Add-VMNetworkAdapter { }
    Mock Add-VMHardDiskDrive { }
    Mock Set-VMFirmware { }
    Mock Start-VM { }
    Mock Stop-VM { }
    Mock Set-VMMemory { }
}

function New-FakeVm([string]$State, [long]$MemoryStartup) {
    [pscustomobject]@{ Name = 'tgta-pilot02'; State = $State; MemoryStartup = $MemoryStartup }
}

Describe 'New-SupplyChainVm install memory' {
    It 'tgta-pilot02 is created with 4 GB to install' {
        Set-FakeHyperV
        $out = (& $script:vmScript -Name tgta-pilot02 *>&1 | Out-String)
        Assert-MockCalled New-VM -Exactly 1 -Scope It -ParameterFilter { $MemoryStartupBytes -eq 4GB }
        $out | Should Match '2 GB'
        $out | Should Match '-Name tgta-pilot02 -ApplyRunMemory'
    }
    It 'tgta-import01 is created with 5 GB and a 100 GB data disk' {
        Set-FakeHyperV
        & $script:vmScript -Name tgta-import01 *>&1 | Out-Null
        Assert-MockCalled New-VM -Exactly 1 -Scope It -ParameterFilter { $MemoryStartupBytes -eq 5GB }
        Assert-MockCalled New-VHD -Exactly 1 -Scope It -ParameterFilter { $SizeBytes -eq 100GB }
        Assert-MockCalled Add-VMHardDiskDrive -Exactly 1 -Scope It -ParameterFilter { $ControllerLocation -eq 1 }
    }
    It 'an isolated host gets no uplink adapter' {
        Set-FakeHyperV
        & $script:vmScript -Name tgta-import01 *>&1 | Out-Null
        & $script:vmScript -Name tgta-pilot02 *>&1 | Out-Null
        Assert-MockCalled Add-VMNetworkAdapter -Exactly 0 -Scope It
    }
    It 'a new VM gets start action Nothing' {
        Set-FakeHyperV
        & $script:vmScript -Name tgta-pilot02 *>&1 | Out-Null
        Assert-MockCalled Set-VM -Exactly 1 -Scope It -ParameterFilter { $AutomaticStartAction -eq 'Nothing' }
    }
    It 'an explicit -InstallMemoryGB wins over the default' {
        Set-FakeHyperV
        & $script:vmScript -Name tgta-pilot02 -InstallMemoryGB 8 *>&1 | Out-Null
        Assert-MockCalled New-VM -Exactly 1 -Scope It -ParameterFilter { $MemoryStartupBytes -eq 8GB }
    }
}

Describe 'New-SupplyChainVm -ApplyRunMemory' {
    It 'ApplyRunMemory resizes a running VM and starts it again' {
        Set-FakeHyperV (New-FakeVm 'Running' 4GB)
        & $script:vmScript -Name tgta-pilot02 -ApplyRunMemory *>&1 | Out-Null
        Assert-MockCalled Stop-VM -Exactly 1 -Scope It -ParameterFilter { -not $TurnOff -and -not $Force -and -not $Save }
        Assert-MockCalled Stop-VM -Exactly 1 -Scope It
        Assert-MockCalled Set-VMMemory -Exactly 1 -Scope It -ParameterFilter { $StartupBytes -eq 2GB }
        Assert-MockCalled Start-VM -Exactly 1 -Scope It
        Assert-MockCalled New-VM -Exactly 0 -Scope It
    }
    It 'ApplyRunMemory leaves a VM that already matches' {
        Set-FakeHyperV (New-FakeVm 'Running' 2GB)
        & $script:vmScript -Name tgta-pilot02 -ApplyRunMemory *>&1 | Out-Null
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
        Assert-MockCalled Set-VMMemory -Exactly 0 -Scope It
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
    }
    It 'ApplyRunMemory resizes an Off VM and leaves it off' {
        Set-FakeHyperV (New-FakeVm 'Off' 4GB)
        & $script:vmScript -Name tgta-pilot02 -ApplyRunMemory *>&1 | Out-Null
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
        Assert-MockCalled Set-VMMemory -Exactly 1 -Scope It -ParameterFilter { $StartupBytes -eq 2GB }
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
    }
    It 'ApplyRunMemory refuses a VM that does not exist' {
        Set-FakeHyperV $null
        { & $script:vmScript -Name tgta-pilot02 -ApplyRunMemory *>&1 | Out-Null } | Should Throw 'does not exist'
        Assert-MockCalled New-VM -Exactly 0 -Scope It
        Assert-MockCalled Set-VMMemory -Exactly 0 -Scope It
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
    }
    It 'ApplyRunMemory refuses a VM in state Saved and changes nothing' {
        Set-FakeHyperV (New-FakeVm 'Saved' 4GB)
        { & $script:vmScript -Name tgta-pilot02 -ApplyRunMemory *>&1 | Out-Null } | Should Throw 'Saved'
        Assert-MockCalled Set-VMMemory -Exactly 0 -Scope It
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
        Assert-MockCalled Start-VM -Exactly 0 -Scope It
    }
    It 'ApplyRunMemory with ConnectUplink throws and changes nothing' {
        Set-FakeHyperV (New-FakeVm 'Running' 4GB)
        { & $script:vmScript -Name tgta-pilot02 -ApplyRunMemory -ConnectUplink *>&1 | Out-Null } | Should Throw 'separate steps'
        Assert-MockCalled Stop-VM -Exactly 0 -Scope It
        Assert-MockCalled Set-VMMemory -Exactly 0 -Scope It
        Assert-MockCalled Connect-VMNetworkAdapter -Exactly 0 -Scope It
        Assert-MockCalled Add-VMNetworkAdapter -Exactly 0 -Scope It
        Assert-MockCalled New-VM -Exactly 0 -Scope It
    }
    It 'ApplyRunMemory with ConnectUplink throws on a host that has an uplink, too' {
        Set-FakeHyperV (New-FakeVm 'Running' 4GB)
        { & $script:vmScript -Name acquire01 -ApplyRunMemory -ConnectUplink *>&1 | Out-Null } | Should Throw 'separate steps'
        Assert-MockCalled Connect-VMNetworkAdapter -Exactly 0 -Scope It
        Assert-MockCalled Set-VMMemory -Exactly 0 -Scope It
    }
}
