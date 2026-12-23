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
| POST | `/score` | Submit score (0..100000, login); impossible values → `403` + `cheat_suspected` log |
| GET | `/leaderboard` | Top 10 from MongoDB `leaderboard` |
| POST | `/auth/register`, `/auth/login` | `{username, password}` → login token, sent as `Authorization: Bearer <token>` |
| POST | `/auth/logout` | End the session |
| GET | `/me` | Own profile (login) |
| PUT | `/me/avatar` | Upload a profile picture as form field `file` (login) |
| GET | `/skins` | Car skins and prices |
| POST | `/me/skins` | Buy a skin with coins: `{skin}` (login) |
| PUT | `/me/skin` | Use a skin you own: `{skin}` (login) |
| GET | `/players/<id>/avatar` | Profile picture, read from the private S3 bucket |
| GET | `/players/<id>` | Coins + owned skins from MongoDB `players` |
| POST | `/match` | Create/join a Tap Race match (login; two tabs share one match) |
| POST | `/match/<id>/progress` | Share live tap count during the race (moves the opponent's car) |
| POST | `/match/<id>/submit` | Submit tap count for that match |
| GET | `/match/<id>` | Poll match state + winner |

## Ground rules
Single region build. No EKS, ElastiCache, NAT Gateway, ALB, AWS WAF, RDS, DynamoDB, WebSockets, or committed secrets.

## Run locally
Needs Docker with Compose. All settings live in `.env` (never committed); this creates it with fresh keys:
```bash
sed -e "s/^AWS_ACCESS_KEY_ID=$/&GK$(openssl rand -hex 16)/" \
    -e "s/^AWS_SECRET_ACCESS_KEY=$/&$(openssl rand -hex 32)/" \
    -e "s/^GARAGE_RPC_SECRET=$/&$(openssl rand -hex 32)/" .env.example > .env

docker compose up --build        # http://localhost:8080
docker compose down              # stop (add -v to also delete the data)
```
Each tab has its own login, so open two tabs with two accounts to race yourself.

Locally, profile pictures go to [Garage](https://garagehq.deuxfleurs.fr), an S3-compatible store that creates its bucket and key from `.env`. The backend uses the normal AWS SDK, so moving to AWS S3 only changes `.env`.

Backend tests, with the stack running:
```bash
docker compose run --rm -u 0 -v "$PWD/app/server:/src" -w /src backend \
  sh -c "pip install -q pytest && python -m pytest -q -p no:cacheprovider"
```

## Deploy to AWS
Two images, plus the stock `mongo:7` image for the database:

| Image | Port | Environment |
|---|---|---|
| `cloud-racer-backend` (Flask + gunicorn) | 5000 | The backend and image storage sections of `.env.example` |
| `cloud-racer-frontend` (nginx: page + API proxy) | 80 | `BACKEND_URL` (default `http://backend:5000`, no trailing slash), `MAX_UPLOAD_MB` (default 11) |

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

**3. Create the S3 bucket and give `game-api` access through IAM.** No AWS keys are stored anywhere:
- Create a bucket in `us-east-1` and keep "Block all public access" on. The backend serves the pictures.
- Put the bucket name in `infra/policies/game-api-avatars.json` and create an IAM policy from it. It only allows reading and writing `avatars/*`.
- Create an EC2 role with that policy plus `AmazonEC2ContainerRegistryReadOnly`, and attach it to `game-api`.
- Let containers use the role: `aws ec2 modify-instance-metadata-options --instance-id <id> --http-tokens required --http-put-response-hop-limit 2`

On `game-api`, create `backend.env`:
```
MONGO_URI=mongodb://<game-db-private-ip>:27017
S3_REGION=us-east-1
S3_BUCKET=<your-bucket>
```
Leaving out `S3_ENDPOINT_URL` selects AWS S3, and leaving out the AWS keys selects the IAM role.

**4. Start both containers on `game-api`.** Set `AWS_REGION` and `REGISTRY` and log in to ECR as in step 1, then:
```bash
docker network create race
docker run -d --name backend --restart always --network race \
  --env-file backend.env $REGISTRY/cloud-racer-backend:latest
docker run -d --name frontend --restart always --network race \
  -p 127.0.0.1:80:80 $REGISTRY/cloud-racer-frontend:latest
curl http://localhost/health       # {"status":"ok"}
curl http://localhost/leaderboard  # also proves the database connection
```

**5. Expose it.** Point the Cloudflare Tunnel at `http://localhost:80`. No inbound 80/443 rule is needed.

**Update:** push new images, `docker pull` them on `game-api`, `docker rm -f backend frontend`, then repeat the two `docker run` commands.

**Clean up:** terminate the instances, empty and delete the S3 bucket, and delete both ECR repositories (`aws ecr delete-repository --force --repository-name <name>`).
