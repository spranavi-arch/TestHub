"""Many people at once (5D-L). Testers (80%) work through runs; leads and admins (20%) look at
dashboards, create runs, assign and ask for reports.

    docker compose ... run --rm lt-runner locust -f locustfile.py --headless -u 20 -r 2 -t 10m \
        --host http://lt-proxy --csv /out/r20 --html /out/r20.html
"""

import itertools
import os
import random
import threading

from locust import HttpUser, between, events, task

PASSWORD = os.environ.get("LT_PASSWORD", "Loadtest-pass-1")
API = "/api/v1"
_testers = itertools.cycle([f"lt-tester{i}@loadtest.example.com" for i in range(1, 16)])
_leads = itertools.cycle(["lt-lead1@loadtest.example.com", "lt-lead2@loadtest.example.com", "lt-lead3@loadtest.example.com",
                          "lt-admin1@loadtest.example.com", "lt-admin2@loadtest.example.com"])
_lock = threading.Lock()
SHARED: dict = {}
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082") * 300


def _setup(user: HttpUser) -> None:
    """Project, run and status ids, looked up once by the first person."""
    with _lock:
        if SHARED:
            return
        projects = user.client.get(f"{API}/projects", name="projects").json()
        SHARED["projects"] = [p["id"] for p in projects]
        SHARED["statuses"] = [s["id"] for s in user.client.get(f"{API}/result-statuses").json()
                              if s["system_key"] != "untested"]
        SHARED["runs"] = {}
        for pid in SHARED["projects"]:
            runs = user.client.get(f"{API}/projects/{pid}/runs", name="runs list").json()
            SHARED["runs"][pid] = [r["id"] for r in sorted(runs, key=lambda r: -r["number"])[:10]]


class Person(HttpUser):
    abstract = True
    wait_time = between(2, 8)  # reading and clicking between calls
    email_source = None

    def on_start(self) -> None:
        with _lock:
            self.email = next(self.email_source)
        r = self.client.post(f"{API}/auth/login", json={"email": self.email, "password": PASSWORD}, name="login")
        r.raise_for_status()
        _setup(self)
        self.project = random.choice(SHARED["projects"])

    def a_run(self) -> str:
        return random.choice(SHARED["runs"][self.project])


class Tester(Person):
    weight = 8
    email_source = _testers

    @task(2)
    def my_work(self):
        self.client.get(f"{API}/me/work", name="my work")
        self.client.get(f"{API}/me/notifications/summary", name="notifications summary")

    @task(6)
    def work_a_run(self):
        run = self.a_run()
        self.client.get(f"{API}/runs/{run}", name="run")
        self.client.get(f"{API}/runs/{run}/dashboard", name="run dashboard")
        offset = random.choice([0, 0, 0, 100, 500, 1000])
        page = self.client.get(f"{API}/runs/{run}/cases", params={"limit": 100, "offset": offset},
                               name="run cases page").json()
        items = page.get("items") or []
        for rc in random.sample(items, min(len(items), 2)):
            self.client.get(f"{API}/run-cases/{rc['id']}", name="run case")
        # Testers record results on their own cases (TestHub refuses others').
        mine = self.client.get(f"{API}/runs/{run}/cases", params={"mine": True, "limit": 100},
                               name="run cases mine").json().get("items") or []
        for rc in random.sample(mine, min(len(mine), random.randint(1, 4))):
            self.client.get(f"{API}/run-cases/{rc['id']}", name="run case")
            self.client.get(f"{API}/cases/{rc['case_id']}", name="case detail")
            r = self.client.post(f"{API}/run-cases/{rc['id']}/results", name="add result", json={
                "status_id": random.choice(SHARED["statuses"]),
                "comment": "<p>Checked in the load test.</p>" if random.random() < 0.3 else ""})
            if r.ok and random.random() < 0.05 and r.json().get("results"):
                self.upload(r.json()["results"][0]["id"])  # the newest result

    def upload(self, result_id: str) -> None:
        a = self.client.post(f"{API}/attachments", name="attachment start", json={
            "owner_type": "result", "owner_id": result_id, "filename": "shot.png", "size": len(PNG),
            "mime": "image/png"})
        if a.ok and a.json().get("upload_url"):
            # The browser uploads straight to blob storage; the proxy can't reach Azurite's
            # public name, so that part is skipped here.
            pass

    @task(2)
    def filter_run(self):
        run = self.a_run()
        self.client.get(f"{API}/runs/{run}/cases", params={"mine": True, "limit": 100}, name="run cases mine")
        self.client.get(f"{API}/runs/{run}/cases", params={"status_id": random.choice(SHARED["statuses"]),
                                                           "limit": 100}, name="run cases by status")

    @task(2)
    def browse_cases(self):
        self.client.get(f"{API}/projects/{self.project}/cases", params={
            "limit": 50, "offset": random.randint(0, 100) * 50}, name="cases page")

    @task(1)
    def search(self):
        q = random.choice(["refund", "invoice", "login", "payment status", "export report", "LA-1234"])
        self.client.get(f"{API}/search", params={"q": q}, name="global search")
        self.client.get(f"{API}/projects/{self.project}/cases", params={"q": q, "limit": 50}, name="cases search")


class Lead(Person):
    weight = 2
    email_source = _leads

    @task(3)
    def dashboard(self):
        self.client.get(f"{API}/projects/{self.project}/dashboard", params={"days": random.choice([7, 30, 90])},
                        name="project dashboard")

    @task(1)
    def matrix(self):
        self.client.get(f"{API}/projects/{self.project}/dashboard/matrix", params={"runs": 10}, name="matrix")

    @task(2)
    def overview(self):
        self.client.get(f"{API}/overview", params={"days": 30}, name="overview")

    @task(2)
    def runs(self):
        self.client.get(f"{API}/projects/{self.project}/runs", name="runs list")

    @task(1)
    def create_and_assign(self):
        suites = self.client.get(f"{API}/projects/{self.project}/suites", name="suites").json()
        # One section (~200 cases): a whole suite every few minutes would grow the data fast and
        # make later rounds slower than earlier ones. rounds.sh also removes these runs between rounds.
        sections = [s for suite in suites for s in suite.get("sections", [])]
        sel = {"mode": "filter", "filter": {"section_ids": [random.choice(sections)["id"]]}}
        self.client.post(f"{API}/projects/{self.project}/runs/preview", json=sel, name="run preview")
        r = self.client.post(f"{API}/projects/{self.project}/runs", json={"name": "Load test", "selection": sel},
                             name="create run")
        if not r.ok:
            return
        run = r.json()["id"]
        cases = self.client.get(f"{API}/runs/{run}/cases", params={"limit": 200}, name="run cases page").json()
        people = self.client.get(f"{API}/projects/{self.project}/assignees", name="assignees").json()
        if cases.get("items") and people:
            self.client.post(f"{API}/runs/{run}/assign", name="assign 200", json={
                "run_case_ids": [c["id"] for c in cases["items"]], "assignee_id": random.choice(people)["user_id"]})

    @task(1)
    def report(self):
        if "admin" not in self.email:  # only admins create reports by default
            return
        run = self.a_run()
        self.client.post(f"{API}/reports", name="ask for report", json={
            "type": random.choice(["run", "project_summary"]), "format": random.choice(["pdf", "csv"]),
            "run_id": run, "project_id": self.project, "days": 30})
        self.client.get(f"{API}/reports/recent", name="reports recent")


@events.quitting.add_listener
def _(environment, **kw):
    s = environment.stats.total
    print(f"TOTAL requests={s.num_requests} failures={s.num_failures} "
          f"p50={s.get_response_time_percentile(0.5)} p95={s.get_response_time_percentile(0.95)} "
          f"p99={s.get_response_time_percentile(0.99)}")
