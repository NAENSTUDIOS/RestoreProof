"""Static safety contract for the one-shot Windows Phase 1 runner."""

from pathlib import Path
import re
import unittest


class WindowsPhase1RunnerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        cls.runner = repo_root / "scripts" / "run_phase1_windows.ps1"
        cls.source = cls.runner.read_text(encoding="utf-8")
        cls.gitignore = (repo_root / ".gitignore").read_text(encoding="utf-8")

    def test_all_five_local_gates_are_explicit_and_ordered(self) -> None:
        gate_names = re.findall(r'Invoke-Gate -Name "(Gate [A-E] —[^"]+)"', self.source)
        self.assertEqual(len(gate_names), 5, gate_names)
        self.assertEqual([name[5] for name in gate_names], list("ABCDE"))

    def test_runner_has_no_live_aws_or_mutating_cloud_commands(self) -> None:
        self.assertNotIn('-Executable "aws"', self.source)
        self.assertNotRegex(self.source, r'(?im)^\s*(?:&\s*)?aws(?:\.exe)?\s+\w+')
        self.assertNotRegex(self.source, r'-Arguments\s+@\("apply"')
        self.assertNotRegex(self.source, r'-Arguments\s+@\("destroy"')
        self.assertNotRegex(self.source, r'-Arguments\s+@\("build"')
        self.assertIn('aws_api_calls_attempted = $false', self.source)
        self.assertIn('terraform_apply_or_destroy_attempted = $false', self.source)
        self.assertIn('packer_build_attempted = $false', self.source)

    def test_python_venv_is_created_before_its_interpreter_is_used(self) -> None:
        launcher_check = self.source.index(
            'Invoke-NativeCaptured -Label "Python 3.12 launcher check" -Executable "py"'
        )
        executable_assignment = self.source.index(
            '$script:PythonExe = Join-Path $venvPath "Scripts/python.exe"'
        )
        venv_creation = self.source.index(
            'Invoke-Native -Label "Create isolated repository Python environment" -Executable "py"'
        )
        venv_python_use = self.source.index(
            'Invoke-NativeCaptured -Label "Isolated Python numeric version" -Executable $script:PythonExe'
        )
        self.assertLess(launcher_check, executable_assignment)
        self.assertLess(executable_assignment, venv_creation)
        self.assertLess(venv_creation, venv_python_use)

    def test_incompatible_virtual_environments_are_preserved_before_recreation(self) -> None:
        self.assertIn("function Preserve-IncompatibleEnvironment", self.source)
        self.assertIn('$preservedRoot = Join-Path $repoRoot ".tools/preserved-environments"', self.source)
        self.assertIn("Move-Item -LiteralPath $Path -Destination $preservedPath", self.source)
        self.assertIn('Preserve-IncompatibleEnvironment -Path $venvPath -Reason "missing Windows Python executable"', self.source)
        self.assertIn('Preserve-IncompatibleEnvironment -Path $checkovVenvPath -Reason "incomplete Checkov virtual environment"', self.source)
        self.assertIn("Recreate isolated repository Python 3.12 environment", self.source)
        self.assertIn("expected 3.12", self.source)

    def test_checkov_venv_must_use_python_312(self) -> None:
        self.assertIn('"Isolated Checkov Python numeric version"', self.source)
        self.assertIn('$checkovPythonVersion.Minor -ne 12', self.source)
        self.assertIn('Preserve-IncompatibleEnvironment -Path $checkovVenvPath -Reason ("Checkov Python "', self.source)
        self.assertIn("Recreate isolated Checkov Python 3.12 environment", self.source)

    def test_packer_plugins_are_installed_inside_ignored_repository_tools(self) -> None:
        self.assertIn('"PACKER_PLUGIN_PATH"', self.source)
        self.assertIn('$env:PACKER_PLUGIN_PATH = Join-Path $repoRoot ".tools/packer-plugins"', self.source)
        self.assertIn("packer_plugin_path = $env:PACKER_PLUGIN_PATH", self.source)
        self.assertIn("foreach ($name in $envNames)", self.source)

    def test_checkov_uses_separate_venv_and_does_not_mutate_project_test_environment(self) -> None:
        self.assertIn('$script:CheckovPython = Join-Path $checkovVenvPath "Scripts/python.exe"', self.source)
        self.assertIn('$script:CheckovScript = Join-Path $checkovVenvPath "Scripts/checkov"', self.source)
        self.assertIn('Install CI-pinned Checkov into isolated .tools/checkov-venv', self.source)
        self.assertIn('-Executable $script:CheckovPython -Arguments @($script:CheckovScript, "--version")', self.source)
        self.assertIn('-Executable $script:CheckovPython -Arguments @(\n            $script:CheckovScript,', self.source)
        self.assertNotIn('"checkov==3.2.389"', self.source.split('Install project runtime and bounded development dependencies into .venv')[1].split('$toolsRoot =')[0])

    def test_runner_verifies_exact_remote_engineering_head_after_fast_forward(self) -> None:
        self.assertIn(
            '$script:RemoteHeadSha = (& git rev-parse "origin/chatgpt/rc5-engineering"',
            self.source,
        )
        self.assertIn("if ($script:CommitSha -ne $script:RemoteHeadSha)", self.source)
        self.assertIn("Refusing to verify a local-only or divergent commit", self.source)
        self.assertIn("remote_head_sha = $script:RemoteHeadSha", self.source)

    def test_terraform_init_is_backend_free_and_versions_match_ci(self) -> None:
        self.assertIn('"init", "-backend=false", "-input=false", "-lockfile=readonly"', self.source)
        self.assertIn("Terraform v1\\.10\\.5", self.source)
        self.assertIn("Packer v1\\.16\\.3", self.source)
        self.assertIn("0\\.66\\.0", self.source)
        self.assertIn("3\\.2\\.389", self.source)
        self.assertIn('Install-VerifiedZipTool -Name "terraform-1.10.5"', self.source)
        self.assertIn('Install-VerifiedZipTool -Name "packer-1.16.3"', self.source)
        self.assertIn('Install-VerifiedZipTool -Name "shellcheck-0.10.0"', self.source)
        self.assertIn('Install-VerifiedZipTool -Name "tflint-0.66.0"', self.source)

    def test_docker_project_and_image_are_unique_and_cleanup_is_scoped(self) -> None:
        self.assertIn('$projectName = "restoreproof-p1-" + ([guid]::NewGuid()', self.source)
        self.assertIn("$script:ComposeCleanupAuthorized = $false", self.source)
        self.assertIn("$script:ComposeCleanupAuthorized = $true", self.source)
        self.assertIn("$script:ApiImageCleanupAuthorized = $false", self.source)
        self.assertIn("$script:ApiImageCleanupAuthorized = $true", self.source)
        self.assertIn("if ($script:ApiImageCleanupAuthorized)", self.source)
        self.assertIn("Check that this unique Phase 1 API image tag is unused", self.source)
        self.assertIn("Refusing to reuse or remove a pre-existing Docker image", self.source)
        self.assertIn("if ($script:ComposeCleanupAuthorized)", self.source)
        self.assertIn("NOT RUN — project inventory was not proven empty", self.source)
        self.assertIn('$env:COMPOSE_PROJECT_NAME = $projectName', self.source)
        self.assertIn('$env:COMPOSE_FILE = Join-Path $repoRoot "compose.yaml"', self.source)
        self.assertIn('$env:COMPOSE_PROFILES = ""', self.source)
        self.assertIn('$env:API_IMAGE = "restoreproof-api:" + $projectName', self.source)
        self.assertIn('-notmatch "^(npipe://|unix://)"', self.source)
        self.assertIn('label=com.docker.compose.project=$projectName', self.source)
        self.assertIn('Substring(0, 12)', self.source)
        self.assertIn('$portablePath = $relativeFile.Replace("\\", "/")', self.source)
        self.assertIn('"down", "-v", "--remove-orphans"', self.source)
        self.assertIn('"image", "rm", $env:API_IMAGE', self.source)
        self.assertNotIn('"system", "prune"', self.source)

    def test_preexisting_local_scenario_evidence_is_restored(self) -> None:
        self.assertIn("$script:ScenarioArtifactBackups = @()", self.source)
        self.assertIn("$script:ScenarioArtifactInitiallyAbsent = @()", self.source)
        self.assertIn("Copy-Item -LiteralPath $sourceArtifact", self.source)
        self.assertIn("Copy-Item -LiteralPath $backupArtifact -Destination $rootArtifact", self.source)
        self.assertIn("Unable to restore pre-existing scenario artifacts", self.source)

    def test_recovery_watermark_never_regresses_below_acknowledged_writes(self) -> None:
        self.assertIn(
            "if ([int]$evidence.recovered_watermark -lt [int]$evidence.expected_acknowledged_sequence)",
            self.source,
        )
        self.assertIn("payload_hash_mismatch_count", self.source)
        self.assertIn("Bad checksums:\\s*0", self.source)

    def test_terraform_local_state_and_provider_cache_are_ignored(self) -> None:
        self.assertIn(".terraform/", self.gitignore)
        self.assertIn("*.tfstate", self.gitignore)
        self.assertIn("*.tfstate.*", self.gitignore)
        self.assertIn("*.tfplan", self.gitignore)
        self.assertNotIn(".terraform.lock.hcl", self.gitignore)

    def test_portable_tool_installation_is_hash_pinned_and_local(self) -> None:
        self.assertIn("function Install-VerifiedZipTool", self.source)
        self.assertIn("$tflintManifestPath = $null", self.source)
        self.assertIn('$archiveCache = Join-Path $cacheRoot ($Name + ".zip")', self.source)
        self.assertIn('$cachedSha256 -ne $ExpectedSha256.ToLowerInvariant()', self.source)
        self.assertIn('Copy-Item -LiteralPath $stagingExecutable -Destination $destinationExecutable -Force', self.source)
        self.assertIn("$downloadSha256 -ne $ExpectedSha256.ToLowerInvariant()", self.source)
        self.assertIn("$cachedSha256 -ne $ExpectedSha256.ToLowerInvariant()", self.source)
        self.assertIn("e3acd1d89c735ce6e09108c9277f26076ebeb385c1f77a73c1cbf1826ed626a7", self.source)
        self.assertIn("d69beed409567ffb05b76bb62c9bdea57b8bc97dd46d02378bbf017c54846e40", self.source)
        self.assertIn("eb6cd53a54ea97a56540e9d296ce7e2fa68715aa507ff23574646c1e12b2e143", self.source)
        self.assertIn("4e2c6b7232aa30026baf9fe575f1bf4006c2a0cbbcdcbd244573dc188b439239", self.source)
        self.assertIn("257bb1af9ff9771aaa5542ee764c439d0983b6e28d6ae2f6e0e3b586489bc108", self.source)
        self.assertIn('Join-Path $repoRoot ".tools/bin"', self.source)

    def test_report_requires_each_local_gate_a_through_e_to_pass(self) -> None:
        self.assertIn(
            '$requiredLocalGatePatterns = @("Gate A —*", "Gate B —*", "Gate C —*", "Gate D —*", "Gate E —*")',
            self.source,
        )
        self.assertIn("$gateMatches.Count -ne 1", self.source)
        self.assertIn("all_local_gates_a_to_e_passed = $allLocalGatesPassed", self.source)
        self.assertIn("elseif ($allLocalGatesPassed -and $script:ComposeCleanupStatus -like \"PASS*\")", self.source)

    def test_runner_with_non_ascii_uses_utf8_bom_for_powershell_51(self) -> None:
        raw = self.runner.read_bytes()
        if any(byte >= 0x80 for byte in raw):
            self.assertTrue(
                raw.startswith(b"\xef\xbb\xbf"),
                "scripts/run_phase1_windows.ps1 contains non-ASCII UTF-8 characters and must include a UTF-8 BOM for Windows PowerShell 5.1.",
            )


if __name__ == "__main__":
    unittest.main()
