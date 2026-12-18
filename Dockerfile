FROM python:3.12-slim AS server
LABEL org.opencontainers.image.source="https://github.com/jordanhilado/OpenHealth" \
      org.opencontainers.image.licenses="MIT"
WORKDIR /srv/openhealth
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENHEALTH_BIND=0.0.0.0 OPENHEALTH_DATA=/data OPENHEALTH_PORT=8787
COPY requirements.txt LICENSE ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 health && mkdir /data && chown health /data
COPY openhealth openhealth
USER health
VOLUME ["/data"]
EXPOSE 8787
HEALTHCHECK --interval=30s --start-period=15s --timeout=5s CMD python -c "import urllib.request as u,urllib.parse as p; from openhealth import server_origin; host=p.urlsplit(server_origin()).netloc; u.urlopen(u.Request('http://127.0.0.1:8787/healthz',headers={'Host':host}),timeout=4)"
CMD ["python", "-m", "openhealth"]

# A new Fly volume is root-owned. Prepare one private subdirectory, then drop
# privileges before loading the application. The normal image stays non-root.
FROM server AS fly
USER root
ENV OPENHEALTH_DATA=/data/vault
RUN command -v setpriv
HEALTHCHECK NONE
CMD ["sh", "-ec", "install -d -m 700 -o health /data/vault; export OPENHEALTH_ORIGIN=${OPENHEALTH_ORIGIN:-https://${FLY_APP_NAME:?}.fly.dev}; exec setpriv --reuid=health --regid=$(id -g health) --clear-groups --no-new-privs python -m openhealth"]

FROM server AS openhealth
