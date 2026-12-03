#!/bin/bash
# Start the isolated test server and worker under coverage (DEBUG=False, DB kt_wakeel_live).
cd /tmp/wk_kt/src
export ANTHROPIC_BASE_URL=http://127.0.0.1:8799 PYTHONPATH=/tmp/wk_kt/pylib:/tmp/wk_kt COVERAGE_RCFILE=/tmp/wk_kt/.coveragerc
nohup ./.env/bin/python -m coverage run manage.py runserver 127.0.0.1:8765 --noreload --settings=${KT_SETTINGS:-kt_live} > /tmp/wk_kt/out/server.log 2>&1 &
echo $! > /tmp/wk_kt/server.pid
nohup ./.env/bin/python -m coverage run manage.py run_worker --settings=${KT_SETTINGS:-kt_live} > /tmp/wk_kt/out/worker.log 2>&1 &
echo $! > /tmp/wk_kt/worker.pid
