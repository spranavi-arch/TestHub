import uuid
from datetime import date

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
