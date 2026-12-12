#!/usr/bin/env bash
# Bring up Research Desk on EC2 (task M8). EC2 only, two instances, no NAT gateway, load balancer, ElastiCache or RDS:
#   provider instance: the provider service only (its own machine, as in contract section 1)
#   app instance:      redis, gateway, api, board and the workers
# Needs: aws CLI with live Learner Lab credentials, the lab's key pair (default `vockey`) and its .pem file.
#
#   RD_KEY_FILE=~/Downloads/labsuser.pem deploy/up.sh
#
# Settings (environment): AWS_REGION (us-east-1), RD_KEY_NAME (vockey), RD_KEY_FILE (required), RD_APP_TYPE
# (t3.large), RD_PROVIDER_TYPE (t3.small), RD_WORKERS (4), RD_TIME_SCALE (0.1), RD_REF (main), RD_REPO_URL.
# Set RD_PUBLIC=1 for the public MCP service: adds the mcp service, per-user quotas (8 calls a minute, 10 queued) with the
# fair_user queue, and a Cloudflare quick tunnel; the tunnel address is printed. Leave it off for experiments, because the
# quotas and the fair queue would change the numbers.
set -euo pipefail
cd "$(dirname "$0")"

REGION=${AWS_REGION:-us-east-1}; export AWS_DEFAULT_REGION=$REGION
KEY_NAME=${RD_KEY_NAME:-vockey}
KEY_FILE=${RD_KEY_FILE:?set RD_KEY_FILE to the lab key .pem}
APP_TYPE=${RD_APP_TYPE:-t3.large}
PROVIDER_TYPE=${RD_PROVIDER_TYPE:-t3.small}
WORKERS=${RD_WORKERS:-4}
SCALE=${RD_TIME_SCALE:-0.1}
REF=${RD_REF:-main}
REPO=${RD_REPO_URL:-https://github.com/ussruthilaya-lang/BSDS-research-desk.git}
PUBLIC=${RD_PUBLIC:-0}
STATE=.state
SSH=(ssh -i "$KEY_FILE" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=10)

[ ! -e "$STATE" ] || { echo "$STATE exists: a stack is already up (or run deploy/down.sh)"; exit 1; }
aws sts get-caller-identity >/dev/null || { echo "no live AWS credentials: start the Learner Lab and copy its credentials"; exit 1; }
echo "$(date -u +%FT%TZ) up start" >> sessions.log
echo "Read the Learner Lab credit balance now and note it (it cannot be read from the CLI)."

MY_IP=$(curl -fsS https://checkip.amazonaws.com | tr -d '[:space:]')
AMI=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
  --query Parameter.Value --output text)
VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)

SG=$(aws ec2 create-security-group --group-name "rd-$(date +%s)" --description "research-desk" --vpc-id "$VPC" \
  --tag-specifications 'ResourceType=security-group,Tags=[{Key=Project,Value=research-desk}]' \
  --query GroupId --output text)
# the two instances talk freely to each other; only this laptop reaches ssh, the API, the board, the provider, redis
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol -1 --source-group "$SG" >/dev/null
for port in 22 8000 8001 8004 6379; do
  aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port "$port" --cidr "$MY_IP/32" >/dev/null
done

# docker, the compose plugin and the repo; the stacks are started over ssh below, once both private IPs are known
read -r -d '' USERDATA <<EOF || true
#!/bin/bash
dnf install -y docker git
systemctl enable --now docker
mkdir -p /usr/local/lib/docker/cli-plugins
curl -fsSL https://github.com/docker/compose/releases/download/v2.29.7/docker-compose-linux-x86_64 \
  -o /usr/local/lib/docker/cli-plugins/docker-compose
chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
git clone --branch $REF $REPO /opt/rd
chown -R ec2-user:ec2-user /opt/rd
touch /opt/rd-ready
EOF

launch() {  # name type
  aws ec2 run-instances --image-id "$AMI" --instance-type "$2" --key-name "$KEY_NAME" --security-group-ids "$SG" \
    --user-data "$USERDATA" --block-device-mappings 'DeviceName=/dev/xvda,Ebs={VolumeSize=20}' \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Project,Value=research-desk},{Key=Name,Value=rd-$1}]" \
    --query 'Instances[0].InstanceId' --output text
}
PROVIDER_ID=$(launch provider "$PROVIDER_TYPE")
APP_ID=$(launch app "$APP_TYPE")
printf 'REGION=%s\nSG=%s\nPROVIDER_ID=%s\nAPP_ID=%s\n' "$REGION" "$SG" "$PROVIDER_ID" "$APP_ID" > "$STATE"
aws ec2 wait instance-running --instance-ids "$PROVIDER_ID" "$APP_ID"

ip() { aws ec2 describe-instances --instance-ids "$1" --query "Reservations[0].Instances[0].$2" --output text; }
PROVIDER_PUB=$(ip "$PROVIDER_ID" PublicIpAddress); PROVIDER_PRIV=$(ip "$PROVIDER_ID" PrivateIpAddress)
APP_PUB=$(ip "$APP_ID" PublicIpAddress);           APP_PRIV=$(ip "$APP_ID" PrivateIpAddress)
printf 'PROVIDER_PUB=%s\nPROVIDER_PRIV=%s\nAPP_PUB=%s\nAPP_PRIV=%s\n' "$PROVIDER_PUB" "$PROVIDER_PRIV" "$APP_PUB" "$APP_PRIV" >> "$STATE"

wait_ready() {  # public ip: ssh answers and user-data has finished
  for _ in $(seq 1 60); do "${SSH[@]}" "ec2-user@$1" test -e /opt/rd-ready 2>/dev/null && return 0; sleep 10; done
  echo "instance $1 not ready after 10 minutes"; return 1
}
wait_ready "$PROVIDER_PUB"; wait_ready "$APP_PUB"

# one override per machine: environment beats env_file, so these win over config/compose.env
"${SSH[@]}" "ec2-user@$PROVIDER_PUB" "cd /opt/rd && cat > aws.override.yml <<'Y'
services:
  provider:
    environment: {RD_REDIS_URL: 'redis://$APP_PRIV:6379/0', RD_TIME_SCALE: '$SCALE'}
Y
sudo docker compose -f docker-compose.yml -f aws.override.yml up -d --build --no-deps provider"
GATEWAY_EXTRA=""; SERVICES="redis api gateway board worker"
if [ "$PUBLIC" = 1 ]; then
  GATEWAY_EXTRA=", RD_QUEUE_POLICY: 'fair_user', RD_USER_CALLS_PER_MIN: '8', RD_USER_QUEUE_MAX: '10'"
  SERVICES="$SERVICES mcp"
fi
"${SSH[@]}" "ec2-user@$APP_PUB" "cd /opt/rd && cat > aws.override.yml <<'Y'
services:
  api:     {environment: {RD_PROVIDER_URL: 'http://$PROVIDER_PRIV:8001', RD_TIME_SCALE: '$SCALE'}}
  gateway: {environment: {RD_PROVIDER_URL: 'http://$PROVIDER_PRIV:8001', RD_TIME_SCALE: '$SCALE'$GATEWAY_EXTRA}}
  board:   {environment: {RD_PROVIDER_URL: 'http://$PROVIDER_PRIV:8001', RD_TIME_SCALE: '$SCALE'}}
  worker:  {environment: {RD_PROVIDER_URL: 'http://$PROVIDER_PRIV:8001', RD_TIME_SCALE: '$SCALE'}}
Y
sudo docker compose -f docker-compose.yml -f aws.override.yml up -d --build --scale worker=$WORKERS $SERVICES"

for url in "http://$APP_PUB:8000" "http://$APP_PUB:8004" "http://$PROVIDER_PUB:8001"; do
  for _ in $(seq 1 30); do curl -fsS -m 3 "$url/health" >/dev/null 2>&1 && break; sleep 5; done
  curl -fsS -m 3 "$url/health" >/dev/null || { echo "not healthy: $url"; exit 1; }
done
TUNNEL=""
if [ "$PUBLIC" = 1 ]; then
  # a Cloudflare quick tunnel to the mcp service, as a container on the Compose network; its address appears in its log
  # Cloudflare answers 429 now and then when it is asked for a quick tunnel (seen once in the first real run), so try again
  TUNNEL=$("${SSH[@]}" "ec2-user@$APP_PUB" 'NET=$(sudo docker inspect rd-mcp-1 -f "{{range \$k, \$v := .NetworkSettings.Networks}}{{\$k}}{{end}}")
    for try in 1 2 3 4 5 6; do
      sudo docker rm -f rd-tunnel >/dev/null 2>&1
      sudo docker run -d --name rd-tunnel --network "$NET" cloudflare/cloudflared:latest tunnel --no-autoupdate --url http://mcp:8003 >/dev/null
      sleep 15
      u=$(sudo docker logs rd-tunnel 2>&1 | grep -o "https://[a-z0-9-]*\.trycloudflare\.com" | head -1)
      [ -n "$u" ] && echo "$u" && exit 0
      sleep 20
    done
    exit 1') || { echo "no tunnel address after six tries"; exit 1; }
  HOST=${TUNNEL#https://}
  # the server answers only localhost until it knows its public hostname (DNS-rebinding guard)
  "${SSH[@]}" "ec2-user@$APP_PUB" "cd /opt/rd && cat >> aws.override.yml <<'Y'
  mcp:     {environment: {RD_PUBLIC_HOST: '$HOST', RD_TIME_SCALE: '$SCALE'}}
Y
sudo docker compose -f docker-compose.yml -f aws.override.yml up -d --no-deps mcp"
  for _ in $(seq 1 20); do curl -fsS -m 5 "$TUNNEL/health" >/dev/null 2>&1 && break; sleep 3; done
  curl -fsS -m 5 "$TUNNEL/health" >/dev/null || { echo "tunnel not answering: $TUNNEL"; exit 1; }
fi
echo "$(date -u +%FT%TZ) up done" >> sessions.log
cat <<EOF

stack is up (time scale $SCALE, $WORKERS workers)
  api       http://$APP_PUB:8000
  board     http://$APP_PUB:8004
  provider  http://$PROVIDER_PUB:8001
  redis     redis://$APP_PUB:6379/0
  ssh       ssh -i $KEY_FILE ec2-user@$APP_PUB
${TUNNEL:+  mcp       $TUNNEL/mcp/u/YOURHANDLE   (add as a custom connector in Claude Desktop)
}Tear it down with deploy/down.sh when the run is over.
EOF
