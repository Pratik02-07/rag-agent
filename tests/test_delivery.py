"""Offline delivery checks. No image pushes, container starts or calls to AWS."""

import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from scripts import deploy_ec2, scan

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
TAG = f"release-{SHA}-123-1"
INSTANCE = "i-0123456789abcdef0"


def response(data, code=0, error=""):
    return subprocess.CompletedProcess([], code, json.dumps(data), error)


class ScanTests(unittest.TestCase):
    @patch("scripts.scan.subprocess.run")
    def test_dependency_scans_require_correct_package_inventory(self, run):
        for target, kind in scan.TARGETS["dependencies"]:
            with self.subTest(target=target):
                run.return_value = response({"Results": [{"Type": kind, "Packages": [{}]}]})
                self.assertTrue(scan.scan(target, kind))
                args = run.call_args.args[0]
                self.assertEqual(args[:2], ["trivy", "fs"])
                self.assertEqual(args[-1], target)
                for rows in ([], [{"Type": kind}], [{"Type": "wrong", "Packages": [{}]}]):
                    run.return_value = response({"Results": rows})
                    self.assertFalse(scan.scan(target, kind))

    @patch("scripts.scan.subprocess.run")
    def test_image_scan_cannot_fall_back_to_a_remote_image(self, run):
        for target, kind in scan.TARGETS["images"]:
            inventory = {"Results": [{"Class": "os-pkgs", "Packages": [{}]}]}
            run.return_value = response(inventory)
            self.assertTrue(scan.scan(target, kind))
            args = run.call_args.args[0]
            self.assertEqual(args[:2], ["trivy", "image"])
            self.assertEqual(args[args.index("--image-src") + 1], "docker")
            self.assertEqual(args[-1], target)
            run.return_value = response(inventory, code=1)
            self.assertFalse(scan.scan(target, kind))
            run.return_value = response({})
            self.assertFalse(scan.scan(target, kind))

    @patch("scripts.scan.subprocess.run")
    def test_finding_blocks_even_if_scanner_returns_zero(self, run):
        run.return_value = response({"Results": [{
            "Type": "pip", "Packages": [{}],
            "Vulnerabilities": [{"Severity": "HIGH", "VulnerabilityID": "test",
                                 "PkgName": "example", "InstalledVersion": "1.0"}],
        }]})
        self.assertFalse(scan.scan("be-rag", "pip"))


class SsmTests(unittest.TestCase):
    @patch("scripts.deploy_ec2.ssm")
    def test_invalid_release_never_sends_a_command(self, ssm):
        for tag in ("latest", f"release-{'b' * 40}-123-1", TAG + " invalid"):
            with self.assertRaises(ValueError):
                deploy_ec2.deploy(INSTANCE, tag, SHA)
        with self.assertRaises(ValueError):
            deploy_ec2.deploy("", TAG, SHA)
        ssm.assert_not_called()

    @patch("scripts.deploy_ec2.time.sleep")
    @patch("scripts.deploy_ec2.ssm")
    def test_waits_for_success_and_sends_checked_files(self, ssm, sleep):
        ssm.side_effect = [
            response({"Command": {"CommandId": "example"}}),
            response({}, 1, "InvocationDoesNotExist"),
            response({"Status": "InProgress"}),
            response({"Status": "Success", "ResponseCode": 0}),
        ]
        deploy_ec2.deploy(INSTANCE, TAG, SHA)
        self.assertEqual(sleep.call_count, 2)
        sent = ssm.call_args_list[0].args
        self.assertEqual(sent[:3], ("send-command", "--instance-ids", INSTANCE))
        commands = json.loads(sent[-1])["commands"]
        self.assertIn("set -eu", commands)
        self.assertTrue(any(line.startswith("flock -n 9 ") for line in commands))
        for name in deploy_ec2.RELEASE_FILES:
            self.assertTrue(any(f"/{SHA}/{name}" in line for line in commands))
            verify = next(i for i, line in enumerate(commands) if f"{name}.tmp' | sha256sum --check" in line)
            self.assertLess(verify, commands.index(f"mv -f {name}.tmp {name}"))
        self.assertEqual(commands[-1], f"IMAGE_TAG={TAG} bash ./rag_deploy.sh --release")

    @patch("scripts.deploy_ec2.ssm")
    def test_remote_failures_reach_the_runner(self, ssm):
        for status in ("Failed", "TimedOut", "Cancelled", "Success"):
            ssm.side_effect = [response({"Command": {"CommandId": "example"}}),
                               response({"Status": status, "ResponseCode": 1})]
            with self.assertRaises(RuntimeError):
                deploy_ec2.deploy(INSTANCE, TAG, SHA)

    @patch("scripts.deploy_ec2.ssm")
    def test_failed_release_reports_recovery_without_logging_remote_output(self, ssm):
        for marker, expected in [
            ("ROLLBACK_SUCCEEDED", "Previous release restored and verified"),
            ("ROLLBACK_FAILED", "Rollback failed"),
            ("ROLLBACK_UNAVAILABLE", "No earlier healthy release"),
        ]:
            with self.subTest(marker=marker):
                ssm.side_effect = [
                    response({"Command": {"CommandId": "example"}}),
                    response({"Status": "Failed", "ResponseCode": 1,
                              "StandardErrorContent": f"private log\n{marker} details\n"}),
                ]
                with self.assertRaisesRegex(RuntimeError, expected) as error:
                    deploy_ec2.deploy(INSTANCE, TAG, SHA)
                self.assertNotIn("private log", str(error.exception))


class ComposeTests(unittest.TestCase):
    def test_compose_rules(self):
        for production in (False, True):
            args = ["docker", "compose", "-f", "docker-compose.yml"]
            if production:
                args.extend(["-f", "docker-compose.prod.yml"])
            config = subprocess.check_output(
                [*args, "config", "--format", "json"], cwd=ROOT,
                env={**os.environ, "IMAGE_TAG": TAG, "REGISTRY": "docker.io/pratik0207"},
            )
            services = json.loads(config)["services"]
            self.assertFalse(services["ollama"].get("ports"))
            for name, port in (("frontend", 3000), ("backend", 5000)):
                service = services[name]
                self.assertEqual([(p["host_ip"], int(p["published"]), p["target"])
                                  for p in service["ports"]], [("127.0.0.1", port, port)])
                if production:
                    self.assertNotIn("build", service)
                    self.assertEqual(service["image"], f"docker.io/pratik0207/rag-{name}:{TAG}")
                else:
                    self.assertIn("build", service)


if __name__ == "__main__":
    unittest.main()
