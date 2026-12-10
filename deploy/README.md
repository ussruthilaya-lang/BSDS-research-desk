# AWS bring-up and teardown (M8)

EC2 only: two instances, no NAT gateway, load balancer, ElastiCache or RDS.

| Instance | Runs |
|---|---|
| provider (`t3.small`) | the provider service only, on its own machine |
| app (`t3.large`) | redis, gateway, api, board and the workers (`RD_WORKERS`, default 4) |

```bash
export RD_KEY_FILE=~/Downloads/labsuser.pem   # the Learner Lab key pair (`vockey`)
deploy/up.sh      # about 10 minutes; prints the API, board, provider and redis addresses
# run an experiment from this laptop against the printed addresses, for example
#   python -m harness.replay workload.json --run-id ... --api http://APP:8000 --provider http://PROVIDER:8001 --redis redis://APP:6379/0
deploy/down.sh    # terminates every instance tagged Project=research-desk, then deletes the security group
```

- **Access.** The security group lets only this laptop's IP reach ssh, the API (8000), the provider (8001), the board
  (8004) and Redis (6379, no password, so keep it that way). The two instances reach each other freely.
- **Credits.** The Learner Lab balance cannot be read from the CLI. Read it in the lab page before `up.sh` and after
  `down.sh` and write both in `docs/project-management/LOG.md`. `deploy/sessions.log` (not committed) records the times.
- **E4 on this stack.** `python -m experiments.e4.aws --out results/e4/e4_aws_<date>.csv --leases on --lease-ms 10000
  --seeds 0` (with `RD_KEY_FILE` set) runs the crash-recovery points over ssh on the two instances; it reads
  `deploy/.state`, makes no AWS call, and `--dry-run` prints the commands. Run it last, with nothing else on the stack. The driver rewrites `aws.override.yml` for every point,
  so the public service's quotas (`RD_PUBLIC=1`) are not in force during an E4 point.

- **Public MCP service.** `RD_PUBLIC=1 deploy/up.sh` also starts the `mcp` service, sets per-user quotas (8 calls a minute,
  10 queued) with the `fair_user` queue, and starts a Cloudflare quick tunnel; it prints `https://….trycloudflare.com/mcp/u/YOURHANDLE`
  to add as a custom connector in Claude Desktop. Leave it off for experiments: the quotas and the fair queue change the numbers.
  Cloudflare answers 429 now and then when it is asked for a quick tunnel, so the script tries up to six times. The address
  changes every time the stack is brought up, and the tunnel has no uptime guarantee.
- **Status.** First real run 2026-12-09 (Learner Lab, us-east-1): `up.sh` found one bug (the repo was cloned by root, so
  `ec2-user` could not write the override file; fixed with a `chown` in user-data), then brought both instances up and
  healthy from nothing; `down.sh` removed everything. It launches two billable instances, so read it before you run it.
