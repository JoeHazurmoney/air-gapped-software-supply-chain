#Requires -Modules Hyper-V
<#
.SYNOPSIS
  Creates a supply-chain lab VM that PXE-installs from the provisioning server
  (bootc-lab-pxe), or connects its uplink once the install is done.
.DESCRIPTION
  Gen2 + Secure Boot (Microsoft UEFI CA: shim -> GRUB -> kernel are checked).
  NICs:
    lab     -> "bootc-lab" Private switch, static MAC registered in
               lab/inventory/group_vars/pxe_servers.yml, first in the boot order
    uplink  -> DMZ hosts only. Created DISCONNECTED, so the installer only sees
               the lab network (its ip=dhcp brings up every NIC). Connect it
               after the install with -ConnectUplink.
               Isolated hosts (vetting enclave, targets) get no uplink NIC at
               all, so no path to the internet exists.
  Each known host has a preset (MAC, memory, disks, uplink); parameters given
  on the command line override it. The per-MAC GRUB file on the PXE server
  installs the host with no keyboard input. Afterwards the same network boot
  falls through to the local disk.
  Install memory: a network install needs about 3 GiB, so a VM is created with
  -InstallMemoryGB, which defaults to the larger of 4 and the preset's MemoryGB.
  After the install, -ApplyRunMemory sets the VM to its run size (MemoryGB). It
  shuts a running VM down cleanly, sets the memory, and starts it again. An Off
  VM stays off, and a VM that already has the run size is left alone.
  A new VM gets start action Nothing, so the host does not start it by itself.
  Start the lab with Start-Lab.ps1 instead.
.EXAMPLE
  .\New-SupplyChainVm.ps1                        # acquire01: create and start (PXE install)
  .\New-SupplyChainVm.ps1 -ConnectUplink         # acquire01, after the install: uplink -> Default Switch
  .\New-SupplyChainVm.ps1 -Name vet-git01        # vetting enclave, lab NIC only
  .\New-SupplyChainVm.ps1 -Name vet-store01      # vetting enclave, lab NIC only, plus a data disk
  .\New-SupplyChainVm.ps1 -Name tgta-import01    # target A import host, lab NIC only, plus a data disk
  .\New-SupplyChainVm.ps1 -Name tgta-pilot01     # target A package-mode pilot (plain dnf install), lab NIC only, created with 4 GB to install
  .\New-SupplyChainVm.ps1 -Name tgta-pilot02     # target A pilot host, lab NIC only, created with 4 GB to install
  .\New-SupplyChainVm.ps1 -Name tgta-pilot02 -ApplyRunMemory   # after the install: drop it to its 2 GB run size
#>
[CmdletBinding()]
param(
    [string]$Name = 'acquire01',
    [string]$Mac,
    [string]$UplinkMac,
    # Run size. The VM is created with -InstallMemoryGB instead; see -ApplyRunMemory.
    [int]$MemoryGB,
    # Memory for the network install; default is the larger of 4 and MemoryGB
    [int]$InstallMemoryGB,
    [int]$Cpu = 2,
    # Dynamic VHDX for the OS, on SCSI slot 0. Guest sdX names can swap between boots.
    [int]$DiskGB,
    # Second dynamic VHDX on SCSI slot 1 (not a fixed sdX name); 0 = none
    [int]$DataDiskGB,
    [switch]$NoUplink,
    [string]$LabRoot = (Join-Path $env:USERPROFILE 'HyperV\supply-chain'),
    [string]$LabSwitch = 'bootc-lab',
    [string]$UplinkSwitch = 'Default Switch',
    [switch]$ConnectUplink,
    # After the install: set an existing VM to its run size (MemoryGB)
    [switch]$ApplyRunMemory,
    [switch]$NoStart
)
$ErrorActionPreference = 'Stop'

# Must match lab/inventory (hosts.yml, group_vars/pxe_servers.yml). The lab MAC
# ends in the IP's last octet in hex; an uplink MAC has 01 in the fourth byte.
$Presets = @{
    'acquire01'     = @{ Mac = '020077000078'; UplinkMac = '020077010078'; MemoryGB = 2; DiskGB = 200; DataDiskGB = 0;   NoUplink = $false }
    'dmz-git01'     = @{ Mac = '020077000079'; UplinkMac = '';             MemoryGB = 6; DiskGB = 100; DataDiskGB = 0;   NoUplink = $true }
    'vet-git01'     = @{ Mac = '020077000082'; UplinkMac = '';             MemoryGB = 7; DiskGB = 100; DataDiskGB = 0;   NoUplink = $true }
    'vet-store01'   = @{ Mac = '020077000083'; UplinkMac = '';             MemoryGB = 6; DiskGB = 60;  DataDiskGB = 200; NoUplink = $true }
    'tgta-import01' = @{ Mac = '02007700008C'; UplinkMac = '';             MemoryGB = 5; DiskGB = 60;  DataDiskGB = 100; NoUplink = $true }
    'tgta-pilot01'  = @{ Mac = '02007700008D'; UplinkMac = '';             MemoryGB = 2; DiskGB = 40;  DataDiskGB = 0;   NoUplink = $true }
    'tgta-pilot02'  = @{ Mac = '02007700008E'; UplinkMac = '';             MemoryGB = 2; DiskGB = 40;  DataDiskGB = 0;   NoUplink = $true }
}
$preset = $Presets[$Name]
foreach ($key in 'Mac', 'UplinkMac', 'MemoryGB', 'DiskGB', 'DataDiskGB', 'NoUplink') {
    if (-not $PSBoundParameters.ContainsKey($key)) {
        if (-not $preset) { if ($key -in 'Mac', 'MemoryGB', 'DiskGB') { throw "No preset for '$Name': give -$key." } else { continue } }
        Set-Variable -Name $key -Value $preset[$key]
    }
}
if (-not $NoUplink -and -not $UplinkMac) { throw "'$Name' has an uplink: give -UplinkMac, or -NoUplink for an isolated host." }
if (-not $PSBoundParameters.ContainsKey('InstallMemoryGB')) { $InstallMemoryGB = [Math]::Max(4, $MemoryGB) }
if ($ApplyRunMemory -and $ConnectUplink) { throw '-ApplyRunMemory and -ConnectUplink are separate steps: run them one at a time.' }

if ($ConnectUplink) {
    if ($NoUplink) { throw "$Name is an isolated host: it has no uplink NIC to connect." }
    $nic = Get-VMNetworkAdapter -VMName $Name -Name 'uplink'
    if ($nic.SwitchName -eq $UplinkSwitch) {
        Write-Host "$Name uplink is already on '$UplinkSwitch'."
    } else {
        Connect-VMNetworkAdapter -VMName $Name -Name 'uplink' -SwitchName $UplinkSwitch
        Write-Host "Connected $Name uplink to '$UplinkSwitch'. NetworkManager takes a DHCP lease on it."
    }
    return
}

if ($ApplyRunMemory) {
    $vm = Get-VM -Name $Name -ErrorAction SilentlyContinue
    if (-not $vm) { throw "VM '$Name' does not exist: nothing to resize. Create it first." }
    $runBytes = $MemoryGB * 1GB
    if ($vm.MemoryStartup -eq $runBytes) {
        Write-Host "$Name already has its run size of ${MemoryGB} GB."
        return
    }
    if ($vm.State -notin 'Running', 'Off') { throw "$Name is $($vm.State). Shut it down or start it, then run this again." }
    $wasRunning = $vm.State -eq 'Running'
    if ($wasRunning) { Stop-VM -Name $Name }   # clean shutdown, no -TurnOff or -Force: the guest may be writing
    Set-VMMemory -VMName $Name -StartupBytes $runBytes
    if ($wasRunning) {
        Start-VM -Name $Name
        Write-Host "Set $Name to ${MemoryGB} GB RAM and started it again."
    } else {
        Write-Host "Set $Name to ${MemoryGB} GB RAM. It is still off."
    }
    return
}

if (Get-VM -Name $Name -ErrorAction SilentlyContinue) { throw "VM '$Name' already exists." }
$sw = Get-VMSwitch -Name $LabSwitch -ErrorAction SilentlyContinue
if (-not $sw -or $sw.SwitchType -ne 'Private') {
    throw "Private switch '$LabSwitch' not found. Run architecture-bootc-airgap's lab/hyperv/New-BootcLabNetwork.ps1."
}
if (-not $NoUplink -and -not (Get-VMSwitch -Name $UplinkSwitch -ErrorAction SilentlyContinue)) { throw "Switch '$UplinkSwitch' not found." }

$vmDir = Join-Path $LabRoot $Name
New-Item -ItemType Directory -Force -Path $vmDir | Out-Null
$vhdx = Join-Path $vmDir "$Name.vhdx"
New-VHD -Path $vhdx -SizeBytes ($DiskGB * 1GB) -Dynamic | Out-Null

New-VM -Name $Name -Generation 2 -MemoryStartupBytes ($InstallMemoryGB * 1GB) -VHDPath $vhdx `
       -SwitchName $LabSwitch -Path $LabRoot | Out-Null
Set-VM -Name $Name -ProcessorCount $Cpu -StaticMemory -AutomaticCheckpointsEnabled $false `
       -AutomaticStartAction Nothing -AutomaticStopAction ShutDown -Notes 'supply-chain lab (architecture-software-supply-chain)'
Get-VMNetworkAdapter -VMName $Name | Rename-VMNetworkAdapter -NewName 'lab'
Set-VMNetworkAdapter -VMName $Name -Name 'lab' -StaticMacAddress $Mac
if (-not $NoUplink) {
    Add-VMNetworkAdapter -VMName $Name -Name 'uplink' -StaticMacAddress $UplinkMac   # no switch = disconnected
}
if ($DataDiskGB -gt 0) {
    # Attached after the OS disk, so it is SCSI slot 1. The guest's sdX names can swap between boots.
    $data = Join-Path $vmDir "$Name-data.vhdx"
    New-VHD -Path $data -SizeBytes ($DataDiskGB * 1GB) -Dynamic | Out-Null
    Add-VMHardDiskDrive -VMName $Name -ControllerType SCSI -ControllerNumber 0 -ControllerLocation 1 -Path $data
}
Set-VMFirmware -VMName $Name -SecureBootTemplate 'MicrosoftUEFICertificateAuthority' `
               -FirstBootDevice (Get-VMNetworkAdapter -VMName $Name -Name 'lab')

if (-not $NoStart) { Start-VM -Name $Name }
$nics = if ($NoUplink) { 'lab NIC only, no uplink' } else { "uplink MAC $UplinkMac, uplink disconnected" }
$disks = if ($DataDiskGB -gt 0) { "OS ${DiskGB} GB + data ${DataDiskGB} GB" } else { "OS ${DiskGB} GB" }
Write-Host "Created $Name (lab MAC $Mac, $nics; ${InstallMemoryGB} GB RAM to install; $disks)."
if ($InstallMemoryGB -ne $MemoryGB) {
    Write-Host "Its run size is ${MemoryGB} GB. After the install: .\New-SupplyChainVm.ps1 -Name $Name -ApplyRunMemory"
}
Write-Host "Watch the install: vmconnect localhost $Name"
if (-not $NoUplink) { Write-Host "After it finishes: .\New-SupplyChainVm.ps1 -Name $Name -ConnectUplink" }
