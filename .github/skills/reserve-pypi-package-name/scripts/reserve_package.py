"""Validate the live reservation pipeline; queue only with an explicit --queue."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import PurePosixPath
import re
import shlex
import shutil
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import yaml


ADO_URL = "https://dev.azure.com/azure-sdk/internal/_apis"
ADO_RESOURCE = "499b84ac-1321-427f-aa17-267ca6975798"
PIPELINE_ID = 8013
REPOSITORY = "Azure/azure-sdk-for-python"
DEFINITION_PATH = f"build/definitions/{PIPELINE_ID}?api-version=7.1"


class ContractError(ValueError):
    pass


def normalize_name(name):
    name = name.lower().replace("_", "-")
    if name == "auto" or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ContractError("Provide one hyphen-separated package name; 'auto' is not allowed.")
    return name


def load_yaml(text):
    try:
        result = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ContractError("The pipeline returned invalid or unsupported YAML.") from error
    if not isinstance(result, dict):
        raise ContractError("Expected a YAML mapping.")
    return result


def validate_definition(definition):
    repository = definition.get("repository", {})
    process = definition.get("process", {})
    if (
        definition.get("id") != PIPELINE_ID
        or repository.get("type") != "GitHub"
        or repository.get("id", "").lower() != REPOSITORY.lower()
        or process.get("type") != 2
        or not isinstance(definition.get("revision"), int)
    ):
        raise ContractError("The pipeline identity or repository changed; review its definition.")
    branch = repository.get("defaultBranch", "")
    path = process.get("yamlFilename", "").lstrip("/")
    if (
        not branch.startswith("refs/heads/")
        or not path
        or "\\" in path
        or ".." in PurePosixPath(path).parts
    ):
        raise ContractError("The pipeline source branch or YAML path is unsupported.")
    return branch, path


def validate_parameters(document):
    parameters = document.get("parameters")
    if (
        not isinstance(parameters, list)
        or len(parameters) != 1
        or not isinstance(parameters[0], dict)
        or parameters[0].get("name") != "NameForReservation"
        or parameters[0].get("type") != "string"
    ):
        raise ContractError("The pipeline parameter contract changed; review it before queuing.")


def script_steps(value):
    if isinstance(value, dict):
        steps = value.get("steps", [])
        if isinstance(steps, list):
            for step in steps:
                if not isinstance(step, dict):
                    continue
                for key in ("pwsh", "powershell", "script"):
                    if isinstance(step.get(key), str):
                        yield step[key]
                if step.get("task", "").startswith(("PowerShell@", "CmdLine@")):
                    script = step.get("inputs", {}).get("script")
                    if isinstance(script, str):
                        yield script
        for child in value.values():
            yield from script_steps(child)
    elif isinstance(value, list):
        for child in value:
            yield from script_steps(child)


def reservation_version(document, package_name):
    commands = []
    for script in script_steps(document):
        script = re.sub(r"`\r?\n[ \t]*", " ", script)
        commands.extend(
            re.findall(r"(?m)^[ \t]*generate_namereserve_package[ \t]+([^\r\n]+)", script)
        )
    if len(commands) != 1:
        raise ContractError("Expected exactly one reservation build command in the expanded YAML.")
    try:
        arguments = shlex.split(commands[0])
    except ValueError as error:
        raise ContractError("Cannot parse the reservation build command.") from error
    if (
        len(arguments) != 5
        or arguments[0] != "--package_version"
        or arguments[2] != "--output_dir"
        or arguments[4] != package_name
        or not re.fullmatch(
            r"\d+(?:\.\d+)+(?:a\d+|b\d+|rc\d+)?(?:\.post\d+)?(?:\.dev\d+)?",
            arguments[1],
        )
    ):
        raise ContractError("The reservation build command changed or its version is not literal.")
    return arguments[1]


class Client:
    def __init__(self):
        self._token = None

    @staticmethod
    def command(arguments):
        executable = shutil.which(arguments[0])
        if not executable:
            raise ContractError(f"Required command not found: {arguments[0]}")
        result = subprocess.run(
            [executable, *arguments[1:]], capture_output=True, text=True, timeout=120
        )
        if result.returncode:
            raise ContractError(
                f"{arguments[0]} failed. Check its installation, authentication, and access."
            )
        return result.stdout

    def github(self, path, raw=False):
        arguments = ["gh", "api", f"repos/{REPOSITORY}/{path}"]
        if raw:
            arguments += ["-H", "Accept: application/vnd.github.raw+json"]
        result = self.command(arguments)
        return result if raw else json.loads(result)

    def ado(self, method, path, body=None):
        if self._token is None:
            self._token = self.command(
                [
                    "az", "account", "get-access-token", "--resource", ADO_RESOURCE,
                    "--query", "accessToken", "-o", "tsv",
                ]
            ).strip()
            if not self._token:
                raise ContractError("Azure CLI did not return an Azure DevOps access token.")
        request = Request(
            f"{ADO_URL}/{path}",
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
        )
        with urlopen(request, timeout=120) as response:
            return json.load(response)

    @staticmethod
    def pypi_exists(name):
        try:
            with urlopen(f"https://pypi.org/pypi/{name}/json", timeout=30):
                return True
        except HTTPError as error:
            if error.code == 404:
                return False
            raise


def reserve(client, package_name, queue=False):
    name = normalize_name(package_name)
    report = {"package_name": name, "pypi_url": f"https://pypi.org/project/{name}/"}
    if client.pypi_exists(name):
        return {**report, "status": "already_exists"}

    definition = client.ado("GET", DEFINITION_PATH)
    branch, path = validate_definition(definition)
    revision = client.github(f"commits/{quote(branch, safe='')}").get("sha", "")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ContractError("Could not resolve the pipeline source to a commit.")
    source = client.github(f"contents/{quote(path, safe='/')}?ref={revision}", raw=True)
    validate_parameters(load_yaml(source))
    payload = {
        "previewRun": True,
        "resources": {"repositories": {"self": {"refName": branch, "version": revision}}},
        "templateParameters": {"NameForReservation": name},
    }
    runs_path = (
        f"pipelines/{PIPELINE_ID}/runs"
        f"?pipelineVersion={definition['revision']}&api-version=7.1"
    )
    preview = client.ado("POST", runs_path, payload)
    expanded = preview.get("finalYaml")
    if not isinstance(expanded, str):
        raise ContractError("Azure DevOps did not return expanded YAML; no run was queued.")
    version = reservation_version(load_yaml(expanded), name)
    report.update(
        status="validated",
        pipeline_id=PIPELINE_ID,
        pipeline_revision=definition["revision"],
        source_branch=branch,
        source_revision=revision,
        source_url=f"https://github.com/{REPOSITORY}/blob/{revision}/{path}",
        template_parameters=payload["templateParameters"],
        package_version=version,
        checked_at_utc=datetime.now(timezone.utc).isoformat(),
    )
    if queue:
        if client.ado("GET", DEFINITION_PATH).get("revision") != definition["revision"]:
            raise ContractError("The pipeline definition changed during preflight. Run it again.")
        if client.pypi_exists(name):
            return {**report, "status": "already_exists"}
        result = client.ado("POST", runs_path, {**payload, "previewRun": False})
        build_id = result.get("id")
        if not isinstance(build_id, int) or build_id <= 0:
            raise ContractError("Queue response has no build ID. Check Azure DevOps before retrying.")
        report.update(
            status="queued",
            build_id=build_id,
            build_url=(
                "https://dev.azure.com/azure-sdk/internal/"
                f"_build/results?buildId={build_id}&view=results"
            ),
        )
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-name", required=True)
    parser.add_argument("--queue", action="store_true", help="Queue after a fresh preflight.")
    arguments = parser.parse_args(argv)
    try:
        report = reserve(Client(), arguments.package_name, queue=arguments.queue)
    except (ContractError, OSError, URLError, subprocess.SubprocessError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        if arguments.queue:
            print("Check Azure DevOps and PyPI before retrying --queue.", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
