"""Start one heavy job and wait for it (to measure the worker's memory per job kind).

    docker compose ... run --rm lt-runner python onejob.py run_pdf|traceability_pdf|import
"""

import json
import os
import sys
import time

import httpx

API = os.environ.get("TARGET", "http://lt-proxy") + "/api/v1"
c = httpx.Client(base_url=API, timeout=300)
c.post("/auth/login", json={"email": "lt-admin1@loadtest.example.com",
                            "password": os.environ.get("LT_PASSWORD", "Loadtest-pass-1")}).raise_for_status()
projects = {p["key"]: p["id"] for p in c.get("/projects").json()}
la = projects["LA"]
what = sys.argv[1]
if what == "run_pdf":
    run = max((r for r in c.get(f"/projects/{la}/runs").json() if r["name"].startswith("Sprint")),
              key=lambda r: r["number"])
    r = c.post(f"/runs/{run['id']}/report")
elif what == "traceability_pdf":
    r = c.post("/reports", json={"type": "traceability", "format": "pdf", "project_id": la})
elif what == "import":
    rows = ["Suite,Section,Title,Priority,Steps,Expected Result"]
    rows += [f"Imported {i // 2000},Part {i // 100},Imported case {i},high,Open page {i},It opens" for i in range(50_000)]
    data = ("\n".join(rows) + "\n").encode()
    pe = projects["LD"]
    mapping = c.post(f"/projects/{pe}/cases/import/preview", files={"file": ("a.csv", data, "text/csv")}).json()["mapping"]
    r = c.post(f"/projects/{pe}/cases/import", files={"file": ("a.csv", data, "text/csv")},
               data={"mapping": json.dumps(mapping)})
r.raise_for_status()
job = r.json().get("job_id") or r.json()["id"]
t = time.time()
while (j := c.get(f"/jobs/{job}").json())["status"] not in ("done", "failed"):
    time.sleep(1)
print(f"{what}: {j['status']} in {time.time() - t:.0f}s {j.get('error') or ''}")
