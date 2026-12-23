import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from reserve_package import Client, ContractError, main, reserve


NAME = "azure-mgmt-example"
SHA = "a" * 40
ROOT_YAML = """parameters:
  - name: NameForReservation
    type: string
    default: auto
"""


def expanded_yaml(version="0.0.0b1", package=NAME):
    return yaml.safe_dump({
        "stages": [{
            "jobs": [{
                "steps": [{
                    "task": "PowerShell@2",
                    "inputs": {
                        "script": (
                            "generate_namereserve_package `\r\n"
                            f'  --package_version "{version}" `\r\n'
                            '  --output_dir "$(Build.ArtifactStagingDirectory)" `\r\n'
                            f'  "{package}"\r\n'
                        ),
                    },
                }],
            }],
        }],
    })


class FakeClient:
    def __init__(self):
        self.definition = {
            "id": 8013,
            "revision": 6,
            "repository": {
                "id": "Azure/azure-sdk-for-python",
                "type": "GitHub",
                "defaultBranch": "refs/heads/main",
            },
            "process": {"type": 2, "yamlFilename": "eng/reserve.yml"},
        }
        self.source = ROOT_YAML
        self.expanded = expanded_yaml()
        self.exists = False
        self.pypi_checks = 0
        self.requests = []
        self.github_requests = []
        self.definition_changed = False

    def pypi_exists(self, name):
        self.pypi_checks += 1
        return self.exists

    def github(self, path, raw=False):
        self.github_requests.append((path, raw))
        return self.source if raw else {"sha": SHA}

    def ado(self, method, path, body=None):
        self.requests.append((method, path, copy.deepcopy(body)))
        if method == "GET":
            result = copy.deepcopy(self.definition)
            if self.definition_changed and len(self.requests) > 1:
                result["revision"] += 1
            return result
        if body["previewRun"]:
            return {"finalYaml": self.expanded, "id": -1}
        return {"id": 123}

    def queued_requests(self):
        return [
            body for method, _, body in self.requests
            if method == "POST" and body.get("previewRun") is not True
        ]


class ReservationTests(unittest.TestCase):
    def test_preflight_expands_templates_without_queuing(self):
        client = FakeClient()
        result = reserve(client, NAME)
        self.assertEqual(result["status"], "validated")
        self.assertEqual(result["package_version"], "0.0.0b1")
        self.assertEqual(result["source_revision"], SHA)
        self.assertEqual(client.queued_requests(), [])
        method, path, body = client.requests[-1]
        self.assertEqual(method, "POST")
        self.assertIn("pipelineVersion=6", path)
        self.assertEqual(body["templateParameters"], {"NameForReservation": NAME})
        self.assertEqual(body["resources"]["repositories"]["self"]["version"], SHA)
        self.assertEqual(
            client.github_requests,
            [("commits/refs%2Fheads%2Fmain", False), (f"contents/eng/reserve.yml?ref={SHA}", True)],
        )

    def test_version_comes_from_expanded_build_not_documented_default(self):
        client = FakeClient()
        client.expanded = expanded_yaml(version="0.0.2b3")
        self.assertEqual(reserve(client, NAME)["package_version"], "0.0.2b3")

    def test_queue_reuses_validated_revision_and_only_name_parameter(self):
        client = FakeClient()
        result = reserve(client, NAME, queue=True)
        self.assertEqual(result["status"], "queued")
        self.assertEqual(result["build_id"], 123)
        preview = client.requests[1][2]
        queued = client.queued_requests()
        self.assertEqual(queued, [{**preview, "previewRun": False}])
        self.assertEqual(client.pypi_checks, 2)

    def test_existing_package_never_queues_or_previews(self):
        client = FakeClient()
        client.exists = True
        self.assertEqual(reserve(client, NAME, queue=True)["status"], "already_exists")
        self.assertEqual(client.requests, [])

    def test_package_appearing_during_preflight_is_not_queued(self):
        client = FakeClient()
        with patch.object(client, "pypi_exists", side_effect=[False, True]):
            self.assertEqual(reserve(client, NAME, queue=True)["status"], "already_exists")
        self.assertEqual(client.queued_requests(), [])

    def test_normalizes_underscores_and_case(self):
        client = FakeClient()
        result = reserve(client, "AZURE_MGMT_EXAMPLE")
        self.assertEqual(result["package_name"], NAME)

    def test_rejects_batch_sentinel_and_invalid_names_before_network(self):
        for name in ("auto", "", "-invalid", "invalid;command", "two names"):
            with self.subTest(name=name):
                client = FakeClient()
                with self.assertRaises(ContractError):
                    reserve(client, name, queue=True)
                self.assertEqual(client.requests, [])
                self.assertEqual(client.pypi_checks, 0)

    def test_parameter_drift_blocks_queue(self):
        for source in (
            ROOT_YAML + "  - name: VersionForReservation\n    type: string\n",
            ROOT_YAML.replace("NameForReservation", "NewParameterName"),
            ROOT_YAML.replace("type: string", "type: object"),
        ):
            with self.subTest(source=source):
                client = FakeClient()
                client.source = source
                with self.assertRaisesRegex(ContractError, "parameter contract changed"):
                    reserve(client, NAME, queue=True)
                self.assertEqual(client.queued_requests(), [])
                self.assertEqual(len(client.requests), 1)

    def test_unknown_repository_and_definition_type_block_queue(self):
        for field in ("repository", "process"):
            with self.subTest(field=field):
                client = FakeClient()
                client.definition[field]["type"] = "unknown"
                with self.assertRaises(ContractError):
                    reserve(client, NAME, queue=True)
                self.assertEqual(client.queued_requests(), [])

    def test_changed_definition_during_preflight_blocks_queue(self):
        client = FakeClient()
        client.definition_changed = True
        with self.assertRaisesRegex(ContractError, "changed during preflight"):
            reserve(client, NAME, queue=True)
        self.assertEqual(client.queued_requests(), [])

    def test_ambiguous_or_unresolved_build_behavior_blocks_queue(self):
        for expanded in (
            expanded_yaml(version="$(ReservationVersion)"),
            expanded_yaml(package="auto"),
            "stages: []",
            "invalid: [",
            yaml.safe_dump({"stages": yaml.safe_load(expanded_yaml())["stages"] * 2}),
        ):
            with self.subTest(expanded=expanded):
                client = FakeClient()
                client.expanded = expanded
                with self.assertRaises(ContractError):
                    reserve(client, NAME, queue=True)
                self.assertEqual(client.queued_requests(), [])

    def test_missing_preview_yaml_blocks_queue(self):
        client = FakeClient()
        original = client.ado

        def ado(method, path, body=None):
            if method == "POST":
                return {"id": -1}
            return original(method, path, body)

        with patch.object(client, "ado", side_effect=ado):
            with self.assertRaisesRegex(ContractError, "did not return expanded YAML"):
                reserve(client, NAME, queue=True)
        self.assertEqual(client.queued_requests(), [])

    def test_upstream_access_failure_never_falls_back_to_queue(self):
        client = FakeClient()
        with patch.object(client, "github", side_effect=OSError("network unavailable")):
            with self.assertRaises(OSError):
                reserve(client, NAME, queue=True)
        self.assertEqual(client.queued_requests(), [])

    def test_pypi_only_treats_404_as_available(self):
        for status in (401, 403, 429, 500):
            with self.subTest(status=status):
                error = HTTPError("https://pypi.org", status, "failure", {}, None)
                with patch("reserve_package.urlopen", side_effect=error):
                    with self.assertRaises(HTTPError):
                        Client.pypi_exists(NAME)
        error = HTTPError("https://pypi.org", 404, "missing", {}, None)
        with patch("reserve_package.urlopen", side_effect=error):
            self.assertFalse(Client.pypi_exists(NAME))

    def test_cli_is_read_only_by_default(self):
        with patch("reserve_package.Client") as client, patch("reserve_package.reserve") as run:
            run.return_value = {"status": "validated"}
            with patch("builtins.print"):
                self.assertEqual(main(["--package-name", NAME]), 0)
            run.assert_called_once_with(client.return_value, NAME, queue=False)


if __name__ == "__main__":
    unittest.main()
