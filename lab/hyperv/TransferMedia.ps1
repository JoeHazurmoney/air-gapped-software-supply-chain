<#
.SYNOPSIS
  Rules, tables and the custody log for the transfer media (dot-source this file).
.DESCRIPTION
  P1-F0-S5. The media is a VHDX "drive" that moves one way, from the vetting
  enclave to a target. This file holds the pure parts of that: the tables, the
  move rules, the holder sweep and the hash-chained custody log. Move-TransferMedia.ps1
  does the Hyper-V steps. Nothing here changes a VM, and loading the file has no side effects.
#>

# One row per media. Target is the enclave the media may be delivered to.
# MaxGB is the VHDX's maximum size. Target B's media later is one more row.
$TransferMedia = @{ m2 = @{ Label = 'SC-M2'; Target = 'target_a'; MaxGB = 64 } }

# The VMs that may hold media, and the enclave each one is in. Must match the
# transfer_media group in lab/inventory/hosts.yml (a unit test checks that).
$MediaHosts = @{ 'vet-git01' = 'vetting'; 'tgta-import01' = 'target_a' }

# SCSI controller 0, location 2, on every media host. Slot 1 is the data disk on tgta-import01.
$MediaSlot = @{ ControllerType = 'SCSI'; ControllerNumber = 0; ControllerLocation = 2 }

# The first custody line has no earlier line to chain to, so it carries this.
$CustodyGenesisHash = '0' * 64

function Get-TransferMediaPath {
    [OutputType([string])]
    param(
        [Parameter(Mandatory)][string]$Media,
        [string]$LabRoot = (Join-Path $env:USERPROFILE 'HyperV\supply-chain')
    )
    # The name goes into a file path, so keep it to plain characters.
    if ($Media -notmatch '^[a-z0-9]+$') { throw "Bad media name '$Media': use lowercase letters and digits." }
    Join-Path (Join-Path $LabRoot 'media') "$Media.vhdx"
}

function Get-MediaHolders {
    # Every VM that has a drive on this path. This is the "one VM at a time" check,
    # so it asks all VMs, not only the two media hosts.
    # Callers wrap the call in @(...), because a single name comes back as a string, and none as nothing.
    [OutputType([string[]])]
    param([Parameter(Mandatory)][string]$Path)
    $holders = @()
    foreach ($vm in @(Get-VM)) {
        foreach ($drive in @(Get-VMHardDiskDrive -VMName $vm.Name)) {
            if ($drive.Path -and ($drive.Path -ieq $Path)) { $holders += [string]$vm.Name }
        }
    }
    $holders | Select-Object -Unique
}

function New-MoveVerdict {
    param([bool]$Allowed, [string]$Action, [string]$Reason)
    [pscustomobject]@{ Allowed = $Allowed; Action = $Action; Reason = $Reason }
}

function Test-TransferMove {
    # The one place that says which moves are allowed. From is $null (or empty) when no VM holds the media.
    [OutputType([pscustomobject])]
    param(
        [Parameter(Mandatory)][string]$Media,
        [AllowNull()][AllowEmptyString()][string]$From,
        [Parameter(Mandatory)][string]$To,
        [Parameter(Mandatory)][bool]$Wipe,
        [hashtable]$MediaTable = $TransferMedia,
        [hashtable]$HostTable = $MediaHosts
    )
    if (-not $MediaTable.ContainsKey($Media)) {
        return New-MoveVerdict $false $null "Unknown media '$Media'. Known media: $(($MediaTable.Keys | Sort-Object) -join ', ')."
    }
    $target = [string]$MediaTable[$Media].Target
    $allowed = "Allowed moves for ${Media}: a first move to a vetting host with -Wipe; a vetting host to a $target host (no -Wipe); a $target host back to a vetting host with -Wipe."

    if (-not $HostTable.ContainsKey($To)) {
        return New-MoveVerdict $false $null "$To is not a media host. $allowed"
    }
    $hasFrom = -not [string]::IsNullOrEmpty($From)
    if ($hasFrom -and -not $HostTable.ContainsKey($From)) {
        return New-MoveVerdict $false $null "$Media is on $From, which is not a media host. $allowed"
    }
    $toEnclave = [string]$HostTable[$To]
    $fromEnclave = $null
    if ($hasFrom) { $fromEnclave = [string]$HostTable[$From] }

    # A media's own target only. This keeps m2 away from a later target B host.
    foreach ($e in @($toEnclave, $fromEnclave)) {
        if ($e -and $e -ne 'vetting' -and $e -ne $target) {
            return New-MoveVerdict $false $null "$Media belongs to $target, and this move touches $e. $allowed"
        }
    }

    if (-not $hasFrom) {
        if ($toEnclave -ne 'vetting') {
            return New-MoveVerdict $false $null "$Media is attached to no VM, so it can only go to a vetting host, with -Wipe. $allowed"
        }
        if (-not $Wipe) {
            return New-MoveVerdict $false $null "Creating $Media needs -Wipe: it makes a new, empty VHDX. $allowed"
        }
        return New-MoveVerdict $true 'create' "Create a new $Media on $To."
    }
    if ($fromEnclave -eq 'vetting') {
        if ($toEnclave -eq 'vetting') {
            return New-MoveVerdict $false $null "$Media is already in the vetting enclave. $allowed"
        }
        if ($Wipe) {
            return New-MoveVerdict $false $null "-Wipe is only for returning media to vetting. A delivery to a target never wipes. $allowed"
        }
        return New-MoveVerdict $true 'deliver' "Deliver $Media from $From to $To."
    }
    # From is a target host.
    if ($toEnclave -ne 'vetting') {
        return New-MoveVerdict $false $null "$Media can only leave $From for a vetting host. $allowed"
    }
    if (-not $Wipe) {
        return New-MoveVerdict $false $null "Returning media to vetting needs -Wipe, so nothing from the target flows back. $allowed"
    }
    New-MoveVerdict $true 'return' "Return $Media from $From to $To and wipe it."
}

# ---- Custody log ----------------------------------------------------------------------------
# One JSON object per line, UTF-8 without a BOM, LF endings. Each line holds the SHA-256 of the
# line before it (its exact bytes, without the LF). Then `sha256sum` on Linux gives the same hash.

function Get-Sha256Hex {
    [OutputType([string])]
    param([Parameter(Mandatory)][byte[]]$Bytes)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { ([BitConverter]::ToString($sha.ComputeHash($Bytes)) -replace '-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Get-CustodyLineHash {
    [OutputType([string])]
    param([Parameter(Mandatory)][string]$Line)
    Get-Sha256Hex -Bytes ((New-Object System.Text.UTF8Encoding($false)).GetBytes($Line))
}

function New-CustodyEntry {
    # The only place a custody line is built. Callers hash and append this same string.
    [OutputType([string])]
    param(
        [Parameter(Mandatory)][int]$Seq,
        [Parameter(Mandatory)][string]$Media,
        [AllowNull()][AllowEmptyString()][string]$From,
        [Parameter(Mandatory)][string]$To,
        [Parameter(Mandatory)][string]$Operator,
        [Parameter(Mandatory)][bool]$Wiped,
        [AllowNull()][AllowEmptyString()][string]$Bundle,
        [AllowNull()][AllowEmptyString()][string]$ManifestSha256,
        [Parameter(Mandatory)][string]$PrevSha256,
        [Parameter(Mandatory)][datetime]$Time
    )
    # $null stays null in the JSON: "from" when the media is new, "bundle" and the hash when it is empty.
    $nullIfEmpty = { param($v) if ([string]::IsNullOrEmpty($v)) { $null } else { [string]$v } }
    $entry = [ordered]@{
        seq             = $Seq
        time            = $Time.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", [Globalization.CultureInfo]::InvariantCulture)
        media           = $Media
        from            = (& $nullIfEmpty $From)
        to              = $To
        operator        = $Operator
        wiped           = $Wiped
        bundle          = (& $nullIfEmpty $Bundle)
        manifest_sha256 = (& $nullIfEmpty $ManifestSha256)
        prev_sha256     = $PrevSha256
    }
    $entry | ConvertTo-Json -Compress
}

function Add-CustodyEntry {
    param(
        [Parameter(Mandatory)][string]$LogPath,
        [Parameter(Mandatory)][string]$Line
    )
    if ($Line -match "[\r\n]") { throw 'A custody line must be one line.' }
    $dir = Split-Path -Parent $LogPath
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    # Not Add-Content or Out-File: they add a BOM or CRLF depending on the host.
    [IO.File]::AppendAllText($LogPath, $Line + "`n", (New-Object System.Text.UTF8Encoding($false)))
}

function Get-CustodyLineBytes {
    # Each line of the log as its raw bytes, without the LF. A missing or empty log has none.
    # Returns one ArrayList (the comma keeps PowerShell from unrolling it), so don't wrap the call in @().
    param([Parameter(Mandatory)][string]$LogPath)
    $lines = New-Object System.Collections.ArrayList
    if (-not (Test-Path -LiteralPath $LogPath)) { return , $lines }
    $raw = [IO.File]::ReadAllBytes($LogPath)
    $start = 0
    for ($i = 0; $i -lt $raw.Length; $i++) {
        if ($raw[$i] -eq 10) {
            $len = $i - $start
            $b = New-Object byte[] $len
            [Array]::Copy($raw, $start, $b, 0, $len)
            [void]$lines.Add($b)
            $start = $i + 1
        }
    }
    if ($start -lt $raw.Length) {
        # A last line with no LF: kept, so a cut-off line is noticed instead of ignored.
        $len = $raw.Length - $start
        $b = New-Object byte[] $len
        [Array]::Copy($raw, $start, $b, 0, $len)
        [void]$lines.Add($b)
    }
    , $lines
}

function Get-CustodyTail {
    # What the next entry needs: the last line's seq, and the hash of its bytes.
    param([Parameter(Mandatory)][string]$LogPath)
    $lines = Get-CustodyLineBytes -LogPath $LogPath
    if ($lines.Count -eq 0) { return [pscustomobject]@{ Seq = 0; Sha256 = $CustodyGenesisHash; Last = $null } }
    $lastBytes = [byte[]]$lines[$lines.Count - 1]
    $text = (New-Object System.Text.UTF8Encoding($false)).GetString($lastBytes)
    $obj = $text | ConvertFrom-Json
    [pscustomobject]@{ Seq = [int]$obj.seq; Sha256 = (Get-Sha256Hex -Bytes $lastBytes); Last = $obj }
}

function Test-CustodyLog {
    # Walks the chain. BadLine is the first line that does not fit the one before it.
    # An edit to the very last line can't be seen, because no later line holds its hash.
    [OutputType([pscustomobject])]
    param([Parameter(Mandatory)][string]$LogPath)
    $lines = Get-CustodyLineBytes -LogPath $LogPath
    $expectedPrev = $CustodyGenesisHash
    for ($i = 0; $i -lt $lines.Count; $i++) {
        $n = $i + 1
        $bytes = [byte[]]$lines[$i]
        try {
            $obj = (New-Object System.Text.UTF8Encoding($false)).GetString($bytes) | ConvertFrom-Json
        } catch {
            return [pscustomobject]@{ Ok = $false; Lines = $lines.Count; BadLine = $n }
        }
        if ($null -eq $obj -or [int]$obj.seq -ne $n -or [string]$obj.prev_sha256 -ne $expectedPrev) {
            return [pscustomobject]@{ Ok = $false; Lines = $lines.Count; BadLine = $n }
        }
        $expectedPrev = Get-Sha256Hex -Bytes $bytes
    }
    [pscustomobject]@{ Ok = $true; Lines = $lines.Count; BadLine = $null }
}

function Add-CustodyErrorEntry {
    # A failed move is not custody, so it goes beside the log, not into it. This file is not chained:
    # it only says which step failed, for the operator who has to finish the move.
    param(
        [Parameter(Mandatory)][string]$LogPath,
        [Parameter(Mandatory)][string]$Media,
        [AllowNull()][AllowEmptyString()][string]$From,
        [Parameter(Mandatory)][string]$To,
        [Parameter(Mandatory)][string]$Operator,
        [Parameter(Mandatory)][string]$Step,
        [Parameter(Mandatory)][string]$Message,
        [datetime]$Time = (Get-Date)
    )
    $nullIfEmpty = { param($v) if ([string]::IsNullOrEmpty($v)) { $null } else { [string]$v } }
    $entry = [ordered]@{
        time     = $Time.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", [Globalization.CultureInfo]::InvariantCulture)
        media    = $Media
        from     = (& $nullIfEmpty $From)
        to       = $To
        operator = $Operator
        step     = $Step
        error    = $Message
    }
    Add-CustodyEntry -LogPath $LogPath -Line ($entry | ConvertTo-Json -Compress)
}
