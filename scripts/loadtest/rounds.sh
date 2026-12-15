#!/bin/sh
# Locust rounds, each on the same data: runs made by the previous round are removed first.
# Usage (from the repo root, Git Bash): sh scripts/loadtest/rounds.sh "name users replicas cache" ...
#   e.g. sh scripts/loadtest/rounds.sh "n20x1 20 1 0" "s20x1 20 1 60"
# LT_WHEELS and LT_OUT must point at the wheels folder and an output folder.
F="-f docker-compose.yml -f docker-compose.loadtest.yml"
for spec in "$@"; do
  set -- $spec
  name=$1 users=$2 replicas=$3 cache=$4
  if [ "$(docker ps --format '{{.Names}}' | grep -c lt-runner)" != 0 ]; then
    echo "$name: another Locust runner is going; stopping"; exit 1
  fi
  docker compose $F exec -T lt-db psql -U testhub -d testhub_loadtest -qAtc \
    "DELETE FROM test_runs WHERE name = 'Load test'; DELETE FROM jobs;" >/dev/null
  docker compose $F exec -T lt-db psql -U testhub -d testhub_loadtest -qAtc "VACUUM (PARALLEL 0, ANALYZE) run_cases, results" >/dev/null
  export LT_CACHE=$cache  # also for `run` below, so it does not recreate the web copies
  docker compose $F --profile loadtest up -d --scale lt-web=$replicas --scale lt-worker=$replicas \
    lt-web lt-worker lt-proxy >/dev/null 2>&1
  sleep 20
  check() {
    running=$(docker ps --format '{{.Names}}' | grep -c 'lt-web-')
    seen=$(docker exec testhub-lt-web-1 sh -c 'echo $DASHBOARD_CACHE_SECONDS')
    if [ "$running" != "$replicas" ] || [ "$seen" != "$cache" ]; then
      echo "$name ($1): $running web copies (wanted $replicas), cache $seen (wanted $cache); stopping"; exit 1
    fi
  }
  check before
  sh scripts/loadtest/watch.sh > "$LT_OUT/watch-$name.log" 2>&1 &
  watcher=$!
  MSYS_NO_PATHCONV=1 docker compose $F --profile loadtest run --rm --no-deps lt-runner locust -f locustfile.py --headless \
    -u "$users" -r 4 -t 10m --host http://lt-proxy --csv "/out/$name" --html "/out/$name.html" --only-summary \
    > "$LT_OUT/$name.log" 2>&1
  kill $watcher
  check after
  echo "$name: $(grep TOTAL "$LT_OUT/$name.log")"
done
