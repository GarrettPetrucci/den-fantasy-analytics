"""Manual portfolio DAG adapted from the weekly readiness and Windows bridge pattern."""
from datetime import timedelta
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import sys

import pendulum
from airflow.sdk import PokeReturnValue, dag, get_current_context, task

PROJECT = Path(__file__).resolve().parents[2]
POOL = "den_fantasy_fixture_writer"
DIGEST = re.compile(r"[0-9a-f]{64}")


def worker(step, *, readback=False):
    context=get_current_context()
    label=sha256(context["run_id"].encode()).hexdigest()[:20]
    output=PROJECT/"build"/"airflow-fixture"/label
    configured=os.environ.get("DEN_DEMO_WINDOWS_PYTHON")
    if configured:
        # WSL interop uses an argument list and converts only the owned output path.
        output_arg=subprocess.check_output(["wslpath","-w",str(output)],text=True,timeout=10).strip()
    else:
        output_arg=str(output)
    command=[configured or sys.executable,"-B","-m","product_demo.worker",output_arg,step]
    if readback:
        command.append("--readback")
    result=subprocess.run(command,cwd=PROJECT,stdin=subprocess.DEVNULL,capture_output=True,
                          text=True,check=True,timeout=180)
    digest=result.stdout.strip().splitlines()[-1]
    if not DIGEST.fullmatch(digest):
        raise ValueError("The synthetic worker did not emit a digest receipt")
    return digest


@dag(dag_id="den_fantasy_fixture", schedule=None, catchup=False, max_active_runs=1,
     start_date=pendulum.datetime(2026,1,1,tz="UTC"),tags=["portfolio","synthetic"])
def fixture_dag():
    @task
    def capture():
        return worker("capture")

    @task
    def injury_intake():
        return worker("injury_intake")

    @task.sensor(mode="reschedule",poke_interval=15,timeout=120)
    def freshness(expected):
        digest=worker("capture",readback=True)
        if digest!=expected:
            raise ValueError("Capture changed between acquisition and readiness")
        return PokeReturnValue(is_done=True,xcom_value=digest)

    @task
    def derive_statistics(expected):
        if worker("capture",readback=True)!=expected:
            raise ValueError("Statistics capture changed")
        return worker("statistics")

    @task
    def calculate_consensus(expected):
        if worker("capture",readback=True)!=expected:
            raise ValueError("Consensus capture changed")
        return worker("consensus")

    @task(pool=POOL,execution_timeout=timedelta(minutes=3))
    def publish(stats, rankings, intake):
        permitted={"statistics":stats,"consensus":rankings,"injury_intake":intake}
        if any(worker(step,readback=True)!=expected for step,expected in permitted.items()):
            raise ValueError("A synthetic publication dependency changed")
        return worker("publish")

    @task
    def verify(expected):
        if worker("publish",readback=True)!=expected:
            raise ValueError("Published dashboard changed")
        return worker("verify")

    ready=freshness(capture())
    verify(publish(derive_statistics(ready),calculate_consensus(ready),injury_intake()))


dag=fixture_dag()
