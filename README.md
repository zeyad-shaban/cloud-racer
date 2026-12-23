# cloud-racer — Multiplayer Tap Race Backend (ECE4307 Cloud Computing)

Case study #19: **Multiplayer Online Game State & Matchmaking Backend** — mock prototype for the ECE4307 Cloud Computing final project.

Mock game: **Tap Race** — two browser tabs join one match, mash a button for 10 seconds, the server picks the winner; scores land on a shared global leaderboard; player inventory lives in MongoDB; impossible scores are rejected with `403` (anti-cheat mock).

> Agents: read **`AGENTS.md`** and **`docs/design.md`** first. Assignment requirements: **`docs/ECE4307-Project-Guidelines.pdf`**.

## Target AWS prototype (single region, `us-east-1`)
- **Client:** web page (`app/client/index.html`) served from S3 assets
- **Server:** Flask API (`app/server/app.py`) on EC2 `game-api` behind a Cloudflare Tunnel
- **Database:** **MongoDB** (Docker on private EC2 `game-db`) — collections `players`, `leaderboard`, `matches`
- **Access:** EC2 `jump-server` (SSH only from team IP) → reach `game-api` and `game-db`
- **CI/CD:** GitHub Actions — smoke test on push + PR, deploy via AWS OIDC role (no keys)
- **Edge:** Cloudflare free plan — Tunnel, WAF, DDoS, Zero Trust + WARP agent
- **Bonus:** S3 static assets + Lambda alert on upload

## Team tracks
| Track | Owns |
|---|---|
| **P1** | AWS infra, EC2, MongoDB, mock API, IAM roles + allowed/denied proofs, failure/recovery test |
| **P2** | GitHub Actions (OIDC), Cloudflare (Tunnel/WAF/DDoS/Zero Trust/WARP), Lambda+S3 bonus, CloudWatch |
| **P3** | AWS Pricing Calculator 3-yr CAPEX/OPEX, Word implementation guide, PowerPoint deck |

## Files
- `AGENTS.md` — universal context/rules for AI agents (Claude Code, Codex, OpenCode, …)
- `docs/ECE4307-Project-Guidelines.pdf` — TA's requirements
- `docs/design.md` — pinned architecture, resources, IAM roles
- `docs/checklist.md` — every PDF requirement as a checkbox
- `evidence/` — screenshots per track (`NN-what-it-shows.png`)
- `deliverables/` — final `.pptx` and `.docx`

## Endpoints
| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Tap Race page + leaderboard (client) |
| GET | `/health` | `200 {"status":"ok"}` (smoke test + Cloudflare monitor) |
| POST | `/score` | Submit score (0..100000); impossible values → `403` + `cheat_suspected` log |
| GET | `/leaderboard` | Top 10 from MongoDB `leaderboard` |
| GET | `/players/<id>` | Coins + unlocked skins from MongoDB `players` |
| POST | `/match` | Create/join a Tap Race match (two tabs share one match) |
| POST | `/match/<id>/progress` | Share live tap count during the race (moves the opponent's car) |
| POST | `/match/<id>/submit` | Submit tap count for that match |
| GET | `/match/<id>` | Poll match state + winner |

## Ground rules
Single region build. No EKS, ElastiCache, NAT Gateway, ALB, AWS WAF, RDS, DynamoDB, WebSockets, or committed secrets.

## Run locally
Needs Docker with Compose.
```bash
docker compose up --build        # http://localhost:8080, open two tabs to race
PORT=9000 docker compose up      # use another port
docker compose down              # stop (add -v to also delete the data)
```

Backend tests need a MongoDB on `MONGO_URI` (default `mongodb://localhost:27017`):
```bash
docker run -d --rm --name test-mongo -p 127.0.0.1:27017:27017 mongo:7
python3 -m venv .venv && . .venv/bin/activate
pip install -r app/server/requirements.txt pytest
pytest app/server
docker stop test-mongo
```

## Deploy to AWS
Two images, plus the stock `mongo:7` image for the database:

| Image | Port | Environment |
|---|---|---|
| `cloud-racer-backend` (Flask + gunicorn) | 5000 | `MONGO_URI` (default `mongodb://localhost:27017`), `MONGO_DB` (default `cloudracer`) |
| `cloud-racer-frontend` (nginx: page + API proxy) | 80 | `BACKEND_URL` (default `http://backend:5000`, no trailing slash) |

**1. Build and push to ECR** (from a machine with Docker and AWS CLI access):
```bash
export AWS_REGION=us-east-1
export REGISTRY=$(aws sts get-caller-identity --query Account --output text).dkr.ecr.$AWS_REGION.amazonaws.com
aws ecr get-login-password | docker login --username AWS --password-stdin $REGISTRY

for part in backend:server frontend:client; do
  image=cloud-racer-${part%%:*}
  aws ecr create-repository --repository-name $image --tags Key=Project,Value=gamebackend   # first time only
  docker build --platform linux/amd64 -t $REGISTRY/$image:latest app/${part##*:}
  docker push $REGISTRY/$image:latest
done
```

**2. Start MongoDB on `game-db`.** The private subnet has no internet access, so install Docker and pull `mongo:7` before moving the instance there:
```bash
docker run -d --name mongo --restart always -p 27017:27017 -v mongo-data:/data/db mongo:7
```
This MongoDB has no password. `sg-db` must allow 27017 from `sg-gamesrv` only.

**3. Start both containers on `game-api`.** Its instance role needs `AmazonEC2ContainerRegistryReadOnly`. Set `AWS_REGION` and `REGISTRY` and log in to ECR as in step 1, then:
```bash
docker network create race
docker run -d --name backend --restart always --network race \
  -e MONGO_URI=mongodb://<game-db-private-ip>:27017 $REGISTRY/cloud-racer-backend:latest
docker run -d --name frontend --restart always --network race \
  -p 127.0.0.1:80:80 $REGISTRY/cloud-racer-frontend:latest
curl http://localhost/health       # {"status":"ok"}
curl http://localhost/leaderboard  # also proves the database connection
```

**4. Expose it.** Point the Cloudflare Tunnel at `http://localhost:80`. No inbound 80/443 rule is needed.

**Update:** push new images, `docker pull` them on `game-api`, `docker rm -f backend frontend`, then repeat the two `docker run` commands.

**Clean up:** terminate the instances and delete both ECR repositories (`aws ecr delete-repository --force --repository-name <name>`).
