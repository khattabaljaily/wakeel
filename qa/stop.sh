#!/bin/bash
kill $(cat /tmp/wk_kt/server.pid) $(cat /tmp/wk_kt/worker.pid) 2>/dev/null; sleep 3
