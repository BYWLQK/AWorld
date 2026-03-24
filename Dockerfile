FROM ezone.ksyun.com/ezone/doc2pv/release/python:3.11-slim

RUN mkdir -p /app/aworld

WORKDIR /app/aworld

COPY . .

EXPOSE 8000

ENTRYPOINT ["script/entrypoint.sh"]
