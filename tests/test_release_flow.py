"""Releases (2026-11-13): merging a version bump publishes the release and puts it on PyPI by itself.
These check the pieces fit together; the workflows themselves only run on GitHub. No key, no network."""
import importlib.util
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
WF = KIT / ".github" / "workflows"
spec = importlib.util.spec_from_file_location("release_lead", KIT / ".github" / "release_lead.py")
release_lead = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_lead)

LOG = """# Changelog

## Unreleased

- Something new.

## 1.0.9 (2026-11-20)

Thanks to @someone for the new skill.
It now has two lines.

- A change.

## 1.0.8 (2026-11-13)

- Only a list here.
"""


def test_the_lead_is_the_first_paragraph_of_that_versions_section():
    assert release_lead.lead(LOG, "1.0.9") == "Thanks to @someone for the new skill.\nIt now has two lines."


def test_no_lead_when_the_section_opens_with_a_list_or_is_missing():
    assert release_lead.lead(LOG, "1.0.8") == ""
    assert release_lead.lead(LOG, "2.0.0") == ""
    assert release_lead.lead(LOG, "1.0") == ""  # 1.0 is not 1.0.8 or 1.0.9


def test_a_new_version_publishes_the_draft_and_starts_pypi_on_its_tag():
    flow = (WF / "release-drafter.yml").read_text(encoding="utf-8")
    assert "publish: ${{ steps.new.outputs.release }}" in flow
    assert "header: ${{ steps.new.outputs.lead }}" in flow
    assert 'grep -q "HTTP 404"' in flow  # only "not found" means new; other errors stop
    assert 'gh workflow run publish.yml --repo "$GITHUB_REPOSITORY" --ref "v${{ needs.draft.outputs.version }}"' in flow


def test_publish_can_be_started_by_name_but_only_on_a_matching_tag():
    pub = (WF / "publish.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in pub and "types: [published]" in pub
    assert '[ "$GITHUB_REF_TYPE" != "tag" ] || [ "$version" != "$tag" ]' in pub
    assert "name: pypi" in pub and "id-token: write" in pub  # Trusted Publishing unchanged


def test_the_draft_has_no_write_this_before_publishing_placeholder():
    assert "before publishing" not in (KIT / ".github" / "release-drafter.yml").read_text(encoding="utf-8")


def test_the_mcp_registry_listing_matches_the_package():
    # The official MCP Registry checks PyPI's README for this exact marker, and server.json must name the version
    # being released, or the listing step after PyPI fails (2026-12-01).
    import json
    import re
    server = json.loads((KIT / "server.json").read_text(encoding="utf-8"))
    version = re.search(r'^version = "(.+)"$', (KIT / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]
    assert server["name"] == "io.github.connabyss/bite"
    assert server["version"] == version and server["packages"][0]["version"] == version
    assert server["packages"][0]["identifier"] == "bite-check"
    assert len(server["description"]) <= 100  # the registry refuses longer
    assert "<!-- mcp-name: io.github.connabyss/bite -->" in (KIT / "README.md").read_text(encoding="utf-8")


def test_the_agent_directory_files_match_the_release():
    # Plugin directories (github/awesome-copilot's external-plugin form, the Grok Build directory) read plugin.json,
    # mcp.json and .mcp.json straight from the repo (12-13), so a release that forgets plugin.json shows an old version.
    import json
    import re
    version = re.search(r'^version = "(.+)"$', (KIT / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]
    plugin = json.loads((KIT / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["name"] == "bite-check" and plugin["version"] == version and plugin["license"] == "MIT"
    for name in ("mcp.json", ".mcp.json"):
        server = json.loads((KIT / name).read_text(encoding="utf-8"))["mcpServers"]["bite"]
        assert [server["command"], *server["args"]] == ["uvx", "bite-check", "mcp"], name  # same as server.json


def test_the_codex_listing_finds_its_interface_and_icon():
    # hashgraph-online/awesome-codex-plugins (12-15) refused Bite: its bundle validator found no "interface" object.
    # A portable plugin.json carries it under extensions["com.openai"].interface, and the catalog requires
    # displayName, shortDescription and a composerIcon that is a plugin-relative SVG/PNG under 50 KB with no raster.
    import json
    plugin = json.loads((KIT / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["$schema"] == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
    interface = plugin["extensions"]["com.openai"]["interface"]
    for field in ("displayName", "shortDescription", "composerIcon"):
        assert isinstance(interface[field], str) and interface[field].strip(), field
    icon = interface["composerIcon"]
    assert icon.startswith("./") and ".." not in icon and "\\" not in icon
    path = KIT / icon[2:]
    assert path.is_file() and path.suffix in (".svg", ".png")
    data = path.read_bytes()
    assert len(data) <= 50 * 1024
    assert b"data:image/" not in data and b"TODO" not in data and b"PLACEHOLDER" not in data


def test_the_registry_step_runs_only_after_pypi_and_checks_versions_first():
    pub = (WF / "publish.yml").read_text(encoding="utf-8")
    assert "mcp-registry:\n    needs: publish" in pub
    assert "login github-oidc" in pub and "cosign verify-blob" in pub
    assert "server.json says" in pub  # the build job stops a release whose server.json wasn't bumped


def test_the_draft_between_releases_is_not_named_after_the_release_already_out():
    # 12-09 audit: after 1.0.13 shipped, the next draft was also called "v1.0.13", right next to the real one
    wf = (WF / "release-drafter.yml").read_text(encoding="utf-8")
    name = next(line.strip() for line in wf.splitlines() if line.strip().startswith("name: ${{"))
    assert "format('v{0}', steps.v.outputs.version)" in name  # a new release is still named v<version>
    assert "steps.new.outputs.release == 'true'" in name
    assert "Next release (after v{0})" in name  # the draft in between says what it is


def test_no_bot_is_thanked_in_the_release_notes():
    # v1.0.14 (2026-12-15) thanked @connabyss-bots[bot]: its robot pull requests counted as a contributor's.
    # Every bot account our own code names must be left out of the "Thank you" line, in both spellings.
    import re
    cfg = (KIT / ".github" / "release-drafter.yml").read_text(encoding="utf-8")
    block = cfg.split("exclude-contributors:", 1)[1].split("\n\n", 1)[0]
    excluded = {line.strip()[2:].strip() for line in block.splitlines() if line.strip().startswith("- ")}
    named = set()
    for folder in (KIT / ".github", KIT / "bot"):
        for f in folder.rglob("*"):
            if f.suffix in {".py", ".yml", ".yaml", ".json"} and f.is_file():
                named |= set(re.findall(r"\b([a-z0-9][a-z0-9-]+)\[bot\]", f.read_text(encoding="utf-8")))
    assert {"connabyss-bots", "night-clerk-bite", "github-actions", "dependabot"} <= named
    missing = sorted(n for n in named if n not in excluded or f"{n}[bot]" not in excluded)
    assert not missing, f"bots that would be thanked in the release notes: {missing}"
