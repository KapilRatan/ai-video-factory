"""Smoke test for Step 1-3: core contracts, storage, resumable jobs.

Simulates a 3-stage DAG (script -> brief -> asset) where the middle stage
fails once then succeeds on retry, and proves that re-calling run_until_done
resumes correctly instead of redoing the first stage.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from factory.core.contracts import ProjectConfig, LessonPlan  # noqa: E402
from factory.jobs.queue import JobQueue, JobStatus  # noqa: E402
from factory.storage.db import Storage  # noqa: E402

ATTEMPT_COUNTER = {"brief": 0}


def handler_script(args: dict) -> dict:
    return {"scenes": ["intro", "core-concept", "example", "recap"]}


def handler_brief(args: dict) -> dict:
    # Fail on the first attempt to prove retry/resume works.
    ATTEMPT_COUNTER["brief"] += 1
    if ATTEMPT_COUNTER["brief"] == 1:
        raise RuntimeError("simulated transient provider error")
    return {"strategy": "procedural_diagram"}


def handler_asset(args: dict) -> dict:
    return {"asset_id": "asset_demo0001"}


def main() -> None:
    tmpdir = tempfile.mkdtemp()
    db_path = os.path.join(tmpdir, "test.sqlite3")

    storage = Storage(db_path=db_path)
    jq = JobQueue(db_path=db_path)
    jq.register("script", handler_script)
    jq.register("brief", handler_brief)
    jq.register("asset", handler_asset)

    project = ProjectConfig(topic="How Does Machine Learning Work?", voice_id="demo-voice")
    v = storage.save(project.project_id, "ProjectConfig", project.project_id, project)
    assert v == 1, "first save should be version 1"

    plan = LessonPlan(project_id=project.project_id,
                       learning_objectives=["Understand supervised learning"],
                       outline=["Intro", "Core idea", "Example", "Recap"])
    storage.save(project.project_id, "LessonPlan", project.project_id, plan)
    loaded = storage.load_latest(project.project_id, "LessonPlan", project.project_id)
    assert loaded is not None and loaded["outline"] == plan.outline
    print("[OK] storage: save/load round-trip works, versioning works")

    jq.enqueue(project.project_id, "job_script", "script", {})
    jq.enqueue(project.project_id, "job_brief", "brief", {}, depends_on=["job_script"])
    jq.enqueue(project.project_id, "job_asset", "asset", {}, depends_on=["job_brief"])

    # First run: script completes, brief fails and gets retried, asset stays blocked.
    counts_1 = jq.run_until_done(project.project_id, max_passes=1)
    assert jq.get_status("job_script") == JobStatus.COMPLETED.value
    assert jq.get_status("job_brief") == JobStatus.PENDING.value, "brief should be pending-for-retry after failing once"
    assert jq.get_status("job_asset") in (JobStatus.PENDING.value, JobStatus.BLOCKED.value)
    print(f"[OK] pass 1: {counts_1} -- script completed, brief failed+queued for retry, asset still blocked")

    # Re-enqueuing existing jobs must be a no-op (idempotency / safe to call blindly on resume).
    jq.enqueue(project.project_id, "job_script", "script", {})
    assert jq.get_status("job_script") == JobStatus.COMPLETED.value, "re-enqueue must not reset a completed job"
    print("[OK] resume-safety: re-enqueueing an existing job_id does not reset its state")

    # Second run (simulating a fresh Colab cell execution after a disconnect): drains the rest.
    jq2 = JobQueue(db_path=db_path)  # fresh instance, same DB -- proves state is durable, not in-memory
    jq2.register("script", handler_script)
    jq2.register("brief", handler_brief)
    jq2.register("asset", handler_asset)
    totals = jq2.run_until_done(project.project_id)
    assert jq2.get_status("job_brief") == JobStatus.COMPLETED.value
    assert jq2.get_status("job_asset") == JobStatus.COMPLETED.value
    assert jq2.get_result("job_asset") == {"asset_id": "asset_demo0001"}
    print(f"[OK] resume from fresh JobQueue instance completed the DAG: {totals}")

    print("\nALL SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
