#Requires -Modules Hyper-V
<#
.SYNOPSIS
  Writes the Hyper-V settings of the eight lab VMs and of the host's virtual switches to one JSON file.
.DESCRIPTION
  Read-only: only Get-* cmdlets touch Hyper-V, and a test enforces that. It works without
  elevation when the user is in the "Hyper-V Administrators" group (measured in Task 2b).
  Output: {"vms": [...], "switches": [...]}, UTF-8 without a BOM, LF line ends.
  Only the VMs in $LabVms are written (see LabCommon.ps1). If one is missing, nothing is
  written and the script exits 1 with the VM's name.
  The file is meant to be committed, so the Windows profile path becomes %USERPROFILE% and
  the PC name becomes <pc>. Generation 1 VMs have no firmware, so they have no Firmware key.
.PARAMETER OutFile
  Where to write the JSON. The folder is created if it is missing.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OutFile
)

. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'LabCommon.ps1')

# Turns any value into text (enums become their names) and hides the profile path and PC name.
# Kept as a script block, not a function, so the read-only test sees no extra command names.
# An empty environment value is skipped: an empty pattern would match everywhere.
$clean = {
    param($Value)
    if ($null -eq $Value) { return $null }
    $s = [string]$Value
    if ($env:USERPROFILE) { $s = $s -replace [regex]::Escape($env:USERPROFILE), '%USERPROFILE%' }
    if ($env:COMPUTERNAME) { $s = $s -replace [regex]::Escape($env:COMPUTERNAME), '<pc>' }
    $s
}

# One Boot order entry as text. The device type tells a disk from a DVD drive or a network card.
$bootEntry = {
    param($Entry)
    $device = $Entry.Device
    $types = @()
    if ($device) { $types = @($device.PSObject.TypeNames) }
    if ($types -like '*HardDiskDrive') { return 'Disk:' + [string]$device.Path }
    if ($types -like '*DvdDrive') { return 'Dvd:' + [string]$device.Path }
    if ($types -like '*VMNetworkAdapter') { return 'Network:' + [string]$device.SwitchName }
    'Other:' + [string]$Entry.BootType
}

$present = @{}
foreach ($v in @(Get-VM -ErrorAction Stop)) { $present[[string]$v.Name] = $v }

$missing = @($LabVms | Where-Object { -not $present.ContainsKey($_.Name) } | ForEach-Object { $_.Name })
if ($missing.Count -gt 0) {
    Write-Error ('Lab VM not found: ' + ($missing -join ', '))
    exit 1
}

$vms = @()
try {
    foreach ($lab in $LabVms) {
        $vm = $present[$lab.Name]
        $name = [string]$vm.Name
        $cpu = Get-VMProcessor -VMName $name -ErrorAction Stop
        $mem = Get-VMMemory -VMName $name -ErrorAction Stop

        $nics = @(Get-VMNetworkAdapter -VMName $name -ErrorAction Stop | ForEach-Object {
            [ordered]@{
                Name                     = $clean.InvokeReturnAsIs($_.Name)
                SwitchName               = $clean.InvokeReturnAsIs($_.SwitchName)
                MacAddress               = $clean.InvokeReturnAsIs($_.MacAddress)
                DynamicMacAddressEnabled = [bool]$_.DynamicMacAddressEnabled
            }
        })

        # Get-VHD -Path is enough in the lab, even for a running VM (Task 2b). If it ever fails,
        # -VMId lists every disk of that VM at once, so the disk is picked from that list.
        $disks = @(Get-VMHardDiskDrive -VMName $name -ErrorAction Stop | ForEach-Object {
            $drive = $_
            try {
                $vhd = Get-VHD -Path $drive.Path -ErrorAction Stop
            } catch {
                $vhd = Get-VHD -VMId $vm.VMId -ErrorAction Stop | Where-Object { $_.Path -eq $drive.Path } | Select-Object -First 1
                if (-not $vhd) { throw "No VHD details for disk $($drive.Path)" }
            }
            [ordered]@{
                ControllerType     = $clean.InvokeReturnAsIs($drive.ControllerType)
                ControllerNumber   = [int]$drive.ControllerNumber
                ControllerLocation = [int]$drive.ControllerLocation
                Path               = $clean.InvokeReturnAsIs($drive.Path)
                VhdType            = $clean.InvokeReturnAsIs($vhd.VhdType)
                Size               = [int64]$vhd.Size
                FileSize           = [int64]$vhd.FileSize
                LogicalSectorSize  = [int]$vhd.LogicalSectorSize
            }
        })

        $dvds = @(Get-VMDvdDrive -VMName $name -ErrorAction Stop | ForEach-Object {
            [ordered]@{
                ControllerNumber   = [int]$_.ControllerNumber
                ControllerLocation = [int]$_.ControllerLocation
                Path               = $clean.InvokeReturnAsIs($_.Path)
            }
        })

        $entry = [ordered]@{
            Name                           = $clean.InvokeReturnAsIs($name)
            Generation                     = [int]$vm.Generation
            Version                        = $clean.InvokeReturnAsIs($vm.Version)
            ProcessorCount                 = [int]$cpu.Count
            ExposeVirtualizationExtensions = [bool]$cpu.ExposeVirtualizationExtensions
            MemoryStartup                  = [int64]$mem.Startup
            DynamicMemoryEnabled           = [bool]$mem.DynamicMemoryEnabled
            MemoryMinimum                  = [int64]$mem.Minimum
            MemoryMaximum                  = [int64]$mem.Maximum
            AutomaticStartAction           = $clean.InvokeReturnAsIs($vm.AutomaticStartAction)
            AutomaticStartDelay            = [int]$vm.AutomaticStartDelay
            AutomaticStopAction            = $clean.InvokeReturnAsIs($vm.AutomaticStopAction)
            CheckpointType                 = $clean.InvokeReturnAsIs($vm.CheckpointType)
            Path                           = $clean.InvokeReturnAsIs($vm.Path)
            NetworkAdapters                = $nics
            Disks                          = $disks
            DvdDrives                      = $dvds
        }

        if ([int]$vm.Generation -eq 2) {
            $fw = Get-VMFirmware -VMName $name -ErrorAction Stop
            $order = @($fw.BootOrder | ForEach-Object { $clean.InvokeReturnAsIs($bootEntry.InvokeReturnAsIs($_)) })
            $entry['Firmware'] = [ordered]@{
                SecureBoot         = $clean.InvokeReturnAsIs($fw.SecureBoot)
                SecureBootTemplate = $clean.InvokeReturnAsIs($fw.SecureBootTemplate)
                BootOrder          = $order
            }
        }

        # These change while the lab runs. The normalizer moves them out of the committed record.
        $entry['State'] = $clean.InvokeReturnAsIs($vm.State)
        $entry['MemoryAssigned'] = [int64]$vm.MemoryAssigned
        $entry['Uptime'] = [int64][math]::Floor(([timespan]$vm.Uptime).TotalSeconds)
        $entry['Status'] = $clean.InvokeReturnAsIs($vm.Status)
        $entry['CPUUsage'] = [int]$vm.CPUUsage

        $vms += , $entry
    }

    $switches = @(Get-VMSwitch -ErrorAction Stop | Sort-Object Name | ForEach-Object {
        [ordered]@{
            Name              = $clean.InvokeReturnAsIs($_.Name)
            SwitchType        = $clean.InvokeReturnAsIs($_.SwitchType)
            AllowManagementOS = [bool]$_.AllowManagementOS
        }
    })
} catch {
    # Hyper-V error text can hold the profile path or PC name, so it is cleaned too.
    Write-Error ('Hyper-V read failed: ' + $clean.InvokeReturnAsIs($_.Exception.Message))
    exit 1
}

$json = ConvertTo-Json -InputObject ([ordered]@{ vms = $vms; switches = $switches }) -Depth 6
$json = ($json -replace "`r`n", "`n") + "`n"

# .NET resolves a relative path against its own folder, not PowerShell's, so resolve it first.
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutFile)
$folder = Split-Path -Parent $target
if (-not (Test-Path -LiteralPath $folder)) { $null = [IO.Directory]::CreateDirectory($folder) }
[IO.File]::WriteAllText($target, $json, (New-Object System.Text.UTF8Encoding $false))
