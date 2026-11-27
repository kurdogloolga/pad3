# syntax=docker/dockerfile:1
# Web interface (static files from lab2 served by nginx). Not a business microservice.
# Build context: the repository root, e.g.
#   docker build -f pad_3/docker/frontend/Dockerfile -t learn-platform/frontend:1.0 .

# Official nginx build that runs as the unprivileged "nginx" user (UID 101) and listens on 8080.
FROM nginxinc/nginx-unprivileged:1.27-alpine

COPY pad_3/docker/frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY pad_2/frontend/public /usr/share/nginx/html

EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
