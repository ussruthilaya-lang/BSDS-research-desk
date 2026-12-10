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
  `deploy/.state`, makes no AWS call, and `--dry-run` prints the commands. Run it last, with nothing else on the stack.
- **No tunnel yet.** The Cloudflare quick tunnel for the MCP server (task M8, second half) is not here; it waits for T12.
- **Status.** Syntax-checked only (`tests/test_deploy_scripts.py`). Not run against a real account: the first lab
  session is the test. Read `up.sh` once first; it launches two billable instances.
