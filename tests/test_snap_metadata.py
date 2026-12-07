import json
from xml.etree import ElementTree as ET

from scripts.snap_metadata import metadata, write_metadata


def test_snap_metadata_follows_source_and_escapes_xml(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        """[project]
version = "9.8.7"
description = "CPU & RAM <monitor>"
license = "MIT"
dependencies = ["psutil>=7", "wmi; platform_system == 'Windows'"]
[project.urls]
Repository = "https://example.com/source"
""",
        encoding="utf-8",
    )
    values = metadata(tmp_path)
    output = tmp_path / "generated"
    write_metadata(output, values)
    xml = ET.parse(output / "glint.metainfo.xml")
    assert xml.findtext("summary") == "CPU & RAM <monitor>"
    assert xml.findtext("description/p") == values["description"]
    assert xml.findtext("project_license") == "MIT"
    assert xml.findtext("url[@type='vcs-browser']") == "https://example.com/source"
    resolved = json.loads((output / "resolved-metadata.json").read_text())
    assert resolved["version"] == "9.8.7"
    assert resolved["dependencies"] == values["dependencies"]
