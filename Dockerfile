FROM python:3.12-slim
WORKDIR /app
COPY --chown=10001:10001 server.py index.html /app/
RUN mkdir /data && chown 10001:10001 /data
USER 10001:10001
ENV CLEANING_HOST=0.0.0.0 PORT=8765 CLEANING_DB_PATH=/data/orders.sqlite3
EXPOSE 8765
CMD ["python", "server.py"]
