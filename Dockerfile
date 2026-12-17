FROM python:3.12-alpine
RUN apk add --no-cache tzdata
WORKDIR /app
COPY bwh_monitor.py .
ENV PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    TZ=Asia/Shanghai
VOLUME /data
CMD ["python", "/app/bwh_monitor.py"]
