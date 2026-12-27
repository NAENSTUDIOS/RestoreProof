[CmdletBinding()]
param(
    [switch]$ExecuteReadOnlyLookups,
    [string]$OutputPath = "artifacts/phase-2-ami/ami-verification.json"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Region = "ap-south-1"
$ExpectedOwnerId = "137112412989"
$ParameterName = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Phase = "preflight"

function Invoke-AwsReadOnly {
    param(
        [Parameter(Mandatory = $true)][string]$Action,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )

    Write-Host ("> aws " + $Action)
    $raw = & aws @Arguments 2>$null
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        throw ("AWS read-only action '" + $Action + "' failed with exit code " + $exitCode + ". No alternate profile, API fallback, or mutating action was attempted.")
    }
    return ($raw -join [Environment]::NewLine)
}

if (-not $ExecuteReadOnlyLookups) {
    Write-Error "STOPPED: no AWS calls were made. Re-run only after the owner has confirmed the Phase 2 read-only authorization and supplies -ExecuteReadOnlyLookups."
    exit 2
}

try {
    if (-not (Get-Command aws -ErrorAction SilentlyContinue)) {
        throw "AWS CLI is not available on PATH."
    }

    $Phase = "sts:GetCallerIdentity"
    $identityJson = Invoke-AwsReadOnly -Action "sts get-caller-identity" -Arguments @(
        "sts", "get-caller-identity", "--output", "json"
    )
    $identity = ConvertFrom-Json -InputObject $identityJson
    if ([string]::IsNullOrWhiteSpace([string]$identity.Account) -or
        [string]::IsNullOrWhiteSpace([string]$identity.Arn)) {
        throw "STS returned an incomplete caller identity."
    }

    $Phase = "ssm:GetParameter"
    $amiId = (Invoke-AwsReadOnly -Action "ssm get-parameter" -Arguments @(
        "ssm", "get-parameter",
        "--region", $Region,
        "--name", $ParameterName,
        "--query", "Parameter.Value",
        "--output", "text"
    )).Trim()

    if ($amiId -notmatch '^ami-[0-9a-f]{8,17}$') {
        throw "The public parameter did not return a syntactically valid AMI ID."
    }

    $Phase = "ec2:DescribeImages"
    $imageJson = Invoke-AwsReadOnly -Action "ec2 describe-images" -Arguments @(
        "ec2", "describe-images",
        "--region", $Region,
        "--owners", $ExpectedOwnerId,
        "--image-ids", $amiId,
        "--output", "json"
    )
    $imageResponse = ConvertFrom-Json -InputObject $imageJson
    $images = @($imageResponse.Images)
    if ($images.Count -ne 1) {
        throw ("Expected exactly one official AMI metadata record; received " + $images.Count + ".")
    }

    $image = $images[0]
    $checks = [ordered]@{
        image_id_matches_parameter = ([string]$image.ImageId -eq $amiId)
        owner_is_official = ([string]$image.OwnerId -eq $ExpectedOwnerId)
        architecture_is_arm64 = ([string]$image.Architecture -eq "arm64")
        state_is_available = ([string]$image.State -eq "available")
        image_is_public = ($image.Public -eq $true)
        image_type_is_machine = ([string]$image.ImageType -eq "machine")
        virtualization_is_hvm = ([string]$image.VirtualizationType -eq "hvm")
        root_device_is_ebs = ([string]$image.RootDeviceType -eq "ebs")
        name_matches_al2023_arm64 = ([string]$image.Name -match '^al2023-ami-.*-arm64$')
    }

    $failedChecks = @($checks.GetEnumerator() | Where-Object { -not $_.Value } | ForEach-Object { $_.Key })
    if ($failedChecks.Count -gt 0) {
        throw ("AMI metadata failed validation checks: " + ($failedChecks -join ", "))
    }

    $report = [ordered]@{
        schema_version = "restoreproof.phase2.ami_identity.v1"
        status = "PASS"
        region = $Region
        parameter_name = $ParameterName
        caller_identity_verified = $true
        account_id_recorded = $false
        caller_arn_recorded = $false
        ami = [ordered]@{
            image_id = [string]$image.ImageId
            owner_id = [string]$image.OwnerId
            name = [string]$image.Name
            architecture = [string]$image.Architecture
            state = [string]$image.State
            creation_date = [string]$image.CreationDate
            virtualization_type = [string]$image.VirtualizationType
            root_device_type = [string]$image.RootDeviceType
            public = [bool]$image.Public
        }
        checks = $checks
        aws_read_only_actions = @(
            "sts:GetCallerIdentity",
            "ssm:GetParameter",
            "ec2:DescribeImages"
        )
        no_mutating_actions_performed = $true
        packer_build_performed = $false
        live_restore_performed = $false
        generated_at_utc = [DateTime]::UtcNow.ToString("o")
    }

    $json = ConvertTo-Json -InputObject $report -Depth 8
    if ([IO.Path]::IsPathRooted($OutputPath)) {
        $fullPath = [IO.Path]::GetFullPath($OutputPath)
    }
    else {
        $fullPath = [IO.Path]::GetFullPath((Join-Path $RepoRoot $OutputPath))
    }
    $parent = Split-Path -Parent $fullPath
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($fullPath, $json + [Environment]::NewLine, $utf8)

    Write-Host ("PHASE2_AMI_IDENTITY=PASS")
    Write-Host ("AMI_ID=" + [string]$image.ImageId)
    Write-Host ("REPORT=" + $fullPath)
    Write-Host "No Packer build, deployment, snapshot, restore, or AWS resource mutation was performed."
    exit 0
}
catch {
    Write-Error ("PHASE2_AMI_IDENTITY=BLOCKED at " + $Phase + ". " + $_.Exception.Message)
    Write-Error "No fallback profile, credential inspection, alternate AMI guess, Packer build, or AWS resource mutation was attempted."
    exit 1
}
