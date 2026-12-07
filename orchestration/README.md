# Airflow fixture replay

The manual DAG adapts the private platform's dependency sensors, worker dispatch, digest receipts and writer exclusion. It has no scheduled occurrences. Its only inputs are the portfolio's fictional response documents. The [reference timetable](reference/timetable.py) retains the private design for finite events, original-run admission and grace checks, with deployment-specific values removed.

~~~mermaid
flowchart LR
    S[Source capture and identity] --> R[Readiness sensor]
    R --> F[Scoring and statistics]
    R --> C[Consensus]
    I[Independent injury intake] --> W[Single writer]
    F --> W
    C --> W
    W --> V[Authenticated dashboard readback]
~~~

Use a disposable Apache Airflow 3.4 environment. Install the portfolio requirements in the worker interpreter and run from the repository root in Linux or WSL. The example below explicitly selects a new local test metadata store.

~~~bash
export AIRFLOW_HOME="$PWD/build/airflow-metadata"
export AIRFLOW_CONFIG="$AIRFLOW_HOME/airflow.cfg"
export AIRFLOW__DATABASE__SQL_ALCHEMY_CONN="sqlite:///$AIRFLOW_HOME/metadata.db"
export AIRFLOW__CORE__DAGS_FOLDER="$PWD/orchestration/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__EXECUTOR=SequentialExecutor
export PYTHONPATH="$PWD"
airflow db migrate
airflow pools set den_fantasy_fixture_writer 1 "Offline demo writer"
airflow dags test den_fantasy_fixture 2026-12-07T12:00:00+00:00
~~~

If Airflow runs in WSL and the worker is a Windows interpreter, set `DEN_DEMO_WINDOWS_PYTHON` to the WSL-visible path of that dedicated Python executable. The adapter passes a separate argument list and converts the local output path with `wslpath`. With no override, the worker uses Airflow's interpreter. All runs write under `build/airflow-fixture/`, keyed by a digest of the run ID.

The test uses disposable SQLite metadata. PostgreSQL 16 holds Airflow metadata in the private deployment. Football datasets and publications are file artifacts in both designs. The portfolio includes no standing authorization, native private credentials, live dispatch, PostgreSQL migration or deployment configuration. The fixture DAG declares a one-slot publisher pool. The underlying Windows/Unix lock and native dashboard journal enforce file-level exclusion and recovery.
