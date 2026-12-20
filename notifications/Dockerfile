FROM mrgr_lib:latest

ENV LC_ALL=C.UTF-8
ENV LANG=C.UTF-8
ENV PYTHONUNBUFFERED=TRUE
ENV PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

ADD requirements.txt /app/requirements.txt
RUN pip3 install --break-system-packages -r /app/requirements.txt

ADD . /app
RUN chmod +x /app/scripts/*.sh

CMD ["/app/scripts/api.sh"]
