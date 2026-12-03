from typing import Literal

from pydantic import BaseModel

CurrentTool = Literal["spreadsheets", "testrail", "tuskr", "other", "none"]
Automation = Literal["playwright", "cypress", "selenium", "other", "none"]
Tracker = Literal["azure_devops", "jira", "github", "other", "none"]


class OnboardingIn(BaseModel):
    current_tool: CurrentTool | None = None
    automation: Automation | None = None
    tracker: Tracker | None = None
    answered: bool | None = None  # True when the admin skips the questions
    dismissed: bool | None = None  # hide the getting-started card


class ChecklistItem(BaseModel):
    key: Literal["create_project", "invite_team", "import_cases", "first_run", "connect_automation", "connect_tracker"]
    done: bool
    coming_soon: bool = False


class OnboardingOut(BaseModel):
    current_tool: CurrentTool | None
    automation: Automation | None
    tracker: Tracker | None
    answered: bool
    dismissed: bool
    checklist: list[ChecklistItem]
