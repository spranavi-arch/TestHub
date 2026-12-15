"""Load-test data (5D-L): one large organisation and one small one, written straight into Postgres.

Runs inside the production image (`docker compose ... run --rm lt-seed`), as the owner role, into
the throwaway database testhub_loadtest only. It refuses any other database.

Large org "Loadtest": 20 people, 5 projects, 100k cases (with versions and steps), 300 runs
(six of 5,000 cases), ~1M results, issues linked to results, requirements linked to cases.
Small org "Loadtest Other": a little data, so row-level security works across two tenants.

Everyone's password is LT_PASSWORD (default below). lt-admin1 also gets an API token, LT_TOKEN,
for the MCP timings.
"""

import asyncio
import json
import os
import random
import time
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg

from app.config import settings
from app.core.bootstrap import create_org
from app.core.security import hash_password, hash_token
from app.db import SystemSession

PASSWORD = os.environ.get("LT_PASSWORD", "Loadtest-pass-1")
TOKEN = os.environ.get("LT_TOKEN", "thp_loadtest_token_0000000000000000000000000")
RNG = random.Random(42)
NOW = datetime.now(UTC)

PROJECTS = [("LA", "Alpha Platform", 40_000, 120), ("LB", "Billing", 25_000, 70), ("LC", "Claims", 15_000, 50),
            ("LD", "Documents", 12_000, 35), ("LE", "Exports", 8_000, 25)]
BIG_RUNS = 6  # runs of 5,000 cases, all in LA
PRIORITIES = ["critical", "high", "medium", "medium", "medium", "low"]
WORDS = ("account address amount approve archive attach balance batch billing calendar cancel case claim client "
         "close comment contact create currency date default delete deposit detail document draft due edit email "
         "export field file filter form import invoice issue ledger limit list login matter merge note notify "
         "open order owner page password payment pending permission phone print profile receipt refund report "
         "request reset review role save schedule search send session settle sign status submit summary sync "
         "task tax template time total transfer update upload user validate view void workflow").split()
COMMENTS = ["<p>Works as expected.</p>", "<p>Checked on Chrome and Edge.</p>", "<p>Fails when the amount is zero.</p>",
            "<p>Blocked by the staging outage.</p>", "<p>Re-tested after the fix.</p>"]


def words(n: int) -> str:
    return " ".join(RNG.choice(WORDS) for _ in range(n)).capitalize()


def steps(n: int) -> str:
    return json.dumps([{"instruction": f"<p>{words(6)}</p>", "expected": f"<p>{words(5)}</p>"} for _ in range(n)])


def ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


async def copy(conn: asyncpg.Connection, table: str, columns: list[str], rows: list[tuple]) -> None:
    for i in range(0, len(rows), 50_000):
        await conn.copy_records_to_table(table, records=rows[i:i + 50_000], columns=columns)


class Org:
    def __init__(self, org_id: uuid.UUID):
        self.id = org_id
        self.roles: dict[str, uuid.UUID] = {}
        self.types: list[uuid.UUID] = []
        self.status: dict[str, uuid.UUID] = {}
        self.users: dict[str, uuid.UUID] = {}


async def make_org(conn: asyncpg.Connection, name: str) -> Org:
    async with SystemSession() as db, db.begin():
        org = await create_org(db, name)
    o = Org(org.id)
    o.roles = {r["name"]: r["id"] for r in await conn.fetch("SELECT id, name FROM roles WHERE org_id=$1", o.id)}
    o.types = [r["id"] for r in await conn.fetch("SELECT id FROM test_case_types WHERE org_id=$1", o.id)]
    o.status = {r["system_key"]: r["id"]
                for r in await conn.fetch("SELECT id, system_key FROM result_statuses WHERE org_id=$1", o.id)}
    return o


async def add_users(conn, org: Org, people: list[tuple[str, str, bool]], pw_hash: str) -> None:
    rows = []
    for email, name, is_admin in people:
        uid = uuid.uuid4()
        org.users[email] = uid
        initials = "".join(p[0] for p in name.split()[:2]).upper()
        rows.append((uid, org.id, email, name, initials, pw_hash, is_admin, False))
    await copy(conn, "users", ["id", "org_id", "email", "name", "initials", "password_hash", "is_admin",
                               "must_change_password"], rows)


async def add_project(conn, org: Org, number: int, key: str, name: str, n_cases: int, n_runs: int,
                      big_runs: int, testers: list[uuid.UUID], members: list[tuple[uuid.UUID, str]],
                      creator: uuid.UUID) -> dict:
    t0 = time.time()
    pid = uuid.uuid4()
    await conn.execute(
        "INSERT INTO projects (id, org_id, number, key, name, created_by, created_at) VALUES ($1,$2,$3,$4,$5,$6,$7)",
        pid, org.id, number, key, name, creator, ago(200))
    await copy(conn, "project_members", ["org_id", "project_id", "user_id", "role_id"],
               [(org.id, pid, uid, org.roles[role]) for uid, role in members])

    # Suites (5, or 10 for the biggest project) with 20 sections each.
    n_suites = 10 if n_cases >= 30_000 else 5
    suites, sections = [], []
    for s in range(n_suites):
        sid = uuid.uuid4()
        suites.append((sid, org.id, pid, f"{words(2)} suite {s + 1}", s, creator))
        for c in range(20):
            sections.append((uuid.uuid4(), org.id, pid, sid, f"{words(2)} {c + 1}", c, creator))
    await copy(conn, "test_suites", ["id", "org_id", "project_id", "name", "position", "created_by"], suites)
    await copy(conn, "sections", ["id", "org_id", "project_id", "suite_id", "name", "position", "created_by"],
               sections)

    # Cases and their versions: 70% one version, 20% two, 10% three.
    cases, versions = [], []
    case_ver: list[tuple[uuid.UUID, uuid.UUID]] = []  # (case id, current version id)
    for n in range(1, n_cases + 1):
        cid = uuid.uuid4()
        sec = sections[(n - 1) * len(sections) // n_cases][0]
        title = words(RNG.randint(4, 9))
        prio = RNG.choice(PRIORITIES)
        typ = RNG.choice(org.types)
        nv = RNG.choices([1, 2, 3], [70, 20, 10])[0]
        created = ago(RNG.uniform(60, 200))
        cases.append((cid, org.id, pid, sec, n, title, typ, prio, n, nv, creator, created, created))
        vid = None
        for v in range(1, nv + 1):
            vid = uuid.uuid4()
            versions.append((vid, org.id, cid, v, title, "<p>Signed in as a user with access.</p>" if n % 3 else "",
                             steps(RNG.randint(2, 6)), typ, prio, creator, created + timedelta(days=v)))
        case_ver.append((cid, vid))
    await copy(conn, "test_cases", ["id", "org_id", "project_id", "section_id", "number", "title", "type_id",
                                    "priority", "position", "version_no", "created_by", "created_at", "updated_at"],
               cases)
    await copy(conn, "test_case_versions", ["id", "org_id", "case_id", "version_no", "title", "preconditions",
                                            "steps", "type_id", "priority", "created_by", "created_at"], versions)

    # Runs: oldest first; the newest ones are still in progress.
    statuses = [org.status[k] for k in ("passed", "failed", "blocked", "retest")]
    weights = [78, 10, 5, 7]
    runs, run_cases, results, failed_results = [], [], [], []
    n_res = 0
    for r in range(1, n_runs + 1):
        run_id = uuid.uuid4()
        age = 180 * (n_runs - r) / max(n_runs - 1, 1) + 1
        size = 5_000 if r > n_runs - big_runs else RNG.randint(1_500, 4_000)
        size = min(size, n_cases)
        done = 0.4 if r > n_runs - 10 else 0.95  # share of cases with a result
        runs.append((run_id, org.id, pid, r, f"Sprint {r} regression", "manual", creator, ago(age), ago(age)))
        start = RNG.randint(0, n_cases - size)
        for pos, (cid, vid) in enumerate(case_ver[start:start + size]):
            rcid = uuid.uuid4()
            assignee = RNG.choice(testers) if RNG.random() < 0.8 else None
            status, last = org.status["untested"], None
            if RNG.random() < done:
                k = RNG.choices([1, 2, 3], [70, 20, 10])[0]
                t = ago(max(age - RNG.uniform(0, 6), 0.01))
                for _ in range(k):
                    status = RNG.choices(statuses, weights)[0]
                    rid = uuid.uuid4()
                    comment = RNG.choice(COMMENTS) if RNG.random() < 0.3 else ""
                    results.append((rid, org.id, rcid, run_id, pid, status, comment, RNG.choice([None, 2, 5, 10]),
                                    assignee or creator, t, t))
                    if status == org.status["failed"]:
                        failed_results.append(rid)
                    last = t
                    t = t + timedelta(hours=RNG.uniform(1, 30))
                    n_res += 1
            run_cases.append((rcid, org.id, run_id, cid, vid, assignee, status, last, pos, ago(age)))
    await copy(conn, "test_runs", ["id", "org_id", "project_id", "number", "name", "selection_mode", "created_by",
                                   "created_at", "updated_at"], runs)
    await copy(conn, "run_cases", ["id", "org_id", "run_id", "case_id", "case_version_id", "assignee_id",
                                   "status_id", "last_result_at", "position", "added_at"], run_cases)
    await copy(conn, "results", ["id", "org_id", "run_case_id", "run_id", "project_id", "status_id", "comment", "time_spent_min",
                                 "created_by", "created_at", "updated_at"], results)

    # Issues (one per ~30 cases) linked to failed results; requirements linked to cases.
    n_issues = max(n_cases // 30, 5)
    issues = [(uuid.uuid4(), org.id, pid, i, words(6), RNG.choice(["new", "in_progress", "resolved", "closed"]),
               RNG.choice(["low", "medium", "high"]), RNG.choice(testers), RNG.choice(testers), ago(RNG.uniform(1, 150)))
              for i in range(1, n_issues + 1)]
    await copy(conn, "issues", ["id", "org_id", "project_id", "number", "title", "status", "priority",
                                "assignee_id", "reporter_id", "created_at"], issues)
    links = {(rid, RNG.choice(issues)[0]) for rid in RNG.sample(failed_results, min(len(failed_results),
                                                                                   n_issues * 2))}
    await copy(conn, "result_issues", ["result_id", "issue_id", "org_id", "created_by"],
               [(rid, iid, org.id, creator) for rid, iid in links])
    n_req = max(n_cases // 100, 5)
    reqs = [(uuid.uuid4(), org.id, pid, i, words(5), creator) for i in range(1, n_req + 1)]
    await copy(conn, "requirements", ["id", "org_id", "project_id", "number", "name", "created_by"], reqs)
    req_links = set()
    for rq in reqs:
        for cid, _ in RNG.sample(case_ver, min(len(case_ver), RNG.randint(5, 30))):
            req_links.add((rq[0], cid))
    await copy(conn, "requirement_cases", ["requirement_id", "case_id", "org_id"],
               [(a, b, org.id) for a, b in req_links])

    await copy(conn, "key_counters", ["org_id", "scope_id", "entity", "next_value"], [
        (org.id, pid, "case", n_cases + 1), (org.id, pid, "run", n_runs + 1),
        (org.id, pid, "issue", n_issues + 1), (org.id, pid, "requirement", n_req + 1),
        (org.id, pid, "plan", 1),
    ])
    print(f"  {key}: {n_cases} cases, {len(versions)} versions, {n_runs} runs, {len(run_cases)} run cases, "
          f"{n_res} results, {n_issues} issues, {n_req} requirements ({time.time() - t0:.0f}s)", flush=True)
    return {"cases": n_cases, "results": n_res}


async def main() -> None:
    if settings.database_url_owner.rsplit("/", 1)[-1] != "testhub_loadtest":
        raise SystemExit("seed.py only writes to the testhub_loadtest database")
    dsn = settings.database_url_owner.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    if await conn.fetchval("SELECT count(*) FROM organizations WHERE name = 'Loadtest'"):
        raise SystemExit("Already seeded. To start again: docker compose ... down -v")
    t0 = time.time()
    pw_hash = hash_password(PASSWORD)

    org = await make_org(conn, "Loadtest")
    people = [("lt-admin1@loadtest.example.com", "Ada Admin", True), ("lt-admin2@loadtest.example.com", "Ben Admin", True)]
    people += [(f"lt-lead{i}@loadtest.example.com", f"Lena Lead{i}", False) for i in range(1, 4)]
    people += [(f"lt-tester{i}@loadtest.example.com", f"Tom Tester{i}", False) for i in range(1, 16)]
    await add_users(conn, org, people, pw_hash)
    admin = org.users["lt-admin1@loadtest.example.com"]
    testers = [uid for e, uid in org.users.items() if "tester" in e]
    members = [(uid, "Lead") for e, uid in org.users.items() if "lead" in e or "admin" in e]
    members += [(uid, "Tester") for uid in testers]
    await conn.execute(
        "INSERT INTO api_tokens (org_id, user_id, name, prefix, token_hash, scope, expires_at) "
        "VALUES ($1,$2,'load test',$3,$4,'write',$5)", org.id, admin, TOKEN[:8], hash_token(TOKEN), ago(-30))

    total = {"cases": 0, "results": 0}
    async with conn.transaction():
        for i, (key, name, n_cases, n_runs) in enumerate(PROJECTS, start=1):
            got = await add_project(conn, org, i, key, name, n_cases, n_runs, BIG_RUNS if i == 1 else 0,
                                    testers, members, admin)
            total = {k: total[k] + got[k] for k in total}
        await conn.execute("INSERT INTO key_counters (org_id, scope_id, entity, next_value) VALUES ($1,$1,'project',$2)",
                           org.id, len(PROJECTS) + 1)

    other = await make_org(conn, "Loadtest Other")
    await add_users(conn, other, [("lt-other@loadtest.example.com", "Olga Other", True),
                                  ("lt-other-tester@loadtest.example.com", "Otto Other", False)], pw_hash)
    o_admin = other.users["lt-other@loadtest.example.com"]
    o_tester = other.users["lt-other-tester@loadtest.example.com"]
    async with conn.transaction():
        await add_project(conn, other, 1, "OT", "Other team", 2_000, 5, 0, [o_tester], [(o_tester, "Tester")], o_admin)
        await conn.execute("INSERT INTO key_counters (org_id, scope_id, entity, next_value) VALUES ($1,$1,'project',2)",
                           other.id)

    print("ANALYZE ...", flush=True)
    await conn.execute("ANALYZE")
    print(f"Done in {time.time() - t0:.0f}s: {total['cases']} cases and {total['results']} results in Loadtest.")
    await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
