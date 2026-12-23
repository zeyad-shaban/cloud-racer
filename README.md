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
| POST | `/match/<id>/submit` | Submit tap count for that match |
| GET | `/match/<id>` | Poll match state + winner |

## Ground rules
Single region build. No EKS, ElastiCache, NAT Gateway, ALB, AWS WAF, RDS, DynamoDB, WebSockets, or committed secrets.
