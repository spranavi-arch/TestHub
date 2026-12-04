import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.schemas.repository import Priority
from app.schemas.runs import RunOut


class BurndownPoint(BaseModel):
    date: date
    remaining: int | None  # None for days still to come
    ideal: float | None  # None when the run has no deadline


class WorkloadRow(BaseModel):
    user_id: uuid.UUID | None  # None = unassigned cases
    name: str
    cases: int
    completed: int
    estimate_minutes: int
    time_spent_minutes: int | None  # None when hidden (rule 5)


class RunDashboard(BaseModel):
    run: RunOut
    burndown: list[BurndownPoint]
    workload: list[WorkloadRow]
    total_estimate_minutes: int
    total_time_spent_minutes: int | None
    can_see_everyones_time: bool
    status_counts: list["StatusCount"] = []
    breakdown_by_section: list["SectionBreakdown"] = []
    failure_by_suite: list["SuiteFailure"] = []
    recent_results: list["RecentResult"] = []
    details: "RunDetails | None" = None


class MyRun(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    project_id: uuid.UUID
    project_name: str
    deadline: date | None
    my_total: int
    my_completed: int


class MyQueueItem(BaseModel):
    run_case_id: uuid.UUID
    run_id: uuid.UUID
    run_key: str
    run_name: str
    project_id: uuid.UUID
    key: str
    title: str
    priority: Priority
    status_id: uuid.UUID
    deadline: date | None


class MyWorkOut(BaseModel):
    runs: list[MyRun]
    queue: list[MyQueueItem]


# ------------------------------------------------------------------ 2D: project dashboard
class StatusCount(BaseModel):
    status_id: uuid.UUID
    count: int


class ProjectTiles(BaseModel):
    cases: int
    active_runs: int
    active_total: int  # cases in active runs
    active_completed: int
    percent_complete: int
    results: int  # recorded in the range
    passed: int
    percent_passed: int | None  # None when there are no results in the range
    open_issues: int
    overdue_runs: int


class DailyStatus(BaseModel):
    date: date
    counts: list[StatusCount]  # only statuses recorded that day


class PersonWork(BaseModel):
    user_id: uuid.UUID | None  # None = unassigned
    name: str
    assigned: int
    completed: int
    results: int  # recorded in the range
    estimate_minutes: int
    time_spent_minutes: int  # in the range


class SuiteFailure(BaseModel):
    suite_id: uuid.UUID
    suite_name: str
    failed: int
    total: int
    rate: float  # 0..100, one decimal


class LabelCount(BaseModel):
    label: str
    count: int


class SuiteAutomation(BaseModel):
    suite_id: uuid.UUID
    suite_name: str
    cases: int
    automated: int


class RepositoryStats(BaseModel):
    """Live test cases in the project (4C): automation and coverage."""

    cases: int
    automated: int
    percent_automated: int
    by_priority: list[LabelCount]  # critical, high, medium, low (all four, even when 0)
    by_type: list[LabelCount]  # most cases first; "No type" for cases without one
    by_suite: list[SuiteAutomation]  # in suite order
    requirements: int | None = None  # None when the viewer can't see requirements
    uncovered_requirements: int | None = None  # requirements with no linked test cases


class ProjectDashboard(BaseModel):
    days: int
    since: date
    tiles: ProjectTiles
    daily: list[DailyStatus]
    status_breakdown: list[StatusCount]
    workload: list[PersonWork]
    failure_by_suite: list[SuiteFailure]
    repository: RepositoryStats | None = None


class MatrixRun(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    created_at: datetime


class MatrixRow(BaseModel):
    case_id: uuid.UUID
    key: str
    title: str
    suite_name: str
    cells: list[uuid.UUID | None]  # status per run, in the order of `runs`
    failures: int
    flaky: bool = False  # both passed and failed within the shown runs


class ExecutionMatrix(BaseModel):
    runs: list[MatrixRun]
    rows: list[MatrixRow]
    total_cases: int  # before the 200-row cap
    limited: bool
    flaky_cases: int = 0  # among all cases in the shown runs, before filters


# ------------------------------------------------------------------ 4C: all-projects overview
class ProjectOverviewRow(BaseModel):
    project_id: uuid.UUID
    key: str
    name: str
    cases: int
    automated: int
    percent_automated: int
    active_runs: int
    overdue_runs: int
    results: int  # recorded in the range
    passed: int
    failed: int
    percent_passed: int | None  # None when there are no results in the range
    open_issues: int


class PersonOverviewRow(BaseModel):
    user_id: uuid.UUID
    name: str
    results: int  # recorded in the range, across the shown projects
    remaining: int  # cases assigned to them in active runs whose status is not final yet (untested, retest)
    remaining_estimate_minutes: int  # estimate of those cases
    projects: int  # projects where they recorded results or have remaining work


class OverviewOut(BaseModel):
    days: int
    since: date
    projects: list[ProjectOverviewRow]
    people: list[PersonOverviewRow]


# ------------------------------------------------------------------ 2D: run dashboard additions
class SectionBreakdown(BaseModel):
    section_id: uuid.UUID
    suite_name: str
    section_name: str
    total: int
    counts: list[StatusCount]


class RecentResult(BaseModel):
    id: uuid.UUID
    run_case_id: uuid.UUID
    case_key: str
    title: str
    status_id: uuid.UUID
    by_name: str | None
    at: datetime


class RunDetails(BaseModel):
    description: str
    created_by_name: str | None
    created_at: datetime
    plan_id: uuid.UUID | None
    plan_name: str | None
    plan_key: str | None
    selection_mode: str
    selection_summary: str
    is_locked: bool
    locked_by_name: str | None
    locked_at: datetime | None


RunDashboard.model_rebuild()
