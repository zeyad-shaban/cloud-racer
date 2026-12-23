#!/bin/bash
# Runs on game-api: deploy.sh <git commit>. Goes back to the previous version if the new one is unhealthy.
set -euo pipefail
cd /opt/cloud-racer
set -a; . ./deploy.env; set +a

start() {
  docker rm -f backend frontend >/dev/null 2>&1 || true
  docker network inspect race >/dev/null 2>&1 || docker network create race >/dev/null
  local logs=(--log-driver awslogs --log-opt "awslogs-group=$LOG_GROUP")
  docker run -d --name backend --restart always --network race --env-file backend.env \
    "${logs[@]}" --log-opt awslogs-stream=backend "$REGISTRY/cloud-racer-backend:$1" >/dev/null
  docker run -d --name frontend --restart always --network race -p 127.0.0.1:80:80 \
    "${logs[@]}" --log-opt awslogs-stream=frontend "$REGISTRY/cloud-racer-frontend:$1" >/dev/null
}

healthy() { # /leaderboard also proves the database connection
  for _ in $(seq 20); do
    curl -fsS -m 5 http://127.0.0.1/health && curl -fsS -m 5 http://127.0.0.1/leaderboard && return
    sleep 3
  done 2>/dev/null
  return 1
}

start_tunnel() { # with a token: your own Cloudflare domain. Without: a free trycloudflare.com address.
  local args=(--url http://frontend:80)
  [ -s tunnel.token ] && args=(run --token "$(cat tunnel.token)")
  docker run -d --name tunnel --restart always --network race \
    cloudflare/cloudflared:latest tunnel --no-autoupdate "${args[@]}" >/dev/null
}

aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY" 2>/dev/null
docker pull -q "$REGISTRY/cloud-racer-backend:$1" >/dev/null
docker pull -q "$REGISTRY/cloud-racer-frontend:$1" >/dev/null

previous=$(cat current 2>/dev/null || true)
start "$1"
if healthy; then
  echo "$1" > current
  docker container inspect tunnel >/dev/null 2>&1 || start_tunnel
  docker image prune -af >/dev/null
  echo; echo "Deployed $1"
else
  echo "New version is unhealthy"; docker logs --tail 20 backend || true
  [ -n "$previous" ] && start "$previous" && echo "Rolled back to $previous"
  exit 1
fi
