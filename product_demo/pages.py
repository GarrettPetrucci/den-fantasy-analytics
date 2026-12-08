"""Package the published synthetic demo from a deliberately small asset list."""
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import re
from urllib.parse import urlsplit

REPOSITORY = "https://github.com/GarrettPetrucci/den-fantasy-analytics"
MINI_HQ = "https://github.com/GarrettPetrucci/mini-hq-python-orchestrator"
PROJECT = Path(__file__).resolve().parent.parent
POSITIONS = ("qb", "rb", "wr", "te", "flex")
ASSETS = (
    "afc-west.html", "afc-west-wednesday.png", "afc-west-saturday.png",
    "afc-west-wednesday-compact.png", "afc-west-saturday-compact.png",
    "charts/index.html", "charts/chart.css", "charts/chart.js",
    *(f"charts/{position}.{extension}" for position in POSITIONS for extension in ("html", "json")),
    "data/consensus/source_comparison.csv",
)
SUMMARY = "data/fixture-run.json"
ENGINEERING = (
    "engineering/index.html", "engineering/source-map.html", "engineering/style.css",
    *(f"engineering/assets/airflow-{view}.png" for view in ("dags", "graph", "tasks", "pool")),
)
SCREENSHOTS = ("product-rankings.png", "product-injuries.png")
PUBLIC_PATHS = {
    *ASSETS, *ENGINEERING, "index.html", SUMMARY,
    *(f"engineering/assets/{name}" for name in SCREENSHOTS),
}
PRIVATE_PATTERN = re.compile(
    r"(?i)(?:[a-z]:[/\\](?:users|documents)|/home/runner/|/mnt/[a-z]/|"
    r"\.codex_work|gh[pousr]_[a-z0-9]{30,}|github_pat_[a-z0-9_]{30,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|AKIA[A-Z0-9]{16})"
)


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        self.links.extend(value for name, value in attrs if name in {"href", "src"} and value)


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one hosted markup marker: {old}")
    return text.replace(old, new, 1)


def dashboard(source):
    content = (source / "den_fantasy.html").read_text(encoding="utf-8")
    content = replace_once(
        content, 'menu.append(el("strong", "Synthetic product walkthrough"));',
        'menu.append(el("strong", "Portfolio Demonstration — Synthetic Data"), '
        'el("span", "Static showcase using fictional players and reports."));',
    )
    content = replace_once(
        content, '["Publication verification", "data/fixture-run.json"],',
        f'["Synthetic build summary", "{SUMMARY}"],\n    ["Explore the engineering", "engineering/index.html"],'
        f'\n    ["GitHub repository", "{REPOSITORY}"],',
    )
    return replace_once(
        content, "</head>",
        "<style>body>header>.portfolio-links{grid-column:1/-1;min-width:0}"
        "body>header #edition{min-width:0;overflow-wrap:anywhere}</style></head>",
    ).encode("utf-8")


def validate_assets(assets):
    if set(assets) != PUBLIC_PATHS:
        raise ValueError("Public artifact file list differs from the allowlist")
    for path, data in assets.items():
        if path.endswith(".png"):
            if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError(f"Invalid image: {path}")
            continue
        content = data.decode("utf-8")
        if PRIVATE_PATTERN.search(content):
            raise ValueError(f"Private path or credential marker in {path}")
        if path.endswith(".html"):
            refs = References()
            refs.feed(content)
            for ref in refs.links:
                if ref.startswith(("#", "data:", f"{REPOSITORY}/blob/")) or ref in {REPOSITORY, MINI_HQ}:
                    continue
                parts = urlsplit(ref)
                if parts.scheme or parts.netloc or parts.path.startswith("/"):
                    raise ValueError(f"Unexpected external or root-relative URL in {path}: {ref}")
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), parts.path))
                if target not in PUBLIC_PATHS:
                    raise ValueError(f"Missing static asset from {path}: {ref}")


def package(source, destination):
    summary = json.loads((source / SUMMARY).read_bytes())
    if summary["synthetic"] is not True or summary["phases"] != ["wednesday", "saturday"]:
        raise ValueError("Expected both phases in a synthetic build")
    public_summary = {"synthetic": True, "phases": summary["phases"]}
    for key in ("source_files", "ranked_entries", "usage_rows", "defense_groups"):
        if type(summary[key]) is not int or summary[key] <= 0:
            raise ValueError(f"Invalid synthetic count: {key}")
        public_summary[key] = summary[key]
    assets = {path: (source / path).read_bytes() for path in ASSETS}
    assets.update({path: (PROJECT / path).read_bytes() for path in ENGINEERING})
    assets.update({
        f"engineering/assets/{name}": (PROJECT / "docs" / "screenshots" / name).read_bytes()
        for name in SCREENSHOTS
    })
    assets["index.html"] = dashboard(source)
    assets[SUMMARY] = (json.dumps(public_summary, indent=2) + "\n").encode("utf-8")
    for path, old in (("afc-west.html", "den_fantasy.html"), ("charts/index.html", "../den_fantasy.html")):
        text = assets[path].decode("utf-8")
        text = replace_once(text, f'href="{old}"', 'href="../index.html"' if path.startswith("charts/") else 'href="index.html"')
        if path == "charts/index.html":
            text = replace_once(text, '<meta charset="utf-8">', '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">')
        assets[path] = text.encode("utf-8")
    for position in POSITIONS:
        path = f"charts/{position}.html"
        text = assets[path].decode("utf-8")
        assets[path] = replace_once(text, ">Publication manifest</a>", ">Synthetic build summary</a>").encode("utf-8")

    validate_assets(assets)
    destination.mkdir(parents=True, exist_ok=False)
    for path, data in sorted(assets.items()):
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(f"{sha256(data).hexdigest()}  {path}")


if __name__ == "__main__":
    package(Path("build/product-demo"), Path("build/pages"))
