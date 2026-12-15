#!/bin/sh
# Every 5 s: CPU and memory of each load-test container, and open database connections.
# Usage: sh scripts/loadtest/watch.sh > out.log   (stop with kill)
while true; do
  t=$(date +%T)
  docker stats --no-stream --format "{{.Name}} {{.CPUPerc}} {{.MemUsage}}" | grep "lt-web\|lt-worker\|lt-db" | sed "s/^/$t /"
  n=$(docker exec testhub-lt-db-1 psql -U testhub -d testhub_loadtest -Atc "select count(*) from pg_stat_activity where datname='testhub_loadtest' and backend_type='client backend'" 2>/dev/null)
  echo "$t connections $n"
  sleep 5
done
