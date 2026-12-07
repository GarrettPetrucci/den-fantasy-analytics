"""Fixture worker for the readback-first Airflow demonstration."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from data_pipelines.weekly_performance.sources import Sources
from den_fantasy_website.publication_primitives import atomic, safe_public, writer
from den_fantasy_website.unified_dashboard_publication import DashboardPublication, encoded

from . import fixtures
from .build import assemble
from .dataflow import capture, consensus, identities, statistical_views, store
from .injuries import capture_injury

DEPENDS = {
    "capture": (),
    "statistics": ("capture",),
    "consensus": ("capture",),
    "injury_intake": (),
    "publish": ("statistics","consensus","injury_intake"),
    "verify": ("publish",),
}


def read(path):
    return json.loads(path.read_bytes())


def hash_file(path):
    return sha256(path.read_bytes()).hexdigest()


def receipt(root, step):
    raw=root/"receipts"/f"{step}.json"
    record=read(raw)
    if (record["step"]!=step or record["synthetic"] is not True
            or set(record["inputs"])!=set(DEPENDS[step])):
        raise ValueError("Invalid fixture worker receipt")
    for dependency,expected in record["inputs"].items():
        if receipt(root,dependency)!=expected:
            raise ValueError("Fixture dependency changed after verification")
    for name,expected in record["files"].items():
        path=safe_public(root/name)
        if not path.resolve().is_relative_to(root) or hash_file(path)!=expected:
            raise ValueError(f"Fixture output mismatch: {name}")
    return hash_file(raw)


def run(root, step):
    root=safe_public(root).resolve()
    owner=root/"data"
    target=root/"receipts"/f"{step}.json"
    inputs={dependency:receipt(root,dependency) for dependency in DEPENDS[step]}
    lock=root/"leases"/step
    with writer(lock):
        if target.is_file():
            return receipt(root,step)
        if step=="capture":
            archive=capture(owner)
            identities(owner,archive)
            files=[owner/"identity.json",owner/"profiles.csv",*(owner/"espn").glob("*.json"),*(owner/"nflverse").iterdir()]
        elif step=="injury_intake":
            files=[path for phase in fixtures.CLOCKS for path in capture_injury(owner,phase)]
        elif step=="statistics":
            statistical_views(owner,Sources(owner/"nflverse"),read(owner/"identity.json"))
            files=[owner/p for p in ("score-ledgers.json","player-usage.json","defense-position.json")]
        elif step=="consensus":
            store(owner/"consensus-rows.json",consensus(owner,read(owner/"identity.json")))
            files=[owner/"consensus-rows.json",*(owner/"consensus").glob("*.csv"),
                   *(owner/"provider-csv").glob("*.csv")]
        elif step=="publish":
            files=[assemble(root,read(owner/"consensus-rows.json"),read(owner/"score-ledgers.json"),
                read(owner/"player-usage.json"),read(owner/"defense-position.json"),
                source_files=len(Sources(owner/"nflverse").manifest["files"]))]
            files.extend([owner/"fixture-run.json",root/"afc-west.html",
                 *root.glob("afc-west-*.png"),*(root/"charts").iterdir()])
        else:
            result=DashboardPublication(owner/"publications",root/"den_fantasy.html").read_current()
            if not all(result["receipt"]["views"].values()):
                raise ValueError("Both immutable dashboard views must be verified")
            files=[root/"verified.json"]
            atomic(files[0],encoded(result))
        atomic(target,encoded({"synthetic":True,"step":step,"inputs":inputs,
            "files":{path.relative_to(root).as_posix():hash_file(path) for path in sorted(files)}}))
        return receipt(root,step)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("step",choices=DEPENDS)
    cli.add_argument("--readback",action="store_true")
    args=cli.parse_args()
    if args.readback:
        print(receipt(args.root.resolve(),args.step))
    else:
        print(run(args.root,args.step))
