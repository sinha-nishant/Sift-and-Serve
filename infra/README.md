# Infra: Lightsail host for the recipe site

`lightsail.yaml` is a CloudFormation stack (`recipes-lightsail`, us-east-1) that makes:

- **Instance `recipes-web`**: Lightsail `medium_3_0` (2 vCPU, 4 GB RAM, 80 GB SSD, 4 TB transfer, dual-stack IPv4 + IPv6), Ubuntu 24.04 LTS. **24 USD/month.**
- **Static IP `recipes-web-ip`**, attached to the instance. Free while attached (billed if left unattached).
- **Firewall**: TCP 22, 80, 443 open to `0.0.0.0/0` and `::/0`.

Automatic snapshots are off: they are billed per GB-month of snapshot storage.

The SSH key pair `recipes-lightsail` is **not** in the stack. `AWS::Lightsail::KeyPair` can only generate a new key (it has no public-key property), so the local public key is imported once with the CLI and the stack references it by name (`KeyPairName` parameter). The key pair is free.

The private key lives at `~/.ssh/recipes-lightsail` (public key `~/.ssh/recipes-lightsail.pub`).

## Deploy (first time)

```sh
export AWS_PROFILE=recipes AWS_REGION=us-east-1
ssh-keygen -t ed25519 -f ~/.ssh/recipes-lightsail -N "" -C recipes-lightsail   # if missing
aws lightsail import-key-pair --key-pair-name recipes-lightsail \
  --public-key-base64 "$(cat ~/.ssh/recipes-lightsail.pub)"
aws cloudformation deploy --stack-name recipes-lightsail \
  --template-file infra/lightsail.yaml \
  --parameter-overrides KeyPairName=recipes-lightsail --tags Project=recipes
```

## Update

Edit `lightsail.yaml`, then run `aws cloudformation validate-template --template-body file://infra/lightsail.yaml` and the same `deploy` command. Changing the instance name, blueprint or bundle **replaces the instance and its disk**.

## SSH

```sh
ssh -i ~/.ssh/recipes-lightsail ubuntu@184.195.232.208
```

(`aws cloudformation describe-stacks --stack-name recipes-lightsail --query 'Stacks[0].Outputs'` shows the IP and IPv6 address.)

## Delete

```sh
aws cloudformation delete-stack --stack-name recipes-lightsail
aws cloudformation wait stack-delete-complete --stack-name recipes-lightsail
aws lightsail delete-key-pair --key-pair-name recipes-lightsail
```

This permanently deletes the instance and its disk.

## Budget (`budget.yaml`, stack `recipes-budget`)

A 40 USD/month cost budget for the whole account (`recipes-monthly`). It emails at 80% and 100% of actual spend and when the month is forecast to pass 100%. AWS has no hard cap: this only warns. The email is a parameter, kept out of the repo:

```bash
aws cloudformation deploy --stack-name recipes-budget --template-file infra/budget.yaml --tags Project=recipes --parameter-overrides AlertEmail=<address>
```

## Changing the plan

`BundleId` is create-only, and the instance name is fixed, so CloudFormation can't replace the instance in place. While the server holds nothing, delete the stack and deploy again (the static IP changes). Once it holds data: snapshot it, create the larger instance from the snapshot, then move the static IP.

## Systems Manager and logs (`ssm.yaml`, stack `recipes-ssm`)

- IAM role `recipes-ssm-hybrid` (trusted by `ssm.amazonaws.com`, limited to this account): `AmazonSSMManagedInstanceCore` plus writing to the log group below.
- Log group `/recipes/app`, kept 30 days.
- The server is the hybrid managed node `mi-0fea9be0353901e48` (`recipes-web`). The SSM Agent comes preinstalled as a snap on the Lightsail Ubuntu image. It was registered with a one-use activation:

```bash
# Activation code goes straight to the server; it is never printed.
read -r ID CODE < <(aws ssm create-activation --default-instance-name recipes-web --iam-role recipes-ssm-hybrid --registration-limit 1 --expiration-date "$(date -u -v+1d +%Y-%m-%dT%H:%M:%SZ)" --query '[ActivationId,ActivationCode]' --output text)
ssh ... "sudo snap stop amazon-ssm-agent && sudo /snap/amazon-ssm-agent/current/amazon-ssm-agent -register -code '$CODE' -id '$ID' -region us-east-1 -y && sudo snap start amazon-ssm-agent"
```

- The agent keeps short-lived credentials for the role in `/root/.aws/credentials` (profile `default`, root only) and refreshes them every 30 minutes. Docker's `awslogs` log driver picks them up with no extra settings.
- Connect: Systems Manager console → Fleet Manager → `recipes-web` → Start terminal session (or `aws ssm start-session --target mi-0fea9be0353901e48` with the Session Manager plugin).
- Docker: Ubuntu's `docker.io` package.
