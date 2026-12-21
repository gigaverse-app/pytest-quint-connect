"""Contract tests for CI-esta release-scope classification and native validation-gate waiver.

Verifies that .github/workflows/ci.yml:
- classifies first-attempt Release Please PRs against the exact real release branch derived from
  release-please-config.json and .github/workflows/release-please.yml;
- satisfies actions/release-scope permissions and merge-checkout prerequisites;
- waives only ordinary duplicated suites (routing, test, test-py311, dogfood) at Validation gate
  while preserving packaging, version/lock, wheel smoke, lint, and workflow checks;
- fails open on select-tests failure and avoids implicit success() / cancel-immune jobs.
"""

import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

WAIVED_JOBS = frozenset({"routing", "test", "test-py311", "dogfood"})
MANDATORY_ON_RELEASE = frozenset({"select-tests", "quality", "lint-ci", "build", "consumer-install"})


def _expected_release_branch() -> str:
    config = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))
    package_name = config["packages"]["."]["package-name"]
    rp_workflow = yaml.safe_load((WORKFLOWS / "release-please.yml").read_text(encoding="utf-8"))
    rp_steps = rp_workflow["jobs"]["release-please"]["steps"]
    rp_step = next(step for step in rp_steps if "googleapis/release-please-action@" in str(step.get("uses", "")))
    target_branch = rp_step["with"]["target-branch"]
    return f"release-please--branches--{target_branch}--components--{package_name}"


class ReleaseScopeWorkflowContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ci = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
        self.jobs = self.ci["jobs"]

    def test_release_scope_step_matches_real_release_branch_and_wiring(self) -> None:
        """INVARIANT: select-tests wires actions/release-scope with exact real branch, permissions, and merge checkout."""
        expected_branch = _expected_release_branch()
        planner = self.jobs["select-tests"]

        perms = planner.get("permissions") or {}
        self.assertIn(perms.get("contents"), {"read", "write"})
        self.assertIn(perms.get("pull-requests"), {"read", "write"})

        steps = planner["steps"]
        scope_indices = [
            idx
            for idx, step in enumerate(steps)
            if "gigaverse-app/ci-esta/actions/release-scope@" in str(step.get("uses", ""))
        ]
        self.assertEqual(len(scope_indices), 1, "select-tests must invoke actions/release-scope exactly once")
        scope_index = scope_indices[0]
        scope_step = steps[scope_index]

        checkout_steps = [
            step for step in steps[:scope_index] if str(step.get("uses", "")).startswith("actions/checkout@")
        ]
        self.assertTrue(checkout_steps, "actions/checkout must precede actions/release-scope")
        checkout_with = checkout_steps[-1].get("with") or {}
        fetch_depth = checkout_with.get("fetch-depth")
        self.assertTrue(
            fetch_depth == 0 or (isinstance(fetch_depth, int) and fetch_depth >= 2),
            f"actions/checkout before release-scope needs fetch-depth 0 or >=2, got {fetch_depth!r}",
        )
        self.assertNotIn("ref", checkout_with, "actions/checkout must keep the default PR merge commit")

        scope_with = scope_step.get("with") or {}
        self.assertEqual(scope_with.get("profile"), "python")
        self.assertEqual(scope_with.get("branch"), expected_branch)

        scope_if = str(scope_step.get("if", ""))
        self.assertIn("github.event_name == 'pull_request'", scope_if)
        self.assertIn("github.run_attempt == 1", scope_if)
        self.assertIn(f"github.head_ref == '{expected_branch}'", scope_if)

        # Every planning/file-selection/evidence step after release-scope (everything except the
        # lightweight PR evidence ownership marker) must skip when release-only == 'true'.
        step_id = scope_step["id"]
        skip_guard = f"steps.{step_id}.outputs.release-only != 'true'"
        gated_after_scope = [
            step for step in steps[scope_index + 1 :] if not str(step.get("name", "")).startswith("PR evidence #")
        ]
        self.assertTrue(gated_after_scope, "expected planning and evidence steps after release-scope")
        for step in gated_after_scope:
            label = step.get("id") or step.get("name") or step.get("uses")
            self.assertIn(skip_guard, str(step.get("if", "")), f"step {label!r} must skip on verified release PR")

        # Planner outputs must expose release-only/release-version and keep lanes defaulting to '{}' for truthful waiver.
        outputs = planner["outputs"]
        self.assertIn(f"steps.{step_id}.outputs.release-only", str(outputs["release-only"]))
        self.assertIn(f"steps.{step_id}.outputs.version", str(outputs["release-version"]))
        self.assertTrue(str(outputs["lanes"]).strip().endswith("|| '{}' }}"))

    def test_validation_gate_waives_only_ordinary_suites_and_preserves_packaging(self) -> None:
        """INVARIANT: Validation gate waives only ordinary suites and never waives packaging, lint, or planner."""
        gate = self.jobs["gate"]
        self.assertEqual(gate["name"], "Validation gate")
        self.assertEqual(set(gate["needs"]), WAIVED_JOBS | MANDATORY_ON_RELEASE)

        gate_step = next(
            step
            for step in gate["steps"]
            if "gigaverse-app/ci-esta/actions/validation-gate@" in str(step.get("uses", ""))
        )
        gate_with = gate_step["with"]
        self.assertEqual(gate_with["needs"], "${{ toJSON(needs) }}")
        self.assertEqual(gate_with["release-job"], "select-tests")
        self.assertEqual(gate_with["release-only"], "${{ needs.select-tests.outputs.release-only }}")

        waived = json.loads(gate_with["release-waive"])
        self.assertEqual(len(waived), len(set(waived)), "release-waive must not contain duplicates")
        self.assertEqual(set(waived), WAIVED_JOBS)
        self.assertTrue(set(waived).isdisjoint(MANDATORY_ON_RELEASE))

        # Every waived job must skip on verified release-only PRs and fail open if select-tests fails.
        for job_id in WAIVED_JOBS:
            condition = str(self.jobs[job_id].get("if", ""))
            self.assertIn("needs.select-tests.result != 'success'", condition)
            self.assertIn("needs.select-tests.outputs.release-only != 'true'", condition)

        # Packaging/version/lock/wheel-smoke jobs must always run on verified release-only PRs.
        for job_id in ("build", "consumer-install"):
            condition = str(self.jobs[job_id].get("if", ""))
            self.assertIn("needs.select-tests.result != 'success'", condition)
            self.assertIn("needs.select-tests.outputs.release-only == 'true'", condition)

        build_steps = self.jobs["build"]["steps"]
        version_check = [
            step
            for step in build_steps
            if "needs.select-tests.outputs.release-version" in str((step.get("env") or {}).values())
        ]
        self.assertEqual(
            len(version_check), 1, "build must verify built distributions match classified release-version"
        )

    def test_ci_jobs_guard_against_implicit_success_and_cancel_immunity(self) -> None:
        """INVARIANT: Every dependent job in ci.yml uses !cancelled() without bare always()."""
        for job_id, job in self.jobs.items():
            if "needs" not in job:
                continue
            condition = str(job.get("if", ""))
            self.assertIn("!cancelled()", condition, f"job {job_id!r} must guard with !cancelled()")
            self.assertNotIn("always()", condition, f"job {job_id!r} should not use redundant/cancel-immune always()")

    def test_ci_esta_workflow_policy_guards_when_available(self) -> None:
        """INVARIANT: Run CI-esta's shared workflow_policy checks across .github/workflows when installed."""
        from ci_esta.testing.workflow_policy import (
            assert_no_cancel_immune_jobs,
            assert_pr_triggers_ignore_base_branch,
        )

        assert_pr_triggers_ignore_base_branch(WORKFLOWS)
        assert_no_cancel_immune_jobs(WORKFLOWS)
        try:
            from ci_esta.testing.workflow_policy import (
                assert_no_implicit_success_on_skipped_ancestors,
                assert_release_scope_wiring,
            )
        except ImportError:
            return
        assert_release_scope_wiring(WORKFLOWS)
        assert_no_implicit_success_on_skipped_ancestors(WORKFLOWS)


if __name__ == "__main__":
    unittest.main()
