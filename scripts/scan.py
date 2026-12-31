"""Run Trivy against both services. A scan without a package inventory fails."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    "dependencies": [("Fe-rag", "npm"), ("be-rag", "pip")],
    "images": [("rag-frontend:ci", "os-pkgs"), ("rag-backend:ci", "os-pkgs")],
}


def scan(target, inventory):
    image = inventory == "os-pkgs"
    command = ["trivy", "image" if image else "fs",
               "--scanners", "vuln" if image else "vuln,secret",
               "--severity", "HIGH,CRITICAL", "--ignore-unfixed",
               "--format", "json", "--list-all-pkgs", "--exit-code", "1"]
    if image:
        # Scan the loaded Buildx output. Never fall back to a registry tag.
        command += ["--image-src", "docker"]
    else:
        command += ["--include-dev-deps"]
    result = subprocess.run([*command, target], cwd=ROOT, stdout=subprocess.PIPE)
    try:
        rows = json.loads(result.stdout).get("Results") or []
    except (json.JSONDecodeError, AttributeError):
        print(f"{target}: Trivy returned no usable report", file=sys.stderr)
        return False

    count = sum(len(row.get("Packages") or []) for row in rows
                if row.get("Class" if image else "Type") == inventory)
    print(f"{target}: {count} {inventory} packages scanned")
    if not count:
        print(f"{target}: missing {inventory} inventory, refusing to publish", file=sys.stderr)

    passed = bool(count) and result.returncode == 0
    for row in rows:
        for finding in row.get("Vulnerabilities") or []:
            passed = False
            print(f"{target}: {finding['Severity']} {finding['VulnerabilityID']} "
                  f"{finding['PkgName']} {finding['InstalledVersion']} -> {finding.get('FixedVersion')}")
        for secret in row.get("Secrets") or []:
            passed = False
            # Do not print secret values or offending source lines.
            print(f"{target}: {secret['RuleID']} in {row['Target']}:{secret['StartLine']}")
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=TARGETS)
    stage = parser.parse_args().stage
    # Collect both reports even if the first service fails.
    results = [scan(target, inventory) for target, inventory in TARGETS[stage]]
    sys.exit(0 if all(results) else 1)
