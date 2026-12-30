FROM mrgr_lib:latest

ENV LC_ALL=C.UTF-8
ENV LANG=C.UTF-8
ENV PYTHONUNBUFFERED=TRUE
ENV PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y nginx
WORKDIR /app
ADD requirements.txt /app/requirements.txt
RUN pip3 install --break-system-packages -r /app/requirements.txt
ADD nginx.conf /etc/nginx/nginx.conf
ADD . /app
RUN chmod +x /app/main.sh

CMD ["/app/main.sh"]
