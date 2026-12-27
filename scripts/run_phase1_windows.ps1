[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repoRoot

$artifactBaseDir = Join-Path $repoRoot "artifacts/phase-1-windows"
$runStamp = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssfffZ")
$artifactDir = Join-Path $artifactBaseDir ("run-" + $runStamp)
New-Item -ItemType Directory -Path $artifactDir -Force | Out-Null
$transcriptPath = Join-Path $artifactDir "phase1-transcript.txt"
$reportPath = Join-Path $artifactDir "phase1-report.json"
$zipPath = Join-Path $env:TEMP ("restoreproof-awscli-v2.44.5-" + $PID + ".zip")
$tflintManifestPath = $null
$projectName = "restoreproof-p1-" + ([guid]::NewGuid().ToString("N").Substring(0, 12))
$script:TerraformExe = $null
$script:PackerExe = $null
$script:ShellCheckExe = $null
$script:TFLintExe = $null
$script:BashExe = $null

$script:GateResults = @()
$script:FailureMessage = $null
$script:Failed = $false
$script:ComposeContextReady = $false
$script:ComposeCleanupAuthorized = $false
$script:ApiImageCleanupAuthorized = $false
$script:TranscriptStarted = $false
$script:CheckovExe = $null
$script:ScenarioArtifactNames = $null
$script:ScenarioArtifactBackups = @()
$script:ScenarioArtifactInitiallyAbsent = @()
$script:ScenarioArtifactBackupDir = $null
$script:ScenarioArtifactOutputDir = $null
$script:CommitSha = $null
$script:RemoteHeadSha = $null
$script:BranchName = $null
$script:ToolVersions = [ordered]@{}
$script:ComposeCleanupStatus = "NOT_REQUIRED"

$envNames = @(
    "COMPOSE_PROJECT_NAME",
    "COMPOSE_FILE",
    "COMPOSE_PROFILES",
    "POSTGRES_SUPERUSER_PASSWORD",
    "APP_DB_PASSWORD",
    "POSTGRES_IMAGE",
    "API_IMAGE",
    "PACKER_PLUGIN_PATH",
    "PATH"
)
$originalEnv = @{}
foreach ($name in $envNames) {
    $originalEnv[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}

function Invoke-NativeCaptured {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [int[]]$AllowedExitCodes = @(0)
    )

    Write-Host ""
    Write-Host ("> " + $Label) -ForegroundColor Cyan
    $previousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & $Executable @Arguments 2>&1
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousErrorActionPreference
    }
    $text = ($output | ForEach-Object { $_.ToString() }) -join [Environment]::NewLine
    if (-not [string]::IsNullOrWhiteSpace($text)) {
        Write-Host $text
    }

    if ($AllowedExitCodes -notcontains $exitCode) {
        throw ($Label + " returned exit code " + $exitCode + ".")
    }

    return [pscustomobject]@{
        ExitCode = $exitCode
        Output = $text
    }
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )

    [void](Invoke-NativeCaptured -Label $Label -Executable $Executable -Arguments $Arguments)
}

function Invoke-Gate {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][scriptblock]$Action
    )

    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    Write-Host ""
    Write-Host ("========== " + $Name + " ==========") -ForegroundColor Yellow
    try {
        & $Action
        $timer.Stop()
        $script:GateResults += [pscustomobject]@{
            gate = $Name
            status = "PASS"
            duration_seconds = [math]::Round($timer.Elapsed.TotalSeconds, 2)
            detail = $null
        }
        Write-Host ($Name + ": PASS") -ForegroundColor Green
    }
    catch {
        $timer.Stop()
        $message = $_.Exception.Message
        $script:GateResults += [pscustomobject]@{
            gate = $Name
            status = "FAIL"
            duration_seconds = [math]::Round($timer.Elapsed.TotalSeconds, 2)
            detail = $message
        }
        throw
    }
}

function Preserve-IncompatibleEnvironment {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Reason
    )

    if (-not (Test-Path -LiteralPath $Path)) {
        return
    }

    $preservedRoot = Join-Path $repoRoot ".tools/preserved-environments"
    New-Item -ItemType Directory -Path $preservedRoot -Force | Out-Null
    $leaf = Split-Path -Path $Path -Leaf
    $stamp = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssfffZ")
    $preservedPath = Join-Path $preservedRoot ($leaf + ".preserved-" + $stamp + "-" + $PID)
    Move-Item -LiteralPath $Path -Destination $preservedPath
    Write-Host ("Preserved incompatible environment (" + $Reason + ") at " + $preservedPath) -ForegroundColor Yellow
}

function Install-VerifiedZipTool {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Uri,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][string]$ExecutableName
    )

    $cacheRoot = Join-Path $repoRoot ".tools/cache"
    $archiveCache = Join-Path $cacheRoot ($Name + ".zip")
    $stagingRoot = Join-Path $env:TEMP ("restoreproof-" + $Name + "-staging-" + $PID)
    $stagingExecutable = Join-Path $stagingRoot $ExecutableName
    $destinationExecutable = Join-Path $Destination $ExecutableName
    $downloadPath = Join-Path $env:TEMP ("restoreproof-" + $Name + "-download-" + $PID + ".zip")

    New-Item -ItemType Directory -Path $cacheRoot -Force | Out-Null
    try {
        if (-not (Test-Path -LiteralPath $archiveCache -PathType Leaf)) {
            Write-Host ("Downloading pinned " + $Name + " from its official release URL.")
            Invoke-WebRequest -Uri $Uri -OutFile $downloadPath -UseBasicParsing
            $downloadSha256 = (Get-FileHash -Path $downloadPath -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($downloadSha256 -ne $ExpectedSha256.ToLowerInvariant()) {
                throw ($Name + " downloaded archive SHA-256 mismatch. Expected " + $ExpectedSha256 + "; received " + $downloadSha256 + ".")
            }
            Move-Item -LiteralPath $downloadPath -Destination $archiveCache
        }

        $cachedSha256 = (Get-FileHash -Path $archiveCache -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($cachedSha256 -ne $ExpectedSha256.ToLowerInvariant()) {
            throw ($Name + " cached archive SHA-256 mismatch. Refusing to use modified cached content.")
        }

        if (Test-Path -LiteralPath $stagingRoot) {
            Remove-Item -LiteralPath $stagingRoot -Recurse -Force
        }
        New-Item -ItemType Directory -Path $stagingRoot -Force | Out-Null
        Expand-Archive -LiteralPath $archiveCache -DestinationPath $stagingRoot -Force
        if (-not (Test-Path -LiteralPath $stagingExecutable -PathType Leaf)) {
            throw ($Name + " verified archive did not contain the expected executable " + $ExecutableName + ".")
        }

        New-Item -ItemType Directory -Path $Destination -Force | Out-Null
        Copy-Item -LiteralPath $stagingExecutable -Destination $destinationExecutable -Force
        if (-not (Test-Path -LiteralPath $destinationExecutable -PathType Leaf)) {
            throw ($Name + " executable was not materialized from its verified archive.")
        }
        return $destinationExecutable
    }
    finally {
        foreach ($temporaryPath in @($downloadPath, $stagingRoot)) {
            if (Test-Path -LiteralPath $temporaryPath) {
                Remove-Item -LiteralPath $temporaryPath -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
    }
}
function Get-GitBashExecutable {
    $gitCommand = Get-Command "git" -ErrorAction SilentlyContinue
    if ($null -eq $gitCommand -or -not $gitCommand.Source) {
        throw "Git for Windows is required because the local validation gate uses Bash."
    }
    $gitRoot = Split-Path (Split-Path $gitCommand.Source -Parent) -Parent
    $candidates = @(
        (Join-Path $gitRoot "bin/bash.exe"),
        (Join-Path $gitRoot "usr/bin/bash.exe")
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }
    $bashCommand = Get-Command "bash" -ErrorAction SilentlyContinue
    if ($null -ne $bashCommand -and $bashCommand.Source -and $bashCommand.Source -notmatch "WindowsApps") {
        return $bashCommand.Source
    }
    throw "Git is present but its bundled Bash executable was not found. Install Git for Windows with Bash components."
}

function Get-DockerProjectResources {
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet("container", "volume", "network")]
        [string]$ResourceType
    )

    $filter = "label=com.docker.compose.project=$projectName"
    switch ($ResourceType) {
        "container" { $arguments = @("ps", "-aq", "--filter", $filter) }
        "volume" { $arguments = @("volume", "ls", "-q", "--filter", $filter) }
        "network" { $arguments = @("network", "ls", "-q", "--filter", $filter) }
    }
    $result = Invoke-NativeCaptured -Label ("Inventory Docker " + $ResourceType) -Executable "docker" -Arguments $arguments
    return @($result.Output -split "\r?\n" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
}

try {
    Start-Transcript -Path $transcriptPath -Force | Out-Null
    $script:TranscriptStarted = $true

    Write-Host "RestoreProof Phase 1 — Windows workstation parity"
    Write-Host "Repository: $repoRoot"
    Write-Host "Temporary Compose project: $projectName"
    Write-Host "Per-run evidence directory: $artifactDir"
    Write-Host "Safety: no AWS CLI command, AWS SDK call, Terraform apply/destroy, Packer build or AWS deployment is performed."
    Write-Host "The AWS CLI ZIP step below downloads and hashes the official installer archive only."
    Write-Host "Python project dependencies and Checkov use separate ignored virtual environments."
    Write-Host "Terraform, Packer, ShellCheck and TFLint are checksum-verified portable tools under ignored .tools/."
    Write-Host "No global Python packages, system PATH entries, or AWS operations are changed."

    Invoke-Gate -Name "Repository identity and clean-worktree preflight" -Action {
        $top = (& git rev-parse --show-toplevel 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { throw "Unable to resolve Git repository root." }
        if ([IO.Path]::GetFullPath($top) -ne [IO.Path]::GetFullPath($repoRoot)) {
            throw "The script is not running from the Git repository root."
        }

        $script:BranchName = (& git branch --show-current 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { throw "Unable to identify the current Git branch." }
        if ($script:BranchName -ne "chatgpt/rc5-engineering") {
            throw ("Expected branch chatgpt/rc5-engineering; found " + $script:BranchName + ".")
        }

        $dirty = @(& git status --porcelain 2>&1)
        if ($LASTEXITCODE -ne 0) { throw "Unable to inspect Git working-tree status." }
        if ($dirty.Count -gt 0) {
            throw "Working tree is not clean. No files were changed by this script; preserve and review local changes before retrying."
        }

        Invoke-Native -Label "Fetch latest engineering branch" -Executable "git" -Arguments @("fetch", "origin")
        Invoke-Native -Label "Fast-forward only to latest engineering branch" -Executable "git" -Arguments @("pull", "--ff-only", "origin", "chatgpt/rc5-engineering")

        $script:RemoteHeadSha = (& git rev-parse "origin/chatgpt/rc5-engineering" 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0 -or $script:RemoteHeadSha -notmatch "^[0-9a-f]{40}$") {
            throw "Unable to resolve a valid fetched remote engineering-branch SHA."
        }

        $script:CommitSha = (& git rev-parse HEAD 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0 -or $script:CommitSha -notmatch "^[0-9a-f]{40}$") {
            throw "Unable to capture a valid Git commit SHA."
        }
        if ($script:CommitSha -ne $script:RemoteHeadSha) {
            throw "The local checkout is not exactly at origin/chatgpt/rc5-engineering after fast-forward. Refusing to verify a local-only or divergent commit."
        }

        Write-Host ("Branch: " + $script:BranchName)
        Write-Host ("Commit: " + $script:CommitSha)
        Write-Host ("Remote engineering head: " + $script:RemoteHeadSha)
    }

    Invoke-Gate -Name "Toolchain preflight" -Action {
        $requiredTools = @("git", "py", "docker")
        foreach ($tool in $requiredTools) {
            if ($null -eq (Get-Command $tool -ErrorAction SilentlyContinue)) {
                throw ("Required tool " + $tool + " is not on PATH. Install the documented toolchain, then rerun this script.")
            }
        }

        # Fail early with an actionable message when the Docker Desktop Linux engine is stopped.
        $dockerReadiness = Invoke-NativeCaptured -Label "Docker engine readiness; start Docker Desktop and use Linux containers if this fails" -Executable "docker" -Arguments @("info")
        $launcher = Invoke-NativeCaptured -Label "Python 3.12 launcher check" -Executable "py" -Arguments @("-3.12", "--version")
        $venvPath = Join-Path $repoRoot ".venv"
        $script:PythonExe = Join-Path $venvPath "Scripts/python.exe"
        if (-not (Test-Path -LiteralPath $script:PythonExe -PathType Leaf)) {
            if (Test-Path -LiteralPath $venvPath) {
                Preserve-IncompatibleEnvironment -Path $venvPath -Reason "missing Windows Python executable"
            }
            Invoke-Native -Label "Create isolated repository Python environment" -Executable "py" -Arguments @("-3.12", "-m", "venv", ".venv")
        }

        $venvScripts = Join-Path $venvPath "Scripts"
        $env:PATH = $venvScripts + ";" + $env:PATH
        $pyNumeric = Invoke-NativeCaptured -Label "Isolated Python numeric version" -Executable $script:PythonExe -Arguments @("-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))")
        $pythonVersion = [version]$pyNumeric.Output.Trim()
        if ($pythonVersion.Major -ne 3 -or $pythonVersion.Minor -ne 12) {
            Preserve-IncompatibleEnvironment -Path $venvPath -Reason ("Python " + $pythonVersion.ToString() + "; expected 3.12")
            Invoke-Native -Label "Recreate isolated repository Python 3.12 environment" -Executable "py" -Arguments @("-3.12", "-m", "venv", ".venv")
            $pyNumeric = Invoke-NativeCaptured -Label "Recreated isolated Python numeric version" -Executable $script:PythonExe -Arguments @("-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))")
            $pythonVersion = [version]$pyNumeric.Output.Trim()
            if ($pythonVersion.Major -ne 3 -or $pythonVersion.Minor -ne 12) {
                throw "The Python Launcher did not create the required Python 3.12 environment."
            }
        }
        $script:ToolVersions.python = "Python " + $pythonVersion.ToString()
        $script:ToolVersions.python_executable = $script:PythonExe

        Invoke-Native -Label "Install project runtime and bounded development dependencies into .venv" -Executable $script:PythonExe -Arguments @(
            "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements.txt", "-r", "requirements-dev.txt"
        )
        $toolsRoot = Join-Path $repoRoot ".tools"
        $checkovVenvPath = Join-Path $toolsRoot "checkov-venv"
        $checkovPython = Join-Path $checkovVenvPath "Scripts/python.exe"
        $script:CheckovPython = Join-Path $checkovVenvPath "Scripts/python.exe"
        $script:CheckovScript = Join-Path $checkovVenvPath "Scripts/checkov"
        New-Item -ItemType Directory -Path $toolsRoot -Force | Out-Null
        if (-not (Test-Path -LiteralPath $checkovPython -PathType Leaf)) {
            if (Test-Path -LiteralPath $checkovVenvPath) {
                Preserve-IncompatibleEnvironment -Path $checkovVenvPath -Reason "incomplete Checkov virtual environment"
            }
            Invoke-Native -Label "Create isolated Checkov tool environment" -Executable "py" -Arguments @("-3.12", "-m", "venv", $checkovVenvPath)
        }
        $checkovNumeric = Invoke-NativeCaptured -Label "Isolated Checkov Python numeric version" -Executable $checkovPython -Arguments @("-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))")
        $checkovPythonVersion = [version]$checkovNumeric.Output.Trim()
        if ($checkovPythonVersion.Major -ne 3 -or $checkovPythonVersion.Minor -ne 12) {
            Preserve-IncompatibleEnvironment -Path $checkovVenvPath -Reason ("Checkov Python " + $checkovPythonVersion.ToString() + "; expected 3.12")
            Invoke-Native -Label "Recreate isolated Checkov Python 3.12 environment" -Executable "py" -Arguments @("-3.12", "-m", "venv", $checkovVenvPath)
            $checkovNumeric = Invoke-NativeCaptured -Label "Recreated Checkov Python numeric version" -Executable $checkovPython -Arguments @("-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))")
            $checkovPythonVersion = [version]$checkovNumeric.Output.Trim()
            if ($checkovPythonVersion.Major -ne 3 -or $checkovPythonVersion.Minor -ne 12) {
                throw "The Python Launcher did not create the required Checkov Python 3.12 environment."
            }
        }
        Invoke-Native -Label "Install CI-pinned Checkov into isolated .tools/checkov-venv" -Executable $checkovPython -Arguments @(
            "-m", "pip", "install", "--disable-pip-version-check", "checkov==3.2.389"
        )

        $toolsBin = Join-Path $repoRoot ".tools/bin"
        $script:TerraformExe = Install-VerifiedZipTool -Name "terraform-1.10.5" -Uri "https://releases.hashicorp.com/terraform/1.10.5/terraform_1.10.5_windows_amd64.zip" -ExpectedSha256 "4e2c6b7232aa30026baf9fe575f1bf4006c2a0cbbcdcbd244573dc188b439239" -Destination (Join-Path $toolsBin "terraform-1.10.5") -ExecutableName "terraform.exe"
        $script:PackerExe = Install-VerifiedZipTool -Name "packer-1.16.3" -Uri "https://releases.hashicorp.com/packer/1.16.3/packer_1.16.3_windows_amd64.zip" -ExpectedSha256 "257bb1af9ff9771aaa5542ee764c439d0983b6e28d6ae2f6e0e3b586489bc108" -Destination (Join-Path $toolsBin "packer-1.16.3") -ExecutableName "packer.exe"
        $script:ShellCheckExe = Install-VerifiedZipTool -Name "shellcheck-0.10.0" -Uri "https://github.com/koalaman/shellcheck/releases/download/v0.10.0/shellcheck-v0.10.0.zip" -ExpectedSha256 "eb6cd53a54ea97a56540e9d296ce7e2fa68715aa507ff23574646c1e12b2e143" -Destination (Join-Path $toolsBin "shellcheck-0.10.0") -ExecutableName "shellcheck.exe"

        $tflintManifestPath = Join-Path $env:TEMP ("restoreproof-tflint-checksums-" + $PID + ".txt")
        Invoke-WebRequest -Uri "https://github.com/terraform-linters/tflint/releases/download/v0.66.0/checksums.txt" -OutFile $tflintManifestPath -UseBasicParsing
        $manifestHash = (Get-FileHash -Path $tflintManifestPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($manifestHash -ne "d69beed409567ffb05b76bb62c9bdea57b8bc97dd46d02378bbf017c54846e40") {
            throw "TFLint release checksum manifest does not match the pinned upstream manifest digest."
        }
        $tflintLine = @(Get-Content -LiteralPath $tflintManifestPath | Where-Object { $_ -match "^([0-9a-f]{64})\s+\*?tflint_windows_amd64\.zip$" })
        if ($tflintLine.Count -ne 1) { throw "Pinned TFLint manifest did not contain exactly one Windows AMD64 archive checksum." }
        $tflintSha256 = [regex]::Match($tflintLine[0], "^([0-9a-f]{64})").Groups[1].Value
        if ($tflintSha256 -ne "e3acd1d89c735ce6e09108c9277f26076ebeb385c1f77a73c1cbf1826ed626a7") {
            throw "TFLint Windows AMD64 artifact checksum differs from the reviewed release pin."
        }
        $script:TFLintExe = Install-VerifiedZipTool -Name "tflint-0.66.0" -Uri "https://github.com/terraform-linters/tflint/releases/download/v0.66.0/tflint_windows_amd64.zip" -ExpectedSha256 $tflintSha256 -Destination (Join-Path $toolsBin "tflint-0.66.0") -ExecutableName "tflint.exe"
        Remove-Item -LiteralPath $tflintManifestPath -Force -ErrorAction SilentlyContinue

        $script:BashExe = Get-GitBashExecutable
        $env:PATH = (Split-Path $script:BashExe -Parent) + ";" + $env:PATH
        $tf = Invoke-NativeCaptured -Label "Terraform version" -Executable $script:TerraformExe -Arguments @("version")
        if ($tf.Output -notmatch "Terraform v1\.10\.5") { throw "Portable Terraform 1.10.5 verification failed." }
        $script:ToolVersions.terraform = (($tf.Output -split "\r?\n")[0]).Trim()

        $pk = Invoke-NativeCaptured -Label "Packer version" -Executable $script:PackerExe -Arguments @("version")
        if ($pk.Output -notmatch "Packer v1\.16\.3") { throw "Portable Packer 1.16.3 verification failed." }
        $script:ToolVersions.packer = (($pk.Output -split "\r?\n")[0]).Trim()

        $sc = Invoke-NativeCaptured -Label "ShellCheck version" -Executable $script:ShellCheckExe -Arguments @("--version")
        if ($sc.Output -notmatch "0\.10\.0") { throw "Portable ShellCheck 0.10.0 verification failed." }
        $script:ToolVersions.shellcheck = (($sc.Output -split "\r?\n" | Where-Object { $_ -match "version:" } | Select-Object -First 1)).Trim()

        $tl = Invoke-NativeCaptured -Label "TFLint version" -Executable $script:TFLintExe -Arguments @("--version")
        if ($tl.Output -notmatch "0\.66\.0") { throw "Portable TFLint 0.66.0 verification failed." }
        $script:ToolVersions.tflint = (($tl.Output -split "\r?\n")[0]).Trim()
        $script:ToolVersions.bash_path = $script:BashExe

        $dc = Invoke-NativeCaptured -Label "Docker Compose version" -Executable "docker" -Arguments @("compose", "version")
        if ($dc.Output -notmatch "Docker Compose version v?([2-9]|[1-9][0-9]+)\.") { throw "Docker Compose v2 or newer is required." }
        $script:ToolVersions.docker_compose = (($dc.Output -split "\r?\n")[0]).Trim()

        $sh = Invoke-NativeCaptured -Label "Bash version" -Executable $script:BashExe -Arguments @("--version")
        $script:ToolVersions.bash = (($sh.Output -split "\r?\n")[0]).Trim()

        $ck = Invoke-NativeCaptured -Label "Checkov version" -Executable $script:CheckovPython -Arguments @($script:CheckovScript, "--version")
        if ($ck.Output -notmatch "3\.2\.389") { throw "Checkov 3.2.389 is required to match hosted CI." }
        $script:ToolVersions.checkov = $ck.Output.Trim()

        $dockerContext = Invoke-NativeCaptured -Label "Docker context" -Executable "docker" -Arguments @("context", "show")
        $dockerEndpointTemplate = "{{(index .Endpoints " + [string][char]34 + "docker" + [string][char]34 + ").Host}}"
        $dockerEndpoint = Invoke-NativeCaptured -Label "Docker daemon endpoint" -Executable "docker" -Arguments @(
            "context", "inspect", $dockerContext.Output.Trim(), "--format", $dockerEndpointTemplate
        )
        if ($dockerEndpoint.Output.Trim() -notmatch "^(npipe://|unix://)") {
            throw "The active Docker endpoint is not a local named-pipe or Unix socket. Refusing to operate on a remote Docker daemon."
        }
        $script:ToolVersions.docker_context = $dockerContext.Output.Trim()
        $script:ToolVersions.docker_endpoint = $dockerEndpoint.Output.Trim()

        $dockerOs = Invoke-NativeCaptured -Label "Docker engine operating-system mode" -Executable "docker" -Arguments @("info", "--format", "{{.OSType}}")
        if ($dockerOs.Output.Trim() -ne "linux") {
            throw "Docker Desktop must be running Linux containers for the PostgreSQL recovery harness."
        }
        $script:ToolVersions.docker_engine_mode = $dockerOs.Output.Trim()
    }

    Invoke-Gate -Name "Gate A — Python tests, structural audits and strict supply-chain locks" -Action {
        Invoke-Native -Label "Compile Python source" -Executable $script:PythonExe -Arguments @("-m", "compileall", "-q", "app", "scripts", "lambdas", "tests")
        Invoke-Native -Label "Full offline test suite" -Executable $script:PythonExe -Arguments @("-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v")
        Invoke-Native -Label "Step Functions and structural audit" -Executable $script:PythonExe -Arguments @("scripts/structural_audit.py")
        Invoke-Native -Label "Custom infrastructure policy audit" -Executable $script:PythonExe -Arguments @("scripts/iac_policy_audit.py")
        Invoke-Native -Label "Synthetic evidence pass/failure/tamper fixtures" -Executable $script:PythonExe -Arguments @(
            "scripts/verify_evidence.py",
            "fixtures/synthetic_scenarios/01_synthetic_pass.json",
            "fixtures/synthetic_scenarios/02_synthetic_watermark_regression.json",
            "fixtures/synthetic_scenarios/03_synthetic_checksum_corruption.json"
        )

        $tampered = Invoke-NativeCaptured -Label "Expected rejection of forged-PASS evidence fixture" -Executable $script:PythonExe -Arguments @(
            "scripts/verify_evidence.py",
            "fixtures/synthetic_scenarios/04_synthetic_tampered_forged_pass.json"
        ) -AllowedExitCodes @(3)
        if ($tampered.ExitCode -ne 3) { throw "Tampered forged-PASS fixture did not return expected exit code 3." }

        Invoke-Native -Label "Strict Python, Terraform and Packer pin inventory" -Executable $script:PythonExe -Arguments @("scripts/generate_lockfiles.py", "--strict")
    }

    Invoke-Gate -Name "Gate B — Terraform format and offline validation of all roots" -Action {
        Invoke-Native -Label "Terraform format check" -Executable $script:TerraformExe -Arguments @("fmt", "-check", "-recursive", "infra/")
        $roots = @("infra/bootstrap-oidc", "infra/evidence", "infra/cleanroom")
        foreach ($root in $roots) {
            Invoke-Native -Label ("Terraform backend-free init: " + $root) -Executable $script:TerraformExe -Arguments @("-chdir=" + $root, "init", "-backend=false", "-input=false", "-lockfile=readonly")
            Invoke-Native -Label ("Terraform validate: " + $root) -Executable $script:TerraformExe -Arguments @("-chdir=" + $root, "validate")
        }
    }

    Invoke-Gate -Name "Gate C — Packer static validation and installer digest verification" -Action {
        $env:PACKER_PLUGIN_PATH = Join-Path $repoRoot ".tools/packer-plugins"
        New-Item -ItemType Directory -Path $env:PACKER_PLUGIN_PATH -Force | Out-Null
        $script:ToolVersions.packer_plugin_path = $env:PACKER_PLUGIN_PATH

        $awsCliVersion = "2.44.5"
        $expectedSha = "6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b"
        $postgresImage = "postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85"

        $uri = "https://awscli.amazonaws.com/awscli-exe-linux-aarch64-" + $awsCliVersion + ".zip"
        Write-Host "Downloading pinned AWS CLI installer archive from the official vendor URL (no AWS API call)."
        Invoke-WebRequest -Uri $uri -OutFile $zipPath -UseBasicParsing
        $actualSha = (Get-FileHash -Path $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
        Write-Host ("AWS CLI installer ZIP SHA-256: " + $actualSha)
        if ($actualSha -ne $expectedSha) { throw "AWS CLI installer archive SHA-256 does not match the committed pin." }

        Invoke-Native -Label "Packer plugin initialization" -Executable $script:PackerExe -Arguments @("init", "packer/validator-ami.pkr.hcl")
        Invoke-Native -Label "Packer format check" -Executable $script:PackerExe -Arguments @("fmt", "-check", "packer/validator-ami.pkr.hcl")
        Invoke-Native -Label "Packer static validation (synthetic AMI ID only; no build)" -Executable $script:PackerExe -Arguments @(
            "validate",
            "-var=source_ami_id=ami-0123456789abcdef0",
            "-var=source_ami_owner=137112412989",
            "-var=aws_cli_version=" + $awsCliVersion,
            "-var=aws_cli_zip_sha256=" + $expectedSha,
            "-var=postgres_image=" + $postgresImage,
            "-var=git_commit=windows-phase1-static-validation",
            "packer/validator-ami.pkr.hcl"
        )
    }

    Invoke-Gate -Name "Gate D — Bash, ShellCheck, TFLint and Checkov" -Action {
                $shellFiles = @(& git ls-files "*.sh")
        if ($LASTEXITCODE -ne 0 -or $shellFiles.Count -ne 4) {
            throw ("Expected the four tracked shell scripts used by CI; Git reports " + $shellFiles.Count + ". Review the checkout before continuing.")
        }
        foreach ($relativeFile in $shellFiles) {
            $portablePath = $relativeFile.Replace("\", "/")
            $fileName = Split-Path $relativeFile -Leaf
            Invoke-Native -Label ("Bash syntax: " + $fileName) -Executable $script:BashExe -Arguments @("-n", $portablePath)
            Invoke-Native -Label ("ShellCheck: " + $fileName) -Executable $script:ShellCheckExe -Arguments @("-S", "warning", $portablePath)
        }

        foreach ($root in @("infra/bootstrap-oidc", "infra/evidence", "infra/cleanroom")) {
            Invoke-Native -Label ("TFLint: " + $root) -Executable $script:TFLintExe -Arguments @("--chdir=" + $root)
        }
        Invoke-Native -Label "Checkov Terraform security scan" -Executable $script:CheckovPython -Arguments @(
            $script:CheckovScript, "-d", "infra/", "--framework", "terraform", "--compact", "--quiet", "--soft-fail-on", "LOW"
        )
    }

    Invoke-Gate -Name "Gate E — Docker Desktop PostgreSQL 17 graceful and crash recovery" -Action {
        $env:COMPOSE_PROJECT_NAME = $projectName
        $env:COMPOSE_FILE = Join-Path $repoRoot "compose.yaml"
        $env:COMPOSE_PROFILES = ""
        $env:POSTGRES_SUPERUSER_PASSWORD = ([guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N"))
        $env:APP_DB_PASSWORD = ([guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N"))
        $env:POSTGRES_IMAGE = "postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85"
        $env:API_IMAGE = "restoreproof-api:" + $projectName
        $script:ComposeContextReady = $true

        $containers = Get-DockerProjectResources -ResourceType "container"
        $volumes = Get-DockerProjectResources -ResourceType "volume"
        $networks = Get-DockerProjectResources -ResourceType "network"
        if ($containers.Count -gt 0 -or $volumes.Count -gt 0 -or $networks.Count -gt 0) {
            throw "The randomly named Docker Compose project unexpectedly already has resources. Refusing to touch them."
        }

        $existingApiImage = Invoke-NativeCaptured -Label "Check that this unique Phase 1 API image tag is unused" -Executable "docker" -Arguments @("image", "inspect", $env:API_IMAGE) -AllowedExitCodes @(0, 1)
        if ($existingApiImage.ExitCode -eq 0) {
            throw "The randomly generated API image tag already exists. Refusing to reuse or remove a pre-existing Docker image."
        }
        if ($existingApiImage.Output -notmatch "(?i)No such image") {
            throw "Docker did not conclusively confirm that the generated API image tag is absent. Refusing cleanup authorization."
        }

        $script:ApiImageCleanupAuthorized = $true
        $script:ComposeCleanupAuthorized = $true

        $portsInUse = @(Get-NetTCPConnection -State Listen -LocalPort 8000, 8001 -ErrorAction SilentlyContinue)
        if ($portsInUse.Count -gt 0) {
            $occupied = ($portsInUse | Select-Object -ExpandProperty LocalPort -Unique) -join ", "
            throw "Local port(s) $occupied are already listening. Stop the conflicting local service before running Gate E."
        }

        $script:ScenarioArtifactNames = @(
            "copied-cluster-state.json",
            "graceful-scenario-result.json",
            "crash-scenario-result.json",
            "graceful-rows.tsv",
            "crash-rows.tsv",
            "crash-writer-ack.json"
        )
        $script:ScenarioArtifactBackupDir = Join-Path $artifactDir "prior-artifacts"
        $script:ScenarioArtifactOutputDir = Join-Path $artifactDir "scenario-results"
        New-Item -ItemType Directory -Path $script:ScenarioArtifactBackupDir -Force | Out-Null
        New-Item -ItemType Directory -Path $script:ScenarioArtifactOutputDir -Force | Out-Null
        $script:ScenarioArtifactBackups = @()
        $script:ScenarioArtifactInitiallyAbsent = @()
        foreach ($artifactName in $script:ScenarioArtifactNames) {
            $sourceArtifact = Join-Path (Join-Path $repoRoot "artifacts") $artifactName
            if (Test-Path -LiteralPath $sourceArtifact -PathType Leaf) {
                $backupArtifact = Join-Path $script:ScenarioArtifactBackupDir $artifactName
                Copy-Item -LiteralPath $sourceArtifact -Destination $backupArtifact -Force
                $script:ScenarioArtifactBackups += $artifactName
                Remove-Item -LiteralPath $sourceArtifact -Force
            }
            else {
                $script:ScenarioArtifactInitiallyAbsent += $artifactName
            }
        }

        Invoke-Native -Label "Validate Docker Compose configuration" -Executable "docker" -Arguments @("compose", "config", "--quiet")
        Invoke-Native -Label "Local environment preflight (no AWS SDK or CLI calls)" -Executable $script:PythonExe -Arguments @("scripts/preflight.py")
        Invoke-Native -Label "Start local PostgreSQL 17 and API containers" -Executable "docker" -Arguments @("compose", "up", "-d", "--build", "--wait", "db", "api")
        Invoke-Native -Label "Verify PGDATA and PGWAL mount contract" -Executable "docker" -Arguments @(
            "compose", "exec", "-T", "db", "bash", "/usr/local/bin/check_restoreproof_mounts.sh"
        )
        Invoke-Native -Label "Graceful-stop copy and recovery scenario" -Executable $script:PythonExe -Arguments @("scripts/run_scenario.py", "graceful")
        Invoke-Native -Label "Forced-crash and WAL recovery scenario" -Executable $script:PythonExe -Arguments @("scripts/run_scenario.py", "crash", "--crash-after-seconds", "3")

        $checksum = Invoke-NativeCaptured -Label "Offline pg_checksums on cleanly stopped restored PostgreSQL 17" -Executable $script:PythonExe -Arguments @("scripts/pg_checksums.py", "restored-db")
        if ($checksum.Output -notmatch "Bad checksums:\s*0") {
            throw "pg_checksums output did not explicitly report Bad checksums: 0."
        }

        $gracefulPath = Join-Path $repoRoot "artifacts/graceful-scenario-result.json"
        $crashPath = Join-Path $repoRoot "artifacts/crash-scenario-result.json"
        foreach ($path in @($gracefulPath, $crashPath)) {
            if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
                throw ("Expected scenario evidence file is missing: " + $path)
            }
            $evidence = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
            if ($evidence.integrity -ne "INTEGRITY_OK") { throw "A scenario did not report INTEGRITY_OK." }
            if ([int]$evidence.recovered_watermark -lt [int]$evidence.expected_acknowledged_sequence) {
                throw "A scenario recovered below its highest acknowledged write watermark."
            }
            if ($evidence.pg_amcheck_status -ne "PASS") { throw "A scenario did not report pg_amcheck PASS." }
            if ($evidence.row_stream_verification.contiguous_rows_verified -ne $true) {
                throw "A scenario did not verify contiguous recovered rows."
            }
            if ($evidence.row_stream_verification.payload_hashes_verified -ne $true) {
                throw "A scenario did not verify all recovered payload SHA-256 hashes."
            }
            if ([int]$evidence.row_stream_verification.payload_hash_mismatch_count -ne 0) {
                throw "A scenario reported recovered payload hash mismatches."
            }
        }
        Write-Host "Graceful and forced-crash scenario evidence assertions: PASS"
    }
}
catch {
    $script:Failed = $true
    $script:FailureMessage = $_.Exception.Message
    Write-Host ""
    Write-Host ("PHASE 1 FAILED: " + $script:FailureMessage) -ForegroundColor Red
}
finally {
    if ($script:ComposeContextReady) {
        if ($null -ne $script:ScenarioArtifactNames) {
            try {
                foreach ($artifactName in $script:ScenarioArtifactNames) {
                    $sourceArtifact = Join-Path (Join-Path $repoRoot "artifacts") $artifactName
                    if (Test-Path -LiteralPath $sourceArtifact -PathType Leaf) {
                        Copy-Item -LiteralPath $sourceArtifact -Destination (Join-Path $script:ScenarioArtifactOutputDir $artifactName) -Force
                    }
                }
            }
            catch {
                $script:Failed = $true
                if ([string]::IsNullOrWhiteSpace($script:FailureMessage)) { $script:FailureMessage = "Unable to preserve generated scenario evidence: " + $_.Exception.Message }
                Write-Host $script:FailureMessage -ForegroundColor Red
            }
        }
        if ($script:ComposeCleanupAuthorized) {
            if ($script:Failed) {
                Write-Host ""
                Write-Host "Capturing diagnostics for this authorized, unique Phase 1 Compose project." -ForegroundColor Yellow
                try { [void](Invoke-NativeCaptured -Label "Docker Compose service inventory" -Executable "docker" -Arguments @("compose", "ps", "--all") -AllowedExitCodes @(0, 1)) } catch {}
                try { [void](Invoke-NativeCaptured -Label "Docker Compose logs" -Executable "docker" -Arguments @("compose", "logs", "--no-color", "--tail=300") -AllowedExitCodes @(0, 1)) } catch {}
            }

            try {
                [void](Invoke-NativeCaptured -Label "Remove only this verified-empty-at-start Phase 1 Compose project" -Executable "docker" -Arguments @(
                    "compose", "--profile", "restore", "--profile", "tools", "down", "-v", "--remove-orphans"
                ))
                $remainingContainers = Get-DockerProjectResources -ResourceType "container"
                $remainingVolumes = Get-DockerProjectResources -ResourceType "volume"
                $remainingNetworks = Get-DockerProjectResources -ResourceType "network"
                if ($remainingContainers.Count -gt 0 -or $remainingVolumes.Count -gt 0 -or $remainingNetworks.Count -gt 0) {
                    throw "Docker cleanup audit found resources still labelled with the Phase 1 project."
                }

                if ($script:ApiImageCleanupAuthorized) {
                    $image = Invoke-NativeCaptured -Label "Inspect only this uniquely tagged API image for this run" -Executable "docker" -Arguments @("image", "inspect", $env:API_IMAGE) -AllowedExitCodes @(0, 1)
                    if ($image.ExitCode -eq 0) {
                        Invoke-Native -Label "Remove only this run unique API image tag" -Executable "docker" -Arguments @("image", "rm", $env:API_IMAGE)
                    }
                    elseif ($image.Output -notmatch "(?i)No such image") {
                        throw "Docker could not conclusively inspect the unique API image tag after cleanup."
                    }
                }
                $script:ComposeCleanupStatus = "PASS — containers, project network, named volumes and unique API image tag absent"
                Write-Host $script:ComposeCleanupStatus -ForegroundColor Green
            }
            catch {
                $script:ComposeCleanupStatus = "FAIL — " + $_.Exception.Message
                $script:Failed = $true
                if ([string]::IsNullOrWhiteSpace($script:FailureMessage)) { $script:FailureMessage = $script:ComposeCleanupStatus }
                Write-Host $script:ComposeCleanupStatus -ForegroundColor Red
            }
        }
        else {
            $script:ComposeCleanupStatus = "NOT RUN — project inventory was not proven empty; no Docker resources were modified"
            Write-Host $script:ComposeCleanupStatus -ForegroundColor Yellow
        }
    }

    if ($script:ComposeContextReady -and $null -ne $script:ScenarioArtifactNames -and $null -ne $script:ScenarioArtifactBackups) {
        try {
            foreach ($artifactName in $script:ScenarioArtifactBackups) {
                $rootArtifact = Join-Path (Join-Path $repoRoot "artifacts") $artifactName
                $backupArtifact = Join-Path $script:ScenarioArtifactBackupDir $artifactName
                if (Test-Path -LiteralPath $rootArtifact -PathType Leaf) {
                    Remove-Item -LiteralPath $rootArtifact -Force
                }
                if (Test-Path -LiteralPath $backupArtifact -PathType Leaf) {
                    Copy-Item -LiteralPath $backupArtifact -Destination $rootArtifact -Force
                }
            }
            foreach ($artifactName in $script:ScenarioArtifactInitiallyAbsent) {
                $rootArtifact = Join-Path (Join-Path $repoRoot "artifacts") $artifactName
                if (Test-Path -LiteralPath $rootArtifact -PathType Leaf) {
                    Remove-Item -LiteralPath $rootArtifact -Force
                }
            }
        }
        catch {
            $script:Failed = $true
            if ([string]::IsNullOrWhiteSpace($script:FailureMessage)) { $script:FailureMessage = "Unable to restore pre-existing scenario artifacts: " + $_.Exception.Message }
            Write-Host $script:FailureMessage -ForegroundColor Red
        }
    }

    foreach ($name in $envNames) {
        [Environment]::SetEnvironmentVariable($name, $originalEnv[$name], "Process")
    }

    if (Test-Path -LiteralPath $zipPath) {
        Remove-Item -LiteralPath $zipPath -Force -ErrorAction SilentlyContinue
    }
    if ($null -ne $tflintManifestPath -and (Test-Path -LiteralPath $tflintManifestPath)) {
        Remove-Item -LiteralPath $tflintManifestPath -Force -ErrorAction SilentlyContinue
    }

    $requiredLocalGatePatterns = @("Gate A —*", "Gate B —*", "Gate C —*", "Gate D —*", "Gate E —*")
    $allLocalGatesPassed = $true
    foreach ($pattern in $requiredLocalGatePatterns) {
        $gateMatches = @($script:GateResults | Where-Object { $_.gate -like $pattern -and $_.status -eq "PASS" })
        if ($gateMatches.Count -ne 1) {
            $allLocalGatesPassed = $false
        }
    }

    $report = [ordered]@{
        project = "RestoreProof"
        all_local_gates_a_to_e_passed = $allLocalGatesPassed
        phase = "1 — Windows workstation parity"
        generated_at_utc = [DateTime]::UtcNow.ToString("o")
        repository_root = $repoRoot
        branch = $script:BranchName
        commit_sha = $script:CommitSha
        remote_head_sha = $script:RemoteHeadSha
        compose_project = $projectName
        tool_versions = $script:ToolVersions
        gates = $script:GateResults
        docker_cleanup = $script:ComposeCleanupStatus
        aws_api_calls_attempted = $false
        terraform_apply_or_destroy_attempted = $false
        packer_build_attempted = $false
        overall = if ($script:Failed) { "FAIL — see transcript" } elseif ($allLocalGatesPassed -and $script:ComposeCleanupStatus -like "PASS*") { "LOCAL GATES A–E PASS — GitHub exact-head Gate F must be verified separately" } else { "INCOMPLETE" }
        failure = $script:FailureMessage
        transcript = $transcriptPath
        scenario_artifacts = (Join-Path $artifactDir "scenario-results")
    }
    try {
        $report | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $reportPath -Encoding UTF8
    }
    catch {
        $script:Failed = $true
        if ([string]::IsNullOrWhiteSpace($script:FailureMessage)) { $script:FailureMessage = "Unable to write the Phase 1 JSON report: " + $_.Exception.Message }
        Write-Host $script:FailureMessage -ForegroundColor Red
    }

    if ($script:TranscriptStarted) {
        try { Stop-Transcript | Out-Null } catch {}
    }
}

Write-Host ""
Write-Host ("Report: " + $reportPath)
Write-Host ("Transcript: " + $transcriptPath)
if ($script:Failed) {
    Write-Host "Do not mark Phase 1 complete. Preserve the report and transcript for remediation." -ForegroundColor Red
    exit 1
}

Write-Host "Local Phase 1 checks completed. Verify GitHub Actions Gate F on this exact commit before closing the phase." -ForegroundColor Green
exit 0
