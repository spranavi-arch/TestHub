"""Single-user timings at full data (5D-L): each call 5 times, median and worst.

    docker compose ... run --rm lt-runner python timings.py [label]

Writes /out/timings-<label>.md and .json. Targets: median under 1 s, worst under 2 s for pages;
jobs (reports, imports) aim for under 2 minutes.
"""

import json
import os
import statistics
import sys
import time

import httpx

TARGET = os.environ.get("TARGET", "http://lt-proxy")
API = f"{TARGET}/api/v1"
PASSWORD = os.environ.get("LT_PASSWORD", "Loadtest-pass-1")
TOKEN = os.environ.get("LT_TOKEN", "thp_loadtest_token_0000000000000000000000000")
REPEAT = int(os.environ.get("REPEAT", "5"))
LABEL = sys.argv[1] if len(sys.argv) > 1 else "run"
ROWS: list[dict] = []


def client(email: str) -> httpx.Client:
    c = httpx.Client(base_url=API, timeout=300)
    r = c.post("/auth/login", json={"email": email, "password": PASSWORD})
    r.raise_for_status()
    return c


def timed(name: str, fn, repeat: int = REPEAT, kind: str = "page"):
    """Time fn() `repeat` times. fn returns an httpx.Response (checked) or anything else."""
    times, out = [], None
    for _ in range(repeat):
        t = time.perf_counter()
        out = fn()
        times.append(time.perf_counter() - t)
        if isinstance(out, httpx.Response) and out.status_code >= 400:
            print(f"!! {name}: {out.status_code} {out.text[:300]}", flush=True)
            break
    med, worst = statistics.median(times), max(times)
    limit = (1.0, 2.0) if kind == "page" else (120.0, 120.0)
    ok = med < limit[0] and worst < limit[1]
    ROWS.append({"name": name, "kind": kind, "median": round(med, 3), "worst": round(worst, 3), "n": len(times),
                 "ok": ok})
    print(f"{'  ' if ok else 'XX'} {name:<58} median {med:7.3f}s  worst {worst:7.3f}s", flush=True)
    return out


def job(c: httpx.Client, start) -> httpx.Response:
    """Start a job (start() returns the POST response with job_id) and wait until it ends."""
    r = start()
    r.raise_for_status()
    job_id = r.json()["job_id"] if "job_id" in r.json() else r.json()["id"]
    while True:
        j = c.get(f"/jobs/{job_id}").json()
        if j["status"] in ("done", "failed"):
            if j["status"] == "failed":
                print(f"!! job failed: {j.get('error')}", flush=True)
            return httpx.Response(200 if j["status"] == "done" else 500, json=j)
        time.sleep(0.5)


def mcp(tool: str, args: dict) -> httpx.Response:
    r = httpx.post(f"{TARGET}/api/mcp", timeout=120, headers={
        "Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream",
    }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})
    if r.status_code == 200 and r.json().get("result", {}).get("isError"):
        return httpx.Response(500, text=json.dumps(r.json())[:300])
    return r


def main() -> None:
    admin = client("lt-admin1@loadtest.example.com")
    tester = client("lt-tester1@loadtest.example.com")
    projects = {p["key"]: p for p in admin.get("/projects").json()}
    la = projects["LA"]["id"]
    statuses = {s["system_key"]: s["id"] for s in admin.get("/result-statuses").json()}
    runs = admin.get(f"/projects/{la}/runs").json()
    # The newest seeded LA run has 5,000 cases (runs made by earlier timings are left out).
    big = max((r for r in runs if r["name"].startswith("Sprint")), key=lambda r: r["number"])
    suites = admin.get(f"/projects/{la}/suites").json()
    suite = suites[0]
    section = suite["sections"][0]["id"] if suite.get("sections") else None
    people = admin.get(f"/projects/{la}/assignees").json()

    print(f"== Test Cases (LA, {projects['LA'].get('case_count', '40k')} cases)")
    timed("cases: first page (50)", lambda: admin.get(f"/projects/{la}/cases", params={"limit": 50}))
    timed("cases: page 400 (offset 20k)", lambda: admin.get(f"/projects/{la}/cases",
                                                              params={"limit": 50, "offset": 20_000}))
    timed("cases: search 'refund invoice'", lambda: admin.get(f"/projects/{la}/cases",
                                                              params={"q": "refund invoice", "limit": 50}))
    timed("cases: filter suite + priority", lambda: admin.get(f"/projects/{la}/cases", params={
        "suite_id": suite["id"], "priority": "high", "limit": 50}))
    if section:
        timed("cases: one section", lambda: admin.get(f"/projects/{la}/cases", params={"section_id": section}))
    case = admin.get(f"/projects/{la}/cases", params={"limit": 1}).json()["items"][0]
    timed("case detail", lambda: admin.get(f"/cases/{case['id']}"))
    timed("case history (versions)", lambda: admin.get(f"/cases/{case['id']}/versions"))
    timed("suites tree", lambda: admin.get(f"/projects/{la}/suites"))

    print("== A 5,000-case run")
    rid = big["id"]
    timed("runs list (LA, 120 runs)", lambda: admin.get(f"/projects/{la}/runs"))
    timed("run detail", lambda: admin.get(f"/runs/{rid}"))
    timed("run cases: page of 100", lambda: admin.get(f"/runs/{rid}/cases", params={"limit": 100}))
    timed("run cases: page of 500", lambda: admin.get(f"/runs/{rid}/cases", params={"limit": 500}))
    timed("run cases: last page", lambda: admin.get(f"/runs/{rid}/cases", params={"limit": 100, "offset": 4_900}))
    timed("run cases: status Failed", lambda: admin.get(f"/runs/{rid}/cases", params={
        "status_id": statuses["failed"], "limit": 100}))
    if section:
        timed("run cases: section", lambda: admin.get(f"/runs/{rid}/cases", params={"section_id": section}))
    timed("run cases: assignee", lambda: admin.get(f"/runs/{rid}/cases", params={
        "assignee_id": people[0]["user_id"], "limit": 100}))
    timed("run cases: search", lambda: admin.get(f"/runs/{rid}/cases", params={"q": "refund", "limit": 100}))
    timed("run dashboard", lambda: admin.get(f"/runs/{rid}/dashboard"))
    rc_page = admin.get(f"/runs/{rid}/cases", params={"limit": 1000}).json()["items"]
    timed("run case detail", lambda: admin.get(f"/run-cases/{rc_page[0]['id']}"))
    ids = [x["id"] for x in rc_page]
    timed("bulk assign 1,000", lambda: admin.post(f"/runs/{rid}/assign", json={
        "run_case_ids": ids, "assignee_id": people[1]["user_id"]}), repeat=3)
    timed("bulk result on 500", lambda: admin.post(f"/runs/{rid}/results/bulk", json={
        "status_id": statuses["passed"], "run_case_ids": ids[:500]}), repeat=3)
    timed("one result", lambda: admin.post(f"/run-cases/{ids[600]}/results", json={
        "status_id": statuses["failed"], "comment": "<p>Load test</p>"}))

    print("== Creating runs")
    sel = {"mode": "filter", "filter": {"suite_ids": [s["id"] for s in suites[:5]]}}
    prev = timed("run preview: 5 suites (~20k cases)", lambda: admin.post(f"/projects/{la}/runs/preview", json=sel))
    print(f"   preview: {str(prev.json())[:120]}")
    timed("create run from 5 suites (~20k cases)", lambda: admin.post(f"/projects/{la}/runs", json={
        "name": "Load test run", "selection": sel}), repeat=3)
    timed("create run, all 8k cases (LE)", lambda: admin.post(f"/projects/{projects['LE']['id']}/runs", json={
        "name": "Load test all", "selection": {"mode": "all"}}), repeat=2)

    print("== Dashboards and overview")
    for d in (7, 30, 90):
        timed(f"project dashboard {d} days", lambda d=d: admin.get(f"/projects/{la}/dashboard", params={"days": d}))
    timed("execution matrix (10 runs)", lambda: admin.get(f"/projects/{la}/dashboard/matrix", params={"runs": 10}))
    timed("execution matrix (20 runs, failing)", lambda: admin.get(f"/projects/{la}/dashboard/matrix", params={
        "runs": 20, "failing_only": True}))
    timed("overview 30 days (5 projects)", lambda: admin.get("/overview", params={"days": 30}))
    timed("project activity", lambda: admin.get(f"/projects/{la}/activity"))
    timed("issues list", lambda: admin.get(f"/projects/{la}/issues"))
    timed("requirements list", lambda: admin.get(f"/projects/{la}/requirements"))

    print("== Everyday tester calls")
    timed("global search 'invoice'", lambda: tester.get("/search", params={"q": "invoice"}))
    timed("global search key LA-12345", lambda: tester.get("/search", params={"q": "LA-12345"}))
    timed("my work", lambda: tester.get("/me/work"))
    timed("notifications summary", lambda: tester.get("/me/notifications/summary"))
    timed("me", lambda: tester.get("/me"))
    timed("ext: runs list", lambda: tester.get(f"/projects/{la}/runs"))
    timed("ext: my run cases", lambda: tester.get(f"/runs/{rid}/cases", params={"mine": True, "limit": 100}))
    timed("ext: case detail", lambda: tester.get(f"/cases/{case['id']}"))

    print("== MCP (API token)")
    timed("mcp project_summary LA", lambda: mcp("project_summary", {"project": "LA"}), repeat=3)
    timed("mcp compare_projects", lambda: mcp("compare_projects", {}), repeat=3)
    timed("mcp search 'refund'", lambda: mcp("search", {"query": "refund"}), repeat=3)

    print("== Jobs: reports and import (one worker)")
    timed("report: run PDF (5,000 cases)", lambda: job(admin, lambda: admin.post(f"/runs/{rid}/report")),
          repeat=1, kind="job")
    for typ, scope in [("run", "run"), ("project_summary", "project"), ("execution_history", "project"),
                       ("traceability", "project"), ("defects", "project"), ("team_activity", "projects"),
                       ("project_comparison", "projects")]:
        for fmt in ("pdf", "csv"):
            body = {"type": typ, "format": fmt, "days": 30}
            if scope == "run":
                body["run_id"] = rid
            if scope == "project":
                body["project_id"] = la
            timed(f"report: {typ} {fmt}", lambda body=body: job(admin, lambda: admin.post("/reports", json=body)),
                  repeat=1, kind="job")

    rows = ["Suite,Section,Title,Priority,Steps,Expected Result"]
    rows += [f"Imported {i // 2000},Part {i // 100},Imported case {i} {i * 7 % 1000},high,Open page {i},It opens"
             for i in range(50_000)]
    csv_bytes = ("\n".join(rows) + "\n").encode()
    pe = projects["LE"]["id"]
    preview = admin.post(f"/projects/{pe}/cases/import/preview", files={"file": ("big.csv", csv_bytes, "text/csv")})
    preview.raise_for_status()
    mapping = json.dumps(preview.json()["mapping"])
    timed("import: 50,000-row CSV", lambda: job(admin, lambda: admin.post(
        f"/projects/{pe}/cases/import", files={"file": ("big.csv", csv_bytes, "text/csv")},
        data={"mapping": mapping})), repeat=1, kind="job")

    os.makedirs("/out", exist_ok=True)
    with open(f"/out/timings-{LABEL}.json", "w") as f:
        json.dump(ROWS, f, indent=1)
    with open(f"/out/timings-{LABEL}.md", "w") as f:
        f.write("| Call | Median (s) | Worst (s) | OK |\n|---|---:|---:|---|\n")
        for r in ROWS:
            f.write(f"| {r['name']} | {r['median']} | {r['worst']} | {'yes' if r['ok'] else '**no**'} |\n")
    bad = [r["name"] for r in ROWS if not r["ok"]]
    print(f"\n{len(ROWS) - len(bad)}/{len(ROWS)} within target. Slow: {', '.join(bad) or 'none'}")


if __name__ == "__main__":
    main()
