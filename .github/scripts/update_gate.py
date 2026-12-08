#!/usr/bin/env python3
"""Gate market-data updates by snapshot freshness and the last updater attempt."""

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


FRESHNESS_LIMIT = timedelta(minutes=40)
MINIMUM_ATTEMPT_INTERVAL = timedelta(minutes=30)
RUNS_PER_PAGE = 100
UPDATER_STEP_NAME = "Run updater"
UPDATER_EVENTS = ("schedule", "workflow_dispatch")
STEP_STATUSES = ("completed", "in_progress", "queued")


class GateError(Exception):
    """A validation or GitHub API error that must prevent an unsafe update."""


def parse_timestamp(value, field_name):
    if not isinstance(value, str) or not value.strip():
        raise GateError(f"{field_name} is missing or is not a timestamp.")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise GateError(f"{field_name} is not a valid ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise GateError(f"{field_name} must include a timezone.")
    return parsed.astimezone(timezone.utc)


def evaluate_gate(updated_at, now, force, last_attempt_at=None):
    snapshot_time = parse_timestamp(updated_at, "data.json updated_at")
    if now.tzinfo is None or now.utcoffset() is None:
        raise GateError("Current time must include a timezone.")
    now = now.astimezone(timezone.utc)
    if snapshot_time > now:
        raise GateError("data.json updated_at is in the future; refusing to guess freshness.")

    if last_attempt_at is not None:
        if isinstance(last_attempt_at, datetime):
            if last_attempt_at.tzinfo is None or last_attempt_at.utcoffset() is None:
                raise GateError("Previous updater attempt must include a timezone.")
            attempt_time = last_attempt_at.astimezone(timezone.utc)
        else:
            attempt_time = parse_timestamp(
                last_attempt_at, "previous updater attempt"
            )
        if attempt_time > now:
            raise GateError("Previous updater attempt timestamp is in the future.")
        elapsed = now - attempt_time
        if elapsed < MINIMUM_ATTEMPT_INTERVAL:
            remaining = MINIMUM_ATTEMPT_INTERVAL - elapsed
            return False, (
                "API cooldown active; last updater attempt was "
                f"{int(elapsed.total_seconds() // 60)} minutes ago "
                f"({int(remaining.total_seconds() // 60)} minutes remain)."
            )

    if force:
        return True, "Manual workflow_dispatch bypasses freshness; API cooldown passed."

    age = now - snapshot_time
    if age < FRESHNESS_LIMIT:
        return False, (
            f"Snapshot is fresh ({int(age.total_seconds() // 60)} minutes old; "
            f"refresh threshold is {int(FRESHNESS_LIMIT.total_seconds() // 60)} minutes)."
        )
    return True, (
        f"Snapshot is stale ({int(age.total_seconds() // 60)} minutes old); "
        "running updater."
    )


def github_json(url, token):
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise GateError(
            f"GitHub Actions API returned HTTP {exc.code} while checking update history."
        ) from exc
    except URLError as exc:
        raise GateError(
            f"Could not check GitHub Actions update history ({type(exc.reason).__name__})."
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GateError("GitHub Actions API returned invalid JSON.") from exc


def find_last_updater_attempt(runs, current_run_id, fetch_jobs):
    if not isinstance(runs, list):
        raise GateError("GitHub Actions API returned an invalid workflow run list.")

    candidates = []
    for run in runs:
        if not isinstance(run, dict):
            raise GateError("GitHub Actions API returned an invalid workflow run.")
        run_id = run.get("id")
        event = run.get("event")
        if not isinstance(event, str):
            raise GateError("GitHub Actions API returned a run without a valid event.")
        if event not in UPDATER_EVENTS:
            continue

        if isinstance(run_id, bool) or not isinstance(run_id, int) or run_id < 1:
            raise GateError("GitHub Actions API returned a run without a valid id.")
        if str(run_id) == str(current_run_id):
            continue

        run_started_at = run.get("run_started_at")
        if run_started_at is None:
            if run.get("status") == "queued" or run.get("conclusion") == "cancelled":
                continue
            raise GateError(
                "GitHub Actions API returned a started workflow run without "
                "run_started_at."
            )
        candidates.append(
            (parse_timestamp(run_started_at, "workflow run run_started_at"), run_id)
        )

    # The API lists runs by creation time, but queued runs can start much later.
    # This workflow serializes runs, so run_started_at gives execution order.
    candidates.sort(key=lambda candidate: candidate[0], reverse=True)
    position = 0
    while position < len(candidates):
        run_started_at = candidates[position][0]
        same_start_runs = []
        while (
            position < len(candidates)
            and candidates[position][0] == run_started_at
        ):
            same_start_runs.append(candidates[position][1])
            position += 1

        attempts = []
        for run_id in same_start_runs:
            jobs = fetch_jobs(run_id)
            if not isinstance(jobs, list):
                raise GateError("GitHub Actions API returned an invalid job list.")
            for job in jobs:
                if not isinstance(job, dict):
                    raise GateError("GitHub Actions API returned an invalid job.")
                steps = job.get("steps")
                if not isinstance(steps, list):
                    raise GateError("GitHub Actions API returned invalid job steps.")
                for step in steps:
                    if not isinstance(step, dict):
                        raise GateError("GitHub Actions API returned an invalid job step.")
                    step_name = step.get("name")
                    if not isinstance(step_name, str) or not step_name.strip():
                        raise GateError(
                            "GitHub Actions API returned a job step without a valid name."
                        )
                    if step_name != UPDATER_STEP_NAME:
                        continue

                    if "conclusion" not in step:
                        raise GateError(
                            "GitHub Actions API updater step has no conclusion field."
                        )
                    conclusion = step["conclusion"]
                    if conclusion is not None and (
                        not isinstance(conclusion, str) or not conclusion.strip()
                    ):
                        raise GateError(
                            "GitHub Actions API updater step has an invalid conclusion."
                        )
                    status = step.get("status")
                    if not isinstance(status, str) or status not in STEP_STATUSES:
                        raise GateError(
                            "GitHub Actions API updater step has an invalid status."
                        )
                    if conclusion == "skipped":
                        continue

                    started_at = step.get("started_at")
                    if status == "queued":
                        if conclusion is not None:
                            raise GateError(
                                "Queued updater step unexpectedly has a conclusion."
                            )
                        if started_at is not None:
                            raise GateError(
                                "Queued updater step unexpectedly has a start timestamp."
                            )
                        continue
                    if status == "completed" and conclusion is None:
                        raise GateError(
                            "Completed updater step is missing its conclusion."
                        )
                    if not isinstance(started_at, str) or not started_at.strip():
                        raise GateError(
                            "A prior updater step ran without a valid start timestamp; "
                            "refusing to bypass the API cooldown."
                        )
                    attempts.append(
                        parse_timestamp(started_at, "previous updater attempt")
                    )

        if attempts:
            return max(attempts)
    return None


def recent_updater_attempt(token, repository, current_run_id, api_url):
    def fetch_jobs(run_id):
        if not isinstance(run_id, int):
            raise GateError("GitHub Actions API returned a run without a valid id.")
        jobs_url = (
            f"{api_url.rstrip('/')}/repos/{quote(repository, safe='/')}"
            f"/actions/runs/{run_id}/jobs?per_page={RUNS_PER_PAGE}"
        )
        payload = github_json(jobs_url, token)
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            raise GateError("GitHub Actions API response has no jobs list.")
        return jobs

    page = 1
    all_runs = []
    while True:
        workflow_url = (
            f"{api_url.rstrip('/')}/repos/{quote(repository, safe='/')}"
            f"/actions/workflows/update.yml/runs"
            f"?per_page={RUNS_PER_PAGE}&page={page}"
        )
        payload = github_json(workflow_url, token)
        runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
        if not isinstance(runs, list):
            raise GateError("GitHub Actions API response has no workflow_runs list.")
        if len(runs) > RUNS_PER_PAGE:
            raise GateError("GitHub Actions API returned too many workflow runs.")
        all_runs.extend(runs)
        if len(runs) < RUNS_PER_PAGE:
            break
        page += 1
    return find_last_updater_attempt(all_runs, current_run_id, fetch_jobs)


def _write_decision(should_update, reason):
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output_file:
            output_file.write(f"should_update={'true' if should_update else 'false'}\n")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary_file:
            summary_file.write(f"### Market-data update gate\n\n{reason}\n")
    print(f"Update gate: {reason}")


def main():
    try:
        with open("data.json", "r", encoding="utf-8") as data_file:
            data = json.load(data_file)
        if not isinstance(data, dict):
            raise GateError("data.json must contain a JSON object.")

        token = os.environ.get("GH_TOKEN", "").strip()
        repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
        run_id = os.environ.get("GITHUB_RUN_ID", "").strip()
        api_url = os.environ.get("GITHUB_API_URL", "https://api.github.com").strip()
        if not token or not repository or not run_id or not api_url:
            raise GateError("Missing GH_TOKEN or GitHub Actions run context.")

        force = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        now = datetime.now(timezone.utc)
        should_update, reason = evaluate_gate(
            data.get("updated_at"),
            now,
            force,
        )
        if should_update or force:
            attempt = recent_updater_attempt(token, repository, run_id, api_url)
            should_update, reason = evaluate_gate(
                data.get("updated_at"), now, force, attempt
            )
        _write_decision(should_update, reason)
    except (OSError, json.JSONDecodeError, GateError) as exc:
        message = str(exc).replace("\r", " ").replace("\n", " ")
        print(f"::error title=Market-data update gate failed::{message}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
