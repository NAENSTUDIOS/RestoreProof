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

    def test_checkov_uses_separate_venv_and_does_not_mutate_project_test_environment(self) -> None:
        self.assertIn('$script:CheckovExe = Join-Path $checkovVenvPath "Scripts/checkov.exe"', self.source)
        self.assertIn('Install CI-pinned Checkov into isolated .tools/checkov-venv', self.source)
        self.assertIn('-Executable $script:CheckovExe -Arguments @("--version")', self.source)
        self.assertIn('-Executable $script:CheckovExe -Arguments @(', self.source)
        self.assertNotIn('"checkov==3.2.389"', self.source.split('Install project runtime and bounded development dependencies into .venv')[1].split('$toolsRoot =')[0])

    def test_terraform_init_is_backend_free_and_versions_match_ci(self) -> None:
        self.assertIn('"init", "-backend=false", "-input=false", "-lockfile=readonly"', self.source)
        self.assertIn("Terraform v1\\.10\\.5", self.source)
        self.assertIn("Packer v1\\.16\\.3", self.source)
        self.assertIn("0\\.66\\.0", self.source)
        self.assertIn("3\\.2\\.389", self.source)

    def test_docker_project_and_image_are_unique_and_cleanup_is_scoped(self) -> None:
        self.assertIn('$projectName = "restoreproof-p1-" + ([guid]::NewGuid()', self.source)
        self.assertIn('$env:COMPOSE_PROJECT_NAME = $projectName', self.source)
        self.assertIn('$env:COMPOSE_FILE = Join-Path $repoRoot "compose.yaml"', self.source)
        self.assertIn('$env:COMPOSE_PROFILES = ""', self.source)
        self.assertIn('$env:API_IMAGE = "restoreproof-api:" + $projectName', self.source)
        self.assertIn('-notmatch "^(npipe://|unix://)"', self.source)
        self.assertIn('label=com.docker.compose.project=$projectName', self.source)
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

    def test_report_requires_each_local_gate_a_through_e_to_pass(self) -> None:
        self.assertIn(
            '$requiredLocalGatePatterns = @("Gate A —*", "Gate B —*", "Gate C —*", "Gate D —*", "Gate E —*")',
            self.source,
        )
        self.assertIn("$gateMatches.Count -ne 1", self.source)
        self.assertIn("all_local_gates_a_to_e_passed = $allLocalGatesPassed", self.source)
        self.assertIn("elseif ($allLocalGatesPassed -and $script:ComposeCleanupStatus -like \"PASS*\")", self.source)


if __name__ == "__main__":
    unittest.main()
