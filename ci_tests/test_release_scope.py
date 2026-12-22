"""Exercise actual release and fallback decisions in CI."""

import json
import unittest

from ci_esta.testing.gha_expressions import evaluate_value
from ci_esta.testing.workflow_helpers import find_step, gate_requires, job_admitted
from ci_esta.testing.workflow_policy import (
    assert_no_implicit_success_on_skipped_ancestors,
    assert_release_scope_wiring,
)
from workflows import WORKFLOWS, workflow


class ReleaseScopeTests(unittest.TestCase):
    def test_release_branch_and_checkout_match_the_release_producer(self):
        assert_release_scope_wiring(WORKFLOWS)
        assert_no_implicit_success_on_skipped_ancestors(WORKFLOWS)
        package = json.loads((WORKFLOWS.parents[1] / "release-please-config.json").read_text())["packages"]["."]
        steps = workflow("release-please.yml")["jobs"]["release-please"]["steps"]
        target = next(s for s in steps if "gigaverse-app/ci-esta/actions/release-please@" in s.get("uses", ""))["with"][
            "target-branch"
        ]
        branch = f"release-please--branches--{target}--components--{package['package-name']}"
        release = find_step(workflow("ci.yml")["jobs"]["select-tests"]["steps"], "release")
        self.assertEqual(release["with"], {"profile": "python", "branch": branch})
        for attempt in (1, 2):
            event = {"event_name": "pull_request", "head_ref": branch, "run_attempt": attempt}
            self.assertEqual(job_admitted(release, {"github": event}), attempt == 1)

    def test_release_keeps_artifact_checks_and_fallback_keeps_the_planned_lanes(self):
        jobs = workflow("ci.yml")["jobs"]
        planner = jobs["select-tests"]
        planned = json.dumps({"tests": True, "routing": True, "dogfood": True, "package": True})
        for flag in ("true", "false", ""):
            verified = flag == "true"
            ctx = {
                "steps": {"release": {"outputs": {"release-only": flag}}, "plan": {"outputs": {"lanes": planned}}},
                "github": {"event_name": "pull_request"},
            }
            for step in planner["steps"]:
                if step.get("id") in {"plan", "inputs", "files", "evidence"} or "ci_file_config.py" in step.get(
                    "run", ""
                ):
                    self.assertEqual(job_admitted(step, ctx), not verified)
            outputs = {key: evaluate_value(planner["outputs"][key], ctx) for key in ("release-only", "lanes")}
            needs = {"select-tests": {"result": "success", "outputs": outputs}, "build": {"result": "success"}}
            for job in ("routing", "test", "test-py311", "dogfood", "build", "consumer-install"):
                expected = not verified or job in {"build", "consumer-install"}
                self.assertEqual(job_admitted(jobs[job], {"needs": needs}), expected, job)
                needs[job] = {"result": "skipped"}
                self.assertEqual(gate_requires(jobs, job, {"needs": needs}), expected, job)
                needs[job] = {"result": "success"}
            for job in ("select-tests", "lint-ci", "quality"):
                self.assertTrue(gate_requires(jobs, job, {"needs": needs}), job)
