FROM python:3.12-slim
WORKDIR /srv/openhealth
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENHEALTH_BIND=0.0.0.0 OPENHEALTH_DATA=/data OPENHEALTH_PORT=8787
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 health && mkdir /data && chown health /data
COPY openhealth openhealth
USER health
VOLUME ["/data"]
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os,urllib.request as u,urllib.parse as p; host=p.urlsplit(os.getenv('OPENHEALTH_ORIGIN','http://127.0.0.1:8787')).netloc; u.urlopen(u.Request('http://127.0.0.1:8787/healthz',headers={'Host':host}),timeout=4)"
CMD ["python", "-m", "openhealth"]
