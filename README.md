# cloud-racer — Multiplayer Tap Race Backend (ECE4307 Cloud Computing)

Case study #19: **Multiplayer Online Game State & Matchmaking Backend** — mock prototype for the ECE4307 Cloud Computing final project.

Mock game: **Tap Race** — two browser tabs join one match, mash a button for 10 seconds, the server picks the winner; scores land on a shared global leaderboard; player inventory lives in MongoDB; taps that are too high or arrive faster than a person could tap are rejected with `403` (anti-cheat mock). Login and sign-up credentials are encrypted in the browser with ML-KEM-768 + AES-256-GCM (post-quantum) before they reach the server.

> Agents: read **`AGENTS.md`** and **`docs/design.md`** first. Assignment requirements: **`docs/ECE4307-Project-Guidelines.pdf`**.

## Target AWS prototype (single region, `us-east-1`)
- **Client:** web page (`app/client/index.html`) served from S3 assets
- **Server:** Flask API (`app/server/app.py`) on EC2 `game-api` behind a Cloudflare Tunnel
- **Database:** **MongoDB** (Docker on private EC2 `game-db`) — collections `players`, `leaderboard`, `matches`
- **Access:** EC2 `jump-server` (SSH only from team IP) → reach `game-api` and `game-db`
- **CI/CD:** GitHub Actions — smoke test on push + PR, deploy via AWS OIDC role (no keys)
- **Edge:** Cloudflare free plan — Tunnel, WAF, DDoS, Zero Trust + WARP agent
- **Bonus:** S3 static assets + Lambda alert on upload; post-quantum login/register (ML-KEM-768)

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
| GET | `/leaderboard` | Top 10 from MongoDB `leaderboard` |
| GET | `/auth/pqc-key` | Server's ML-KEM-768 public key for the encrypted login form |
| POST | `/auth/register`, `/auth/login` | `{pqc:{alg, ct, iv, data}}` → login token, sent as `Authorization: Bearer <token>` |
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
One CloudFormation stack (`infra/aws/template.yaml`) builds everything: network, three servers, S3, ECR, IAM users and groups, the GitHub deploy role, the upload alert, monitoring and the budget.

**1. Create the stack.** Needs Docker, GitHub CLI and AWS CLI v2:
```bash
aws login                                   # temporary credentials, no access keys
SUFFIX=<something-unique> infra/aws/up.sh   # run it again after changing the template
```
SSH to the jump server is only open to the address you run this from. Set `TEAM_CIDR` to use another one.

**2. Connect GitHub.** Save the `DeployRoleArn` output as the repository secret `AWS_DEPLOY_ROLE_ARN`.

**3. Deploy.** Every push to `main` runs the tests, pushes both images to ECR and updates `game-api`. If the new version is unhealthy, the server goes back to the previous one.

**Find the public address.** Without a Cloudflare account, the tunnel gets a free `trycloudflare.com` address that changes when it restarts. On `game-api`: `sudo docker logs tunnel 2>&1 | grep trycloudflare.com`. To use your own domain, save its tunnel token in `/opt/cloud-racer/tunnel.token` and run `sudo docker rm -f tunnel` before the next deployment.

**Reach the servers** through the jump server:
```bash
ssh-add ~/.ssh/gamebackend
ssh -J ec2-user@<JumpServerIp> ec2-user@10.0.2.10   # game-db
```

**Clean up.** Deletes everything, including all game data:
```bash
SUFFIX=<same> infra/aws/down.sh
```
