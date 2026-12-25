# Checklist — PDF deliverable steps

## Part A — Presentation (.pptx, 12-15 slides, 10 min)
- [x] Cloud value & models (public, PaaS/IaaS, virtualization/container layer)
- [x] Architecture diagram + network, compute, datastore resources
- [x] Full security design across course domains
- [x] On-prem vs cloud + 3-year CAPEX vs OPEX (AWS Pricing Calculator)
- [x] Shared Responsibility Model
- [x] Cloud-native principles: statelessness, loose coupling, horizontal scaling, design for failure
- [x] Application lifecycle: plan, build, test, deploy, monitor, optimize

## Part B — Implementation guide (.docx, screenshots per step)
- [x] Step 1: roles defined, IAM users/groups + scoped policies, allowed + denied screenshots, no root/keys, $5 budget alert
- [x] Step 2: architecture + mock Client / Server / DB, Jump Server, connectivity screenshots
- [x] Step 3: GitHub Actions on push + PR, smoke test, successful runs + test output
- [x] Step 4: Cloudflare WAF + DDoS + agent-based (WARP) active + tested screenshots
- [x] Step 5: test requests, CloudWatch metrics/logs, failure-recovery evidence, test leftovers removed
- [ ] Step 5: full cleanup proof ($0 bill), after the demo
- [x] Bonus: Lambda + S3 alert (optional, only if base done)
- [x] Bonus: Post-quantum decryption (ML-KEM-768 encrypted login)

## Evidence naming
`evidence/p1|p2|p3/NN-what-it-shows.png` (mask account IDs)
