"""Admit the reviewed local photographs and publish their individual credits."""
from hashlib import sha256
from html import escape
import json
from pathlib import Path


ROOT = Path(__file__).with_name("portraits")
LICENSES = {
    "CC BY 2.0": "https://creativecommons.org/licenses/by/2.0/",
    "CC BY 3.0": "https://creativecommons.org/licenses/by/3.0/",
    "CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/",
    "CC BY-SA 2.0": "https://creativecommons.org/licenses/by-sa/2.0/",
    "CC BY-SA 2.5": "https://creativecommons.org/licenses/by-sa/2.5/",
    "CC BY-SA 3.0": "https://creativecommons.org/licenses/by-sa/3.0/",
    "CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
    "CC0 1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "Public domain": "https://creativecommons.org/publicdomain/mark/1.0/",
}


def load(people):
    roster = {person["id"]: person["name"] for person in people}
    manifest = json.loads((ROOT / "manifest.json").read_bytes())
    if manifest["ranked_players"] != len(roster):
        raise ValueError("Portrait manifest covers a different Rankings roster")
    result = {}
    for item in manifest["photographs"]:
        gsis = item["gsis_id"]
        file = ROOT / f"{gsis}.webp"
        if (gsis in result or roster.get(gsis) != item["player"] or item["file"] != file.name
                or LICENSES.get(item["license"]) != item["license_url"]
                or not item["source"].startswith("https://commons.wikimedia.org/wiki/File:")
                or not item["identity"]["wikidata"].startswith("https://www.wikidata.org/wiki/Q")
                or not item["photographer"].strip()
                or sha256(file.read_bytes()).hexdigest() != item["sha256"]):
            raise ValueError(f"Unreviewed or mismatched historical portrait: {gsis}")
        result[gsis] = item
    return result


def package(destination, portraits):
    assets = destination / "portraits"
    assets.mkdir()
    for item in portraits.values():
        name = item["file"]
        (assets / name).write_bytes((ROOT / name).read_bytes())
    (assets / "manifest.json").write_bytes((ROOT / "manifest.json").read_bytes())


def credits(portraits, count):
    rows = []
    for item in sorted(portraits.values(), key=lambda row: row["player"]):
        rows.append(
            f'<tr><td>{escape(item["player"])}</td><td>{escape(item["photographer"])}</td>'
            f'<td><a href="{escape(item["source"], quote=True)}">Original file and credit</a></td>'
            f'<td><a href="{escape(item["license_url"], quote=True)}">{escape(item["license"])}</a></td>'
            f'<td>{escape(item["changes"])}</td></tr>'
        )
    return (f'<p class="lead">{len(portraits)} of {count} ranked players have individually reviewed photographs. '
            'Other players use the dashboard’s neutral placeholder. Photographs may come from different seasons.</p>'
            '<p>Photographs retain the license shown below, including share-alike terms where applicable. '
            'Images illustrate player identity and imply no endorsement. '
            'The project’s MIT license covers its code. <a href="portraits/manifest.json">Download the image attribution manifest</a>.</p>'
            '<div class="table"><table><thead><tr><th>Player</th><th>Photographer</th><th>Source</th>'
            '<th>License</th><th>Changes</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table></div>')
