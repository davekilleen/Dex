"""The web artifacts skill can bundle the project it creates.

Intent: Parcel stopped on the newest ``@lezer/lr`` and on the icon line in the
current Vite template, so a person asking for an artifact got none.

The stand-in ``pnpm`` keeps these tests off the network. It writes the files
``pnpm create vite`` writes today and records how the scripts call it.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from core.tests.support.stand_in_program import write_python_stand_in

SCRIPTS = Path(__file__).resolve().parents[2] / ".claude/skills/anthropic-web-artifacts-builder/scripts"

# Copied from create-vite's react-ts template, December 2026.
VITE_INDEX = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>demo</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
"""

PNPM = f"""import json, os, pathlib, sys
with open(os.environ["PNPM_CALLS"], "a", encoding="utf-8") as calls:
    calls.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:3] == ["create", "vite"]:
    project = pathlib.Path(sys.argv[3])
    (project / "src").mkdir(parents=True)
    (project / "index.html").write_text({VITE_INDEX!r}, encoding="utf-8")
    for name in ("tsconfig.json", "tsconfig.app.json"):
        (project / name).write_text("{{}}", encoding="utf-8")
if sys.argv[1] == "--version":
    print(os.environ["PNPM_VERSION"])
if sys.argv[1:3] == ["config", "get"]:
    print(os.environ["PNPM_WORKSPACE_OVERRIDES"])
"""

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the skill's scripts need a POSIX shell")


def _run(script: str, *arguments: str, cwd: Path, version: str = "9.15.0", overrides: str = "") -> list[list[str]]:
    tools = cwd / "tools"
    tools.mkdir()
    write_python_stand_in(tools / "pnpm", PNPM)
    calls = cwd / "calls.jsonl"
    subprocess.run(
        ["bash", str(SCRIPTS / script), *arguments],
        cwd=cwd,
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "PNPM_CALLS": str(calls),
            "PNPM_VERSION": version,
            "PNPM_WORKSPACE_OVERRIDES": overrides,
        },
        check=True,
        capture_output=True,
        text=True,
    )
    return [json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines()]


def test_new_artifact_project_has_no_icon_line_to_stop_the_bundle(tmp_path: Path) -> None:
    _run("init-artifact.sh", "pricing", cwd=tmp_path)

    page = (tmp_path / "pricing/index.html").read_text(encoding="utf-8")
    assert "favicon" not in page
    assert '<script type="module" src="/src/main.tsx"></script>' in page
    assert "<title>pricing</title>" in page


PARSER = {"@mischnic/json-sourcemap>@lezer/lr": "1.4.2"}
OWN = {"json5": "2.2.2"}
OWN_HOOK = "module.exports = { hooks: { readPackage: (pkg) => pkg } };\n"


@pytest.mark.parametrize(
    ("version", "in_package", "in_workspace", "package_after", "workspace_after"),
    [
        # What `pnpm config get --json overrides` prints with none set: 10 and 11 a blank line, 12 null.
        pytest.param("9.15.0", None, "", PARSER, None, id="pnpm-9"),
        pytest.param("9.15.0", OWN, "", OWN | PARSER, None, id="pnpm-9-own-override"),
        pytest.param("10.34.10", None, "", PARSER, None, id="pnpm-10"),
        pytest.param("10.34.10", OWN, "", OWN | PARSER, None, id="pnpm-10-own-override"),
        pytest.param("10.34.10", None, json.dumps(OWN), None, OWN | PARSER, id="pnpm-10-own-workspace-override"),
        pytest.param("11.29.1", None, "", None, PARSER, id="pnpm-11"),
        pytest.param("12.31.0", None, "null", None, PARSER, id="pnpm-12"),
        pytest.param("12.31.0", None, json.dumps(OWN), None, OWN | PARSER, id="pnpm-12-own-workspace-override"),
        pytest.param(
            "12.31.0",
            None,
            json.dumps({"rules": OWN, "unused": "ignore"}),
            None,
            {"rules": OWN | PARSER, "unused": "ignore"},
            id="pnpm-12-own-grouped-overrides",
        ),
    ],
)
def test_bundle_gives_only_parcel_the_parser_version_it_can_read(
    tmp_path: Path,
    version: str,
    in_package: dict | None,
    in_workspace: str,
    package_after: dict | None,
    workspace_after: dict | None,
) -> None:
    package = {"type": "module"} | ({"pnpm": {"overrides": in_package}} if in_package else {})
    (tmp_path / "package.json").write_text(json.dumps(package), encoding="utf-8")
    (tmp_path / "index.html").write_text(VITE_INDEX, encoding="utf-8")
    (tmp_path / ".pnpmfile.cjs").write_text(OWN_HOOK, encoding="utf-8")

    calls = _run("bundle-artifact.sh", cwd=tmp_path, version=version, overrides=in_workspace)

    install = next(index for index, call in enumerate(calls) if call[0] == "add")
    assert "parcel" in calls[install]
    written = [call for call in calls[:install] if call[:2] == ["config", "set"]]
    assert [call[2:-1] for call in written] == ([["--location=project", "--json", "overrides"]] if workspace_after else [])
    assert [json.loads(call[-1]) for call in written] == ([workspace_after] if workspace_after else [])
    after = json.loads((tmp_path / "package.json").read_text(encoding="utf-8"))
    assert after.get("pnpm", {}).get("overrides") == package_after
    assert (tmp_path / ".pnpmfile.cjs").read_text(encoding="utf-8") == OWN_HOOK


EARLIER_PARCELRC = """{
  "extends": "@parcel/config-default",
  "resolvers": ["parcel-resolver-tspaths", "..."]
}
"""
OWN_PARCELRC = '{ "extends": "@parcel/config-default" }\n'


# Intent: the finished page showed every imported picture as broken.
@pytest.mark.parametrize("existing", [None, EARLIER_PARCELRC], ids=["new-project", "config-from-an-earlier-version"])
def test_bundle_installs_and_configures_what_puts_images_in_the_page(tmp_path: Path, existing: str | None) -> None:
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "index.html").write_text(VITE_INDEX, encoding="utf-8")
    if existing:
        (tmp_path / ".parcelrc").write_text(existing, encoding="utf-8")

    calls = _run("bundle-artifact.sh", cwd=tmp_path)

    config = json.loads((tmp_path / ".parcelrc").read_text(encoding="utf-8"))
    images = "*.{png,jpg,jpeg,webp,gif,avif,svg}"
    assert config["transformers"][images] == ["...", "@parcel/transformer-inline-string"]
    assert config["optimizers"][images] == ["...", "@parcel/optimizer-data-url"]
    # pnpm hides packages the project did not add itself, so Parcel cannot load any other.
    installed = next(call for call in calls if call[0] == "add")
    pipelines = [config["resolvers"], *config["transformers"].values(), *config["optimizers"].values()]
    assert {plugin for pipeline in pipelines for plugin in pipeline} - {"..."} <= set(installed)


def test_bundle_keeps_a_parcel_config_the_project_wrote(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "index.html").write_text(VITE_INDEX, encoding="utf-8")
    (tmp_path / ".parcelrc").write_text(OWN_PARCELRC, encoding="utf-8")

    _run("bundle-artifact.sh", cwd=tmp_path)

    assert (tmp_path / ".parcelrc").read_text(encoding="utf-8") == OWN_PARCELRC
