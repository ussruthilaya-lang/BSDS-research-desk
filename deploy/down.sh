#!/usr/bin/env bash
# Tear the stack down: terminate the tagged instances, then delete the security group. Not yet run against a real account.
set -euo pipefail
cd "$(dirname "$0")"
STATE=.state
[ -e "$STATE" ] && source "$STATE"
export AWS_DEFAULT_REGION=${REGION:-${AWS_REGION:-us-east-1}}

# by tag, not only by the state file, so a half-finished up.sh leaves nothing running
IDS=$(aws ec2 describe-instances --filters Name=tag:Project,Values=research-desk \
  Name=instance-state-name,Values=pending,running,stopping,stopped --query 'Reservations[].Instances[].InstanceId' --output text)
if [ -n "$IDS" ]; then
  aws ec2 terminate-instances --instance-ids $IDS >/dev/null
  aws ec2 wait instance-terminated --instance-ids $IDS
fi
for sg in $(aws ec2 describe-security-groups --filters Name=tag:Project,Values=research-desk \
    --query 'SecurityGroups[].GroupId' --output text); do
  for _ in $(seq 1 12); do aws ec2 delete-security-group --group-id "$sg" >/dev/null 2>&1 && break; sleep 5; done
done
rm -f "$STATE"
echo "$(date -u +%FT%TZ) down done" >> sessions.log
echo "Torn down. Read the Learner Lab credit balance now and note it."
aws ec2 describe-instances --filters Name=tag:Project,Values=research-desk Name=instance-state-name,Values=pending,running \
  --query 'length(Reservations[].Instances[])' --output text
