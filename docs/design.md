# Design — Multiplayer Game Backend (case study #19)

Requirements live in `docs/ECE4307-Project-Guidelines.pdf`. Case study text is pasted in `AGENTS.md` (source sheet linked there).

## Story (slides: full target architecture; build: single-region prototype)
- Target: game-server fleet (compute-optimized VMs, 60-tick match sessions) across multi-region clusters in us-east-1 + eu-west-1; K8s microservices for matchmaking/lobbies/friends/in-app purchases; Redis sorted sets for global leaderboards; NoSQL for inventories; Cloudflare DDoS shield + server-side anti-cheat.
- Prototype: single-region (us-east-1) mock proving IAM least privilege, 3-tier data flow (client -> API -> MongoDB), jump-server access, GitHub Actions CI/CD, Cloudflare zero-trust protections, monitoring + cleanup.
- Mock game: **Tap Race** — two browser tabs join one match via `POST /match`, both submit tap counts for a 10s round, `GET /match/<id>` polling returns both scores + winner. Shared global leaderboard, player inventory, anti-cheat `403` on impossible or too-fast taps. Bonus: finished matches get a receipt encrypted with AES-256-GCM under a key wrapped with ML-KEM-768; `GET /match/<id>/receipt` decrypts it. No WebSockets, no real game engine.

## Resources (build)
| Resource | Name | Notes |
|---|---|---|
| VPC | `gamebackend-vpc` | 10.0.0.0/16, public subnet 10.0.1.0/24, private subnet 10.0.2.0/24, IGW, **no NAT** |
| Security group | `sg-jump` / `sg-gamesrv` / `sg-db` | 22 to jump only from team IP; 22 to `game-api` only from `sg-jump`; 5000 from `sg-gamesrv`; 27017 to `game-db` only from `sg-gamesrv`; no 80/443 inbound (Tunnel is outbound) |
| EC2 | `jump-server` | t3.micro, public subnet, public IP — SSH jump host |
| EC2 | `game-api` | t3.micro, public subnet, Flask + nginx, `cloudflared` tunnel (no public inbound on 80/443) |
| EC2 | `game-db` | t3.micro, **private subnet**, MongoDB 7 in Docker on 27017, no public IP |
| MongoDB | db `cloudracer` | collections `players`, `leaderboard`, `matches` (`pymongo`, port 27017) |
| S3 | `gamebackend-assets-<initials>` | client `index.html` + images |
| Lambda | `gamebackend-alert` | S3 `ObjectCreated` -> SNS/email alert (BONUS) |

Free-tier note: 3× `t3.micro` fits old free tier (750 h) and the credit-based Free plan. No NAT means `game-db` has no internet — install Docker/MongoDB before private placement or use a quick temporary egress only if needed; do NOT leave a NAT Gateway running.

## IAM roles / users (least privilege demo)
| Role | Group | Allowed | Denied proof |
|---|---|---|---|
| Game API Dev (p1) | `group-gameapi-dev` | S3 `GetObject/PutObject` on assets bucket, CloudWatch logs write, SSM/SSH to `game-api` | `ec2:RunInstances` denied |
| LiveOps / Frontend (p2) | `group-liveops` | S3 `GetObject` on assets bucket, `cloudwatch:GetMetricData` | `s3:DeleteBucket` / `iam:CreateUser` denied |
| DBA / Jump (p3) | `group-dba` | `ssm:StartSession` or SSH via jump to `game-db` only | `ec2:TerminateInstances` denied |
- Setup: admin IAM user for building + one OIDC role for GitHub Actions (`github-actions-deploy`). Root: MFA only, billing. Budget alert **$5**.

## Tags
`Project=gamebackend`, `Owner=p1|p2|p3`

## Ownership
- P1: AWS infra (VPC/EC2/MongoDB), mock API, IAM roles, failure/recovery test.
- P2: GitHub Actions (OIDC), Cloudflare (Tunnel, WAF, DDoS, Zero Trust, WARP), Lambda+S3 bonus, CloudWatch.
- P3: AWS Pricing Calculator (3-yr CAPEX vs OPEX, us-east-1 + eu-west-1), Word guide, PPTX.
