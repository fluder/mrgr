#!/bin/sh

export BUILD_MODE=development
npm i
# serve the prebuilt Monaco (monaco-editor/min) under /vs, as the prod image does
rm -rf /app/static/vs && cp -r /app/node_modules/monaco-editor/min/vs /app/static/vs
# optional forked editor core (MONACO_FORK=1 in the service env; default off), see monaco_fork/README.md
if [ "$MONACO_FORK" = "1" ]; then
    (cd /app/monaco_fork && npm install --no-audit --no-fund && node build.mjs /app/node_modules/monaco-editor/min/vs /app/static/vs) || exit 1
fi
webpack -w &
perl -p -i -e 's/\$\{([^}]+)\}/defined $ENV{$1} ? $ENV{$1} : $&/eg' < /nginx.conf > /etc/nginx/nginx.conf &&
perl -p -i -e 's/\$\{([^}]+)\}/defined $ENV{$1} ? $ENV{$1} : ""/eg' < /config.js > /srv/config.js &&
nginx -c /etc/nginx/nginx.conf
