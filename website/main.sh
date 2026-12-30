#!/bin/bash

trap "exit 0" TERM INT

# --preload: a wrong setting stops gunicorn at the start instead of in each worker.
# --log-level error: its warning about an invalid request carries the full address, which can hold secrets.
gunicorn app:app --preload --log-level error --bind 127.0.0.1:8000 --workers 2 &
nginx -c /etc/nginx/nginx.conf &

# When one of the two ends, the container ends too, so that it is restarted.
wait -n
exit 1
