"""Deploy a published main-branch release to one SSM-managed EC2 instance."""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE_FILES = ("docker-compose.yml", "docker-compose.prod.yml", "rag_deploy.sh")
# Reserve time for both the candidate and the previous release (15 minutes each).
EXECUTION_TIMEOUT = 2700


def release_commands(tag, sha):
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or not re.fullmatch(
        rf"release-{sha}-[0-9]+-[0-9]+", tag
    ):
        raise ValueError("Expected the release tag for this commit")

    # Use a dedicated directory per release. The Compose project stays 'rag-agent'
    # so releases keep the existing PDF, Chroma and Ollama volumes.
    commands = [
        "set -eu",
        "umask 077",
        "mkdir -p /opt/rag-agent-deploy",
        "cd /opt/rag-agent-deploy",
        # A cancelled runner can leave an active SSM command behind.
        "exec 9>.deploy.lock",
        "flock -n 9 || { echo 'Another deployment holds the host lock' >&2; exit 1; }",
        f"mkdir -p {tag}",
        f"cd {tag}",
    ]
    for filename in RELEASE_FILES:
        digest = hashlib.sha256((ROOT / filename).read_bytes()).hexdigest()
        url = f"https://raw.githubusercontent.com/Pratik02-07/rag-agent/{sha}/{filename}"
        commands += [
            f"curl --fail --silent --show-error --retry 3 --retry-max-time 90 --max-time 60 -o {filename}.tmp {url}",
            f"echo '{digest}  {filename}.tmp' | sha256sum --check -",
            f"mv -f {filename}.tmp {filename}",
        ]
    commands.append(f"IMAGE_TAG={tag} bash ./rag_deploy.sh --release")
    return commands


def ssm(operation, *args):
    return subprocess.run(
        ["aws", "ssm", operation, *args, "--output", "json", "--no-cli-pager"],
        capture_output=True, text=True, timeout=60,
    )


def deploy(instance, tag, sha):
    if not re.fullmatch(r"i-(?:[a-f0-9]{8}|[a-f0-9]{17})", instance):
        raise ValueError("Configure EC2_INSTANCE_ID for the production environment")
    parameters = {
        "commands": release_commands(tag, sha),
        "executionTimeout": [str(EXECUTION_TIMEOUT)],
    }
    sent = ssm("send-command", "--instance-ids", instance,
               "--document-name", "AWS-RunShellScript",
               "--timeout-seconds", "120", "--parameters", json.dumps(parameters))
    if sent.returncode:
        raise RuntimeError(sent.stderr)
    command_id = json.loads(sent.stdout)["Command"]["CommandId"]
    print(f"Deploying {tag} with SSM command {command_id}", flush=True)
    # Sending a command only queues it. Wait for the actual host exit status.
    deadline = time.monotonic() + EXECUTION_TIMEOUT + 180
    while time.monotonic() < deadline:
        result = ssm("get-command-invocation", "--command-id", command_id,
                     "--instance-id", instance)
        if result.returncode:
            # Run Command is eventually consistent immediately after submission.
            if "InvocationDoesNotExist" not in result.stderr:
                raise RuntimeError(result.stderr)
        else:
            invocation = json.loads(result.stdout)
            status = invocation["Status"]
            if status == "Success" and invocation.get("ResponseCode") == 0:
                print(f"Deployment and health checks passed for {tag}")
                return
            if status not in {"Pending", "InProgress", "Delayed"}:
                # Surface the recovery outcome without printing arbitrary host logs.
                errors = invocation.get("StandardErrorContent") or ""
                outcome = "Rollback status unknown or no rollout started"
                for marker, message in (
                    ("ROLLBACK_FAILED", "Rollback failed, inspect EC2 immediately"),
                    ("ROLLBACK_SUCCEEDED", "Previous release restored and verified"),
                    ("ROLLBACK_UNAVAILABLE", "No earlier healthy release to restore"),
                ):
                    if any(line.startswith(marker + " ") for line in errors.splitlines()):
                        outcome = message
                        break
                raise RuntimeError(f"SSM {command_id}: {status}. {outcome}. Check Run Command output.")
        time.sleep(10)
    raise TimeoutError(f"Timed out waiting for SSM command {command_id}")


if __name__ == "__main__":
    try:
        deploy(os.environ["EC2_INSTANCE_ID"], os.environ["IMAGE_TAG"], os.environ["GITHUB_SHA"])
    except (KeyError, ValueError, RuntimeError, TimeoutError, subprocess.SubprocessError) as exc:
        sys.exit(f"Deployment failed: {exc}")
