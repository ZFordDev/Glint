"""Resolve Snap metadata from the source tree, without importing the application."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]


def metadata(root: Path = ROOT) -> dict:
    with (root / "pyproject.toml").open("rb") as source:
        project = tomllib.load(source)["project"]
    license_value = project["license"]
    return {
        "version": project["version"],
        "summary": project["description"],
        "description": project["description"],
        "license": license_value["text"] if isinstance(license_value, dict) else license_value,
        "repository": project["urls"]["Repository"],
        "dependencies": project["dependencies"],
    }


def write_metadata(output: Path, values: dict) -> None:
    output.mkdir(parents=True, exist_ok=True)
    component = ET.Element("component", type="desktop-application")
    for key, value in (
        ("id", "dev.zford.Glint"),
        ("name", "Glint"),
        ("metadata_license", "MIT"),
        ("project_license", values["license"]),
        ("summary", values["summary"]),
    ):
        ET.SubElement(component, key).text = value
    ET.SubElement(ET.SubElement(component, "description"), "p").text = values["description"]
    ET.SubElement(component, "url", type="homepage").text = values["repository"]
    ET.SubElement(component, "url", type="vcs-browser").text = values["repository"]
    ET.indent(component)
    ET.ElementTree(component).write(output / "glint.metainfo.xml", encoding="utf-8", xml_declaration=True)
    (output / "resolved-metadata.json").write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--craftctl", action="store_true", help="Set Snapcraft's adopted version")
    args = parser.parse_args()
    values = metadata()
    write_metadata(args.output, values)
    if args.craftctl:
        subprocess.run(["craftctl", "set", f"version={values['version']}"], check=True)


if __name__ == "__main__":
    main()
