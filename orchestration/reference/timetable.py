"""Parameterized source excerpt of the private finite Airflow admission policy.

The fixture DAG is manual. This reference module registers no DAG, production
dates, identifiers, account names, filesystem paths, or write authority.
"""
from datetime import timedelta

from airflow.sdk.exceptions import AirflowSkipException
from airflow.timetables.events import EventsTimetable


def pilot_events(first, expires, cadence, *, weeks):
    """Expand an explicit Eastern-time cadence within a bounded season."""
    dates = [
        (first + timedelta(weeks=week, days=day)).replace(hour=hour, minute=minute)
        for week in range(weeks)
        for day, hour, minute in cadence
    ]
    return [date for date in dates if first <= date < expires]


def pilot_timetable(dates):
    return EventsTimetable(dates, restrict_to_events=True, description="Bounded reviewed season") if dates else None


def require_original(context, dates, *, grace_minutes=60):
    """Check occurrence identity and bounded admission before worker dispatch."""
    run, logical = context["dag_run"], context["logical_date"]
    kind = getattr(run.run_type, "value", run.run_type)
    if (kind != "scheduled" or run.conf or run.clear_number != 0 or logical not in dates
            or run.run_after != logical):
        raise PermissionError("Only the original reviewed timetable occurrence qualifies")
    started = run.start_date
    if started is None or started.utcoffset() is None or not logical <= started < logical + timedelta(minutes=grace_minutes):
        raise AirflowSkipException("Missed bounded initial start")
