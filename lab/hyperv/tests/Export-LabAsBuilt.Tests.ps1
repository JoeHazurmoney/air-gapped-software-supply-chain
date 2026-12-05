# Pester 3.4. Run: Invoke-Pester lab/hyperv/tests/Export-LabAsBuilt.Tests.ps1
# Every Hyper-V cmdlet is mocked: no real VM is read or changed.
# Mock bodies run inside the script under test, where $script: is that script's own scope,
# so the switches the mocks read are globals (cleaned up in AfterEach).
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$script:ExportScript = Join-Path $here '..\Export-LabAsBuilt.ps1'
. (Join-Path $here '..\LabCommon.ps1')

# Real Hyper-V enums come back as numbers from ConvertTo-Json. This stand-in lets the
# tests prove the script writes the name instead.
if (-not ('ExportTestStartAction' -as [type])) {
    Add-Type -TypeDefinition 'public enum ExportTestStartAction { Start = 0, Nothing = 1 }'
}

# The same name always gives the same id, so Get-VHD -VMId can find the VM again.
function New-FakeVmId([string]$Name) {
    $md5 = [System.Security.Cryptography.MD5]::Create()
    [guid]($md5.ComputeHash([Text.Encoding]::UTF8.GetBytes($Name)))
}
function New-FakeVm([string]$Name, [int]$Generation = 2) {
    [pscustomobject]@{
        Name = $Name; VMId = (New-FakeVmId $Name); Generation = $Generation; Version = '12.0'
        State = 'Running'; MemoryAssigned = 2147483648L; Uptime = [timespan]::FromSeconds(3725.9)
        Status = 'Operating normally'; CPUUsage = 4
        AutomaticStartAction = [ExportTestStartAction]::Nothing; AutomaticStartDelay = 0
        AutomaticStopAction = 'ShutDown'; CheckpointType = 'Production'
        Path = "C:\Users\someone\VMs\$Name"
    }
}
function Get-FakeDiskPath([string]$Name) { "C:\Users\someone\VMs\$Name\$Name.vhdx" }

Describe 'Export-LabAsBuilt.ps1' {
    BeforeEach {
        $script:oldProfile = $env:USERPROFILE
        $script:oldPc = $env:COMPUTERNAME
        $env:USERPROFILE = 'C:\Users\someone'
        $env:COMPUTERNAME = 'LABPC9'
        $script:out = Join-Path $TestDrive 'hyperv.json'
        Remove-Item -LiteralPath $script:out -ErrorAction SilentlyContinue
        $global:ExportTestMissing = $null
        $global:ExportTestVhdPathFails = $false
        $global:LASTEXITCODE = 0
    }
    AfterEach {
        $env:USERPROFILE = $script:oldProfile
        $env:COMPUTERNAME = $script:oldPc
        Remove-Variable -Name ExportTestMissing, ExportTestVhdPathFails -Scope Global -ErrorAction SilentlyContinue
    }

    Mock Get-VM {
        $names = @($LabVms | ForEach-Object { $_.Name }) + 'wd2l-recv'
        foreach ($n in $names) {
            if ($n -eq $global:ExportTestMissing) { continue }
            $g = if ($n -eq 'acquire01') { 1 } else { 2 }
            New-FakeVm $n $g
        }
    }
    Mock Get-VMProcessor { [pscustomobject]@{ Count = 4; ExposeVirtualizationExtensions = $true } }
    Mock Get-VMMemory { [pscustomobject]@{ Startup = 4294967296L; DynamicMemoryEnabled = $true; Minimum = 536870912L; Maximum = 8589934592L } }
    Mock Get-VMNetworkAdapter {
        [pscustomobject]@{ Name = 'Network Adapter'; SwitchName = 'lab-net'; MacAddress = '00155D010203'; DynamicMacAddressEnabled = $false }
    }
    Mock Get-VMHardDiskDrive {
        [pscustomobject]@{ PSTypeName = 'Microsoft.HyperV.PowerShell.HardDiskDrive'; ControllerType = 'SCSI'; ControllerNumber = 0; ControllerLocation = 0; Path = (Get-FakeDiskPath $VMName) }
    }
    Mock Get-VMDvdDrive {
        [pscustomobject]@{ PSTypeName = 'Microsoft.HyperV.PowerShell.DvdDrive'; ControllerNumber = 0; ControllerLocation = 1; Path = 'C:\Users\someone\iso\boot.iso' }
    }
    Mock Get-VHD {
        if ($Path) {
            if ($global:ExportTestVhdPathFails) { throw 'The file is in use.' }
            $p = $Path
        } else {
            $p = Get-FakeDiskPath (@(Get-VM | Where-Object { $_.VMId -eq @($VMId)[0] })[0].Name)
        }
        [pscustomobject]@{ Path = $p; VhdType = 'Dynamic'; Size = 64424509440L; FileSize = 9835642880L; LogicalSectorSize = 512 }
    }
    Mock Get-VMFirmware {
        [pscustomobject]@{
            SecureBoot = 'On'; SecureBootTemplate = 'MicrosoftUEFICertificateAuthority'
            BootOrder = @(
                [pscustomobject]@{ BootType = 'Drive'; Device = [pscustomobject]@{ PSTypeName = 'Microsoft.HyperV.PowerShell.HardDiskDrive'; Path = (Get-FakeDiskPath $VMName) } }
                [pscustomobject]@{ BootType = 'Network'; Device = [pscustomobject]@{ PSTypeName = 'Microsoft.HyperV.PowerShell.VMNetworkAdapter'; SwitchName = 'lab-net' } }
                [pscustomobject]@{ BootType = 'Drive'; Device = [pscustomobject]@{ PSTypeName = 'Microsoft.HyperV.PowerShell.DvdDrive'; Path = 'C:\Users\someone\iso\boot.iso' } }
            )
        }
    }
    Mock Get-VMSwitch {
        [pscustomobject]@{ Name = 'lab-net'; SwitchType = 'Internal'; AllowManagementOS = $true }
        [pscustomobject]@{ Name = 'external'; SwitchType = 'External'; AllowManagementOS = $true }
    }

    function Invoke-Export {
        $script:lastOutput = (& $script:ExportScript -OutFile $script:out 2>&1 | Out-String)
    }
    function Read-ExportJson { [IO.File]::ReadAllText($script:out) | ConvertFrom-Json }

    It 'uses only read cmdlets' {
        $tokens = $null; $errors = $null
        $ast = [System.Management.Automation.Language.Parser]::ParseFile((Resolve-Path $script:ExportScript).ProviderPath, [ref]$tokens, [ref]$errors)
        @($errors).Count | Should Be 0
        $commands = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.CommandAst] }, $true))
        $allowed = 'ConvertTo-Json', 'Sort-Object', 'Select-Object', 'ForEach-Object', 'Where-Object', 'New-Object', 'Join-Path', 'Split-Path', 'Test-Path', 'Write-Error', 'Write-Output'
        $bad = @()
        $dotSources = 0
        foreach ($c in $commands) {
            $name = $c.GetCommandName()
            if (-not $name) {
                if ($c.InvocationOperator -eq [System.Management.Automation.Language.TokenKind]::Dot) { $dotSources++ } else { $bad += $c.Extent.Text }
            } elseif (-not ($name -like 'Get-*' -or $allowed -contains $name)) {
                $bad += $name
            }
        }
        ($bad -join ', ') | Should Be ''
        $dotSources | Should Be 1
    }

    It 'writes every lab VM and no other VM' {
        Invoke-Export
        $LASTEXITCODE | Should Be 0
        $names = @((Read-ExportJson).vms | ForEach-Object { $_.Name })
        $names.Count | Should Be 8
        foreach ($v in $LabVms) { ($names -contains $v.Name) | Should Be $true }
        ($names -contains 'wd2l-recv') | Should Be $false
        $d = @((Read-ExportJson).switches | ForEach-Object { $_.Name })
        ($d -join ',') | Should Be 'external,lab-net'
    }

    It 'writes the settings the as-built record needs' {
        Invoke-Export
        $vm = (Read-ExportJson).vms | Where-Object { $_.Name -eq 'vet-store01' }
        $vm.Generation | Should Be 2
        $vm.Version | Should Be '12.0'
        $vm.ProcessorCount | Should Be 4
        $vm.ExposeVirtualizationExtensions | Should Be $true
        $vm.MemoryStartup | Should Be 4294967296
        $vm.DynamicMemoryEnabled | Should Be $true
        $vm.MemoryMinimum | Should Be 536870912
        $vm.MemoryMaximum | Should Be 8589934592
        $vm.AutomaticStopAction | Should Be 'ShutDown'
        $vm.CheckpointType | Should Be 'Production'
        $vm.NetworkAdapters[0].SwitchName | Should Be 'lab-net'
        $vm.NetworkAdapters[0].MacAddress | Should Be '00155D010203'
        $vm.Disks[0].ControllerType | Should Be 'SCSI'
        $vm.Disks[0].VhdType | Should Be 'Dynamic'
        $vm.Disks[0].Size | Should Be 64424509440
        $vm.Disks[0].FileSize | Should Be 9835642880
        $vm.Disks[0].LogicalSectorSize | Should Be 512
        $vm.DvdDrives[0].ControllerLocation | Should Be 1
        $vm.Firmware.SecureBoot | Should Be 'On'
        $vm.Firmware.SecureBootTemplate | Should Be 'MicrosoftUEFICertificateAuthority'
        $vm.Firmware.BootOrder[0] | Should Be 'Disk:%USERPROFILE%\VMs\vet-store01\vet-store01.vhdx'
        $vm.Firmware.BootOrder[1] | Should Be 'Network:lab-net'
        $vm.Firmware.BootOrder[2] | Should Be 'Dvd:%USERPROFILE%\iso\boot.iso'
        $vm.State | Should Be 'Running'
        $vm.MemoryAssigned | Should Be 2147483648
        $vm.Uptime | Should Be 3725
        $vm.Status | Should Be 'Operating normally'
        $vm.CPUUsage | Should Be 4
    }

    It 'leaves Firmware out for a Generation 1 VM and does not ask for it' {
        Invoke-Export
        $gen1 = (Read-ExportJson).vms | Where-Object { $_.Name -eq 'acquire01' }
        $gen1.Generation | Should Be 1
        ($gen1.PSObject.Properties.Name -contains 'Firmware') | Should Be $false
        Assert-MockCalled Get-VMFirmware -Exactly 0 -Scope It -ParameterFilter { $VMName -eq 'acquire01' }
        Assert-MockCalled Get-VMFirmware -Exactly 7 -Scope It
    }

    It 'replaces the user profile path' {
        $env:USERPROFILE = 'C:\Users\Someone'   # the mocks use lower case: the match must ignore case
        Invoke-Export
        $text = [IO.File]::ReadAllText($script:out)
        $disk = ((Read-ExportJson).vms | Where-Object { $_.Name -eq 'vet-store01' }).Disks[0]
        $disk.Path | Should Be '%USERPROFILE%\VMs\vet-store01\vet-store01.vhdx'
        $text.ToLower().Contains('someone') | Should Be $false
    }

    It 'replaces the computer name' {
        Mock Get-VMNetworkAdapter { [pscustomobject]@{ Name = 'nic on labpc9'; SwitchName = 'lab-net'; MacAddress = '00155D010203'; DynamicMacAddressEnabled = $false } }
        Invoke-Export
        $text = [IO.File]::ReadAllText($script:out)
        $text.ToLower().Contains('labpc9') | Should Be $false
        ((Read-ExportJson).vms | Where-Object { $_.Name -eq 'vet-store01' }).NetworkAdapters[0].Name | Should Be 'nic on <pc>'
    }

    It 'writes no BOM and LF only' {
        Invoke-Export
        $bytes = [IO.File]::ReadAllBytes($script:out)
        $bytes.Length | Should BeGreaterThan 100
        ($bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) | Should Be $false
        ($bytes -contains 13) | Should Be $false
        ($bytes -contains 10) | Should Be $true
    }

    It 'fails when a lab VM is missing, names it, and writes nothing' {
        $global:ExportTestMissing = 'tgta-pilot01'
        $text = (& $script:ExportScript -OutFile $script:out 2>&1 | Out-String)
        $LASTEXITCODE | Should Be 1
        $text | Should Match 'tgta-pilot01'
        (Test-Path $script:out) | Should Be $false
    }

    It 'writes enum names' {
        Invoke-Export
        $vm = (Read-ExportJson).vms | Where-Object { $_.Name -eq 'vet-store01' }
        $vm.AutomaticStartAction | Should Be 'Nothing'
        [IO.File]::ReadAllText($script:out) | Should Match '"AutomaticStartAction":\s*"Nothing"'
    }

    It 'falls back to Get-VHD -VMId when -Path fails on a running VM disk' {
        $global:ExportTestVhdPathFails = $true
        Invoke-Export
        $script:lastOutput | Should BeNullOrEmpty
        $LASTEXITCODE | Should Be 0
        ((Read-ExportJson).vms | Where-Object { $_.Name -eq 'vet-store01' }).Disks[0].FileSize | Should Be 9835642880
        Assert-MockCalled Get-VHD -Scope It -ParameterFilter { $VMId }
    }

    It 'keeps one-item lists as lists' {
        Mock Get-VMSwitch { [pscustomobject]@{ Name = 'lab-net'; SwitchType = 'Internal'; AllowManagementOS = $true } }
        Invoke-Export
        $text = [IO.File]::ReadAllText($script:out)
        $text | Should Match '"switches":\s*\['
        $text | Should Match '"Disks":\s*\['
    }
}
