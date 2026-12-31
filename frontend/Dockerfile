FROM ubuntu:focal-20250404@sha256:8feb4d8ca5354def3d8fce243717141ce31e2c428701f6682bd2fafe15388214

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && \
    apt-get install -y uuid-runtime curl git perl nginx
RUN cd /tmp && \
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && \
    apt-get install -y nodejs
RUN npm install --global webpack@5.91.0 webpack-cli@5.1.4 uri-js

RUN mkdir /app
RUN rm -R /srv && \
    ln -s /app/static /srv

ADD nginx.conf /nginx.conf
ADD main_dev.sh /main.sh
RUN chmod +x /main.sh
ADD config.js /config.js
WORKDIR /app

CMD ["/main.sh"]
