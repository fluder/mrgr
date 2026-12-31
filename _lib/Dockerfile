FROM python:3.12.16-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV LC_ALL=C.UTF-8
ENV LANG=C.UTF-8
ENV PYTHONUNBUFFERED=TRUE
ENV PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y build-essential

RUN mkdir /_lib && mkdir /pkgs

ADD entity_stream /_lib/entity_stream
ADD common /_lib/common
ADD api_interface /_lib/api_interface
