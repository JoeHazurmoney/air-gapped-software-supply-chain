<#
.SYNOPSIS
  Shared helpers for Stop-Lab.ps1 and Start-Lab.ps1 (dot-source this file).
.DESCRIPTION
  The eight lab VMs and their order, the Hyper-V power policy, and SSH to the
  PXE VM (bootc-lab-pxe) with a pinned host key. wd2l-logsrv and wd2l-recv are
  never touched.
#>

# Expected ED25519 host key of bootc-lab-pxe. Verified 2026-11-22 against the
# first-contact key in the bootc-airgap known_hosts_windows with
# `ssh-keygen -l -f` (the same key under 172.25.210.69 and 172.29.233.45).
$PxeHostKeyFingerprint = 'SHA256:qaPbO73ZEDvbLsEzhodxD+FaxduPDTsasGdMZkeZVrI'

$script:LabCommonDir = Split-Path -Parent $MyInvocation.MyCommand.Path

# Start order. Stop order is the reverse.
$LabVms = @(
    [pscustomobject]@{ Name = 'bootc-lab-pxe'; Ip = '10.77.0.10';  StopTimeoutSec = 300 }
    [pscustomobject]@{ Name = 'vet-store01';   Ip = '10.77.0.131'; StopTimeoutSec = 600 }
    [pscustomobject]@{ Name = 'vet-git01';     Ip = '10.77.0.130'; StopTimeoutSec = 600 }
    [pscustomobject]@{ Name = 'dmz-git01';     Ip = '10.77.0.121'; StopTimeoutSec = 600 }
    [pscustomobject]@{ Name = 'acquire01';     Ip = '10.77.0.120'; StopTimeoutSec = 300 }
    [pscustomobject]@{ Name = 'tgta-import01'; Ip = '10.77.0.140'; StopTimeoutSec = 600 }
    [pscustomobject]@{ Name = 'tgta-pilot01';  Ip = '10.77.0.141'; StopTimeoutSec = 300 }
    [pscustomobject]@{ Name = 'tgta-pilot02';  Ip = '10.77.0.142'; StopTimeoutSec = 300 }
)

function Get-LabStopOrder {
    [OutputType([string[]])]
    param()
    $names = @($LabVms | ForEach-Object { $_.Name })
    [array]::Reverse($names)
    $names
}

function Get-BootcAirgapRoot {
    [OutputType([string])]
    param([string]$Path)
    if (-not $Path) { $Path = Join-Path $script:LabCommonDir '..\..\..\architecture-bootc-airgap' }
    if (-not (Test-Path -LiteralPath $Path)) { throw "bootc-airgap checkout not found: $Path (use -BootcAirgapRoot)" }
    $root = (Resolve-Path -LiteralPath $Path).ProviderPath
    $key = Join-Path $root 'lab\.lab-secrets\id_ed25519'
    if (-not (Test-Path -LiteralPath $key)) { throw "Missing $key" }
    $root
}

# True only for the error Get-VM raises when no VM has that name. Measured on
# 2026-11-26 with Get-VM -Name 'no-such-vm-88' -ErrorAction Stop: category
# InvalidArgument, FullyQualifiedErrorId 'InvalidParameter,Microsoft.HyperV.PowerShell.Commands.GetVM',
# exception VirtualizationException. Anything else (access denied, the Hyper-V
# service down) must not be read as "the VM is absent", so callers re-throw it.
function Test-LabVmNotFound {
    [OutputType([bool])]
    param([Parameter(Mandatory)]$ErrorRecord)
    $ErrorRecord.CategoryInfo.Category -eq 'InvalidArgument' -and
        $ErrorRecord.FullyQualifiedErrorId -like 'InvalidParameter,*GetVM'
}

function Set-LabVmPolicy {
    [CmdletBinding(SupportsShouldProcess)]
    param([string[]]$Names = @($LabVms | ForEach-Object { $_.Name }))
    foreach ($n in $Names) {
        # A VM that is not created yet is skipped, so the scripts still work before a new host exists.
        try {
            $vm = Get-VM -Name $n -ErrorAction Stop
        } catch {
            if (-not (Test-LabVmNotFound $_)) { throw }
            Write-Warning "$n does not exist yet: leaving its power policy alone"
            continue
        }
        $startWas = [string]$vm.AutomaticStartAction
        $stopWas = [string]$vm.AutomaticStopAction
        $changed = $false
        if ($startWas -ne 'Nothing' -or $stopWas -ne 'ShutDown') {
            if ($PSCmdlet.ShouldProcess($n, 'Set AutomaticStartAction=Nothing, AutomaticStopAction=ShutDown')) {
                Set-VM -Name $n -AutomaticStartAction Nothing -AutomaticStopAction ShutDown
                $changed = $true
            }
        }
        [pscustomobject]@{ Name = $n; StartWas = $startWas; StopWas = $stopWas; Changed = $changed }
    }
}

function Get-PxeUplinkIp {
    [OutputType([string])]
    param([string]$BootcAirgapRoot, [int]$TimeoutSec = 300)
    $script = Join-Path $BootcAirgapRoot 'lab\hyperv\Get-BootcLabPxeIp.ps1'
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ($true) {
        $ip = & $script | Select-Object -First 1
        if ($ip) { return [string]$ip }
        if ((Get-Date) -ge $deadline) { throw "PXE VM uplink IP not found within $TimeoutSec s" }
        Start-Sleep -Seconds 5
    }
}

function Get-PxeSshArgs {
    [OutputType([string[]])]
    param([string]$BootcAirgapRoot, [string]$Ip)
    $secrets = Join-Path $BootcAirgapRoot 'lab\.lab-secrets'
    [string[]]@(
        '-o', 'BatchMode=yes',
        '-o', 'ConnectTimeout=10',
        '-o', 'ServerAliveInterval=15',
        '-o', 'ServerAliveCountMax=4',
        '-o', 'StrictHostKeyChecking=yes',
        '-o', 'HostKeyAlias=bootc-lab-pxe',
        '-o', "UserKnownHostsFile=$(Join-Path $secrets 'known_hosts_windows')",
        '-i', (Join-Path $secrets 'id_ed25519'),
        "labadmin@$Ip"
    )
}

function ConvertTo-ArgString([string]$s) {
    if ($s -notmatch '[\s"]') { return $s }
    '"' + (($s -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"'
}

function Get-PxeStdinBytes {
    # The file's bytes with a leading UTF-8 BOM removed and CRLF turned into LF.
    param([string]$Path)
    $raw = [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $Path).ProviderPath)
    $start = 0
    if ($raw.Length -ge 3 -and $raw[0] -eq 0xEF -and $raw[1] -eq 0xBB -and $raw[2] -eq 0xBF) { $start = 3 }
    $ms = New-Object System.IO.MemoryStream
    for ($i = $start; $i -lt $raw.Length; $i++) {
        if ($raw[$i] -eq 13 -and ($i + 1) -lt $raw.Length -and $raw[$i + 1] -eq 10) { continue }
        $ms.WriteByte($raw[$i])
    }
    , $ms.ToArray()
}

function Invoke-PxeSsh {
    param([string]$BootcAirgapRoot, [string]$Ip, [string]$Command, [string]$StdinFile)
    $all = @(Get-PxeSshArgs -BootcAirgapRoot $BootcAirgapRoot -Ip $Ip)
    if ($Command) { $all += $Command }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = 'ssh.exe'
    $psi.Arguments = ($all | ForEach-Object { ConvertTo-ArgString $_ }) -join ' '
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.RedirectStandardInput = $true
    $psi.StandardOutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $psi.StandardErrorEncoding = New-Object System.Text.UTF8Encoding($false)
    # Process builds its stdin StreamWriter from Console.InputEncoding; under a UTF-8 console that writer
    # puts a BOM in front of our bytes. We only use the raw stream, so start with a preamble-free encoding.
    $savedInputEncoding = $null
    try { $savedInputEncoding = [Console]::InputEncoding; [Console]::InputEncoding = [System.Text.Encoding]::ASCII } catch { $savedInputEncoding = $null }
    try { $p = [System.Diagnostics.Process]::Start($psi) }
    finally { if ($savedInputEncoding) { try { [Console]::InputEncoding = $savedInputEncoding } catch { Write-Verbose 'could not restore Console.InputEncoding' } } }
    $out = $p.StandardOutput.ReadToEndAsync()
    $err = $p.StandardError.ReadToEndAsync()
    if ($StdinFile) {
        # Exact bytes, written straight to the pipe: nothing may add a BOM (the remote end is `bash -s`).
        $bytes = Get-PxeStdinBytes -Path $StdinFile
        $p.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
        $p.StandardInput.BaseStream.Flush()
    }
    # Close the raw stream, not the StreamWriter, so the writer's encoding preamble is never emitted.
    $p.StandardInput.BaseStream.Close()
    $p.WaitForExit()
    [pscustomobject]@{ ExitCode = $p.ExitCode; Output = (($out.Result + $err.Result).TrimEnd()) }
}

function Get-KeyFingerprint([string]$KeyLine) {
    # $KeyLine is "<keytype> <base64>"; ssh-keygen -l reads that as a public key file.
    $tmp = [IO.Path]::GetTempFileName()
    try {
        [IO.File]::WriteAllText($tmp, "$KeyLine`n")
        $o = & ssh-keygen.exe -l -f $tmp 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $o) { return $null }
        ([string]($o | Select-Object -First 1) -split ' ')[1]
    } finally { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
}

function Add-PxeHostKeyAlias {
    [OutputType([string])]
    param([string]$KnownHosts, [string]$ExpectedFingerprint)
    $lines = @(Get-Content -LiteralPath $KnownHosts)
    $parsed = @(foreach ($l in $lines) {
        $f = $l.Trim() -split '\s+'
        if ($f.Count -ge 3 -and -not $l.TrimStart().StartsWith('#')) {
            [pscustomobject]@{ Host = $f[0]; Type = $f[1]; Key = $f[2] }
        }
    })
    $alias = @($parsed | Where-Object { $_.Host -eq 'bootc-lab-pxe' })
    if ($alias.Count -gt 0) {
        # OpenSSH trusts every key listed under the alias, so one stray line is a mismatch.
        foreach ($a in $alias) {
            if ((Get-KeyFingerprint "$($a.Type) $($a.Key)") -cne $ExpectedFingerprint) { return 'mismatch' }
        }
        return 'present'
    }
    foreach ($c in $parsed) {
        if ((Get-KeyFingerprint "$($c.Type) $($c.Key)") -ceq $ExpectedFingerprint) {
            $path = (Resolve-Path -LiteralPath $KnownHosts).ProviderPath
            $raw = [IO.File]::ReadAllText($path)
            $prefix = ''
            if ($raw.Length -gt 0 -and -not $raw.EndsWith("`n")) { $prefix = "`n" }
            [IO.File]::AppendAllText($path, "${prefix}bootc-lab-pxe $($c.Type) $($c.Key)`n", (New-Object System.Text.UTF8Encoding($false)))
            return 'added'
        }
    }
    'mismatch'
}

function Wait-Until {
    [OutputType([bool])]
    param([scriptblock]$Test, [int]$TimeoutSec, [int]$IntervalSec, [string]$What)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    Write-Host "waiting for $What..." -NoNewline
    while ($true) {
        if (& $Test) { Write-Host ''; return $true }
        if ((Get-Date) -ge $deadline) { Write-Host ''; return $false }
        Write-Host '.' -NoNewline
        Start-Sleep -Seconds $IntervalSec
    }
}
