# Infra: Lightsail host for the recipe site

`lightsail.yaml` is a CloudFormation stack (`recipes-lightsail`, us-east-1) that makes:

- **Instance `recipes-web`**: Lightsail `medium_3_0` (2 vCPU, 4 GB RAM, 80 GB SSD, 4 TB transfer, dual-stack IPv4 + IPv6), Ubuntu 24.04 LTS. **24 USD/month.**
- **Static IP `recipes-web-ip`**, attached to the instance. Free while attached (billed if left unattached).
- **Firewall**: TCP 80 and 443 open to `0.0.0.0/0` and `::/0`. Port 22 is closed (since 2026-12-07, #39): the server is reached only through Systems Manager (below).

Automatic snapshots are off: they are billed per GB-month of snapshot storage.

The SSH key pair `recipes-lightsail` is **not** in the stack. With port 22 closed it is unused, but the stack still names it (Lightsail has no API to change an instance's key pair, so it was left as is). `AWS::Lightsail::KeyPair` can only generate a new key (it has no public-key property), so the local public key is imported once with the CLI and the stack references it by name (`KeyPairName` parameter). The key pair is free.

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

## Shell access

No SSH (port 22 is closed). Use Session Manager:

```sh
aws ssm start-session --target mi-0fea9be0353901e48   # needs the Session Manager plugin; or Fleet Manager in the console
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

## Email sending (`ses.yaml`, stack `recipes-ses`)

The SES domain identity `sinhanishant.com` sends Supabase Auth emails (sign-up confirmation, password reset). It uses Easy DKIM with 2048-bit keys, and the configuration set `recipes-auth-emails` (reputation metrics, account-level suppression of bounces and complaints). The bounce (MAIL FROM) domain is `mail.sinhanishant.com`, so the root domain's MX and SPF records stay with Mailgun. The DNS records to publish are the stack's outputs:

```bash
aws cloudformation deploy --stack-name recipes-ses --template-file infra/ses.yaml --tags Project=recipes
aws cloudformation describe-stacks --stack-name recipes-ses --query 'Stacks[0].Outputs[].OutputValue' --output text
```

New accounts start in the SES sandbox, where SES delivers only to verified addresses (200 a day). Contributors' sign-ups need production access, which is requested separately.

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

- The agent keeps short-lived credentials for the role in `/root/.aws/credentials` (profile `default`, root only) and refreshes them every 30 minutes. Docker's `awslogs` log driver is **not** used: dockerd reads them once at start and fails with `ExpiredTokenException` about an hour later (#64). The CloudWatch agent ships the logs instead (Monitoring, below).
- Connect: Systems Manager console → Fleet Manager → `recipes-web` → Start terminal session (or `aws ssm start-session --target mi-0fea9be0353901e48` with the Session Manager plugin).
- Docker: Ubuntu's `docker.io` package.

The role may also call `cloudwatch:PutMetricData`, only for the namespace `Recipes` (condition `cloudwatch:namespace`, the `MetricNamespace` parameter), for the certificate metric.

The role also lets the server pull the app image from the `recipes` ECR repository and read its `.env` from Parameter Store: `ssm:GetParametersByPath` on `/recipes/prod` only (the `ParameterPath` parameter; `/recipes/dev` before launch on 2026-12-07), and `kms:Decrypt` with the AWS managed key `aws/ssm`, only through Parameter Store. `AmazonSSMManagedInstanceCore` allows `ssm:GetParameter(s)` on every name, so an explicit Deny blocks reading the other environment: anything under `/recipes/dev` now, and under `/recipes/prod` while the path was `/recipes/dev`.

```bash
aws cloudformation deploy --stack-name recipes-ssm --template-file infra/ssm.yaml --capabilities CAPABILITY_NAMED_IAM --tags Project=recipes --parameter-overrides ParameterPath=/recipes/prod
# ParameterPath must match PARAMETER_PATH in ops/settings.sh
```

## Deploys from GitHub Actions (`deploy.yaml`, stack `recipes-deploy`)

- **ECR repository `recipes`** (`682933273948.dkr.ecr.us-east-1.amazonaws.com/recipes`): one image per commit, tagged with the full commit SHA, tags immutable, scanned on push (basic scanning, free). A lifecycle rule keeps the last 10 images. Storage is 0.10 USD/GB-month; each image is about 130 MB compressed, so 10 images cost about 0.13 USD/month.
- **IAM OIDC provider** for `token.actions.githubusercontent.com` (audience `sts.amazonaws.com`). One per account: reuse it for any other GitHub workflow.
- **IAM role `recipes-github-deploy`** (`arn:aws:iam::682933273948:role/recipes-github-deploy`): only a workflow on this repo's `main` branch can assume it (`sub` = `repo:sinha-nishant@46798485/Sift-and-Serve@1485589028:ref:refs/heads/main`: the repo uses GitHub's immutable subjects, with owner and repository ids, so a recreated repo can't use it, and a rename needs this updated (the repo was renamed from Recipes to Sift-and-Serve on 2026-12-11; its id, 1485589028, is the same); GitHub environments would change the `sub`, so the workflow uses none). It can push to the `recipes` repository, send the `recipes-deploy` document to `mi-0fea9be0353901e48` only, and read command results. No access keys exist; the ARN is in `.github/workflows/deploy.yml` because it is not a secret.
- **Systems Manager document `recipes-deploy`**: one parameter, `Sha` (must match `^[0-9a-f]{40}$`, so nothing else can be injected into the shell). It pulls `recipes:<Sha>` from ECR, copies the image's `/app/ops` out to a temporary folder and runs `ops/deploy.sh <Sha>` from it, so every commit deploys with its own scripts (see `ops/README.md`). Updates make a new document version; the workflow always sends `$LATEST`.

```bash
aws cloudformation deploy --stack-name recipes-deploy --template-file infra/deploy.yaml --capabilities CAPABILITY_NAMED_IAM --tags Project=recipes
```

Deploy `recipes-deploy` before `recipes-ssm` the first time (the server's pull rights name its repository).

## Monitoring (`monitoring.yaml`, stack `recipes-monitoring`; spec §13)

| Resource | What |
|---|---|
| SNS topic `recipes-alerts` | Emails the Author (subscription to the `AlertEmail` parameter, never stored in the repo). The subscription only works after its confirmation link is clicked. Not encrypted: CloudWatch can't publish to a topic encrypted with the AWS managed key, and the alerts hold nothing secret. |
| Route 53 health check `recipes-health-<FullyQualifiedDomainName>` (`recipes-health-www.sinhanishant.com` since the cut-over) | HTTPS, SNI on, `https://<FullyQualifiedDomainName>/recipes/api/health` on port 443, every 30 s from Route 53's checkers, unhealthy after 3 failures in a row. The endpoint answers 200 only when the database is reachable. `FullyQualifiedDomainName` is `www.sinhanishant.com` since the cut-over on 2026-12-07, matching `SITE_HOSTNAME` in `ops/settings.sh`. |
| CloudWatch alarm `recipes-site-down` | `AWS/Route53` `HealthCheckStatus` minimum < 1 for 2 of 2 minutes. Missing data counts as down. Emails on ALARM and on OK. |
| CloudWatch alarm `recipes-certificate-expiring` | `Recipes` `CertificateDaysLeft` (no dimensions) minimum ≤ 7 (`CertificateDaysLeftThreshold`) in 2 of 2 one-day periods. **Missing data counts as breaching**: if the server stops reporting for two days (server down, timer or credentials broken), the Author is told, because otherwise an expiring certificate would go unnoticed. Two periods rather than one so a run a few hours late doesn't alarm. Certbot renews at 30 days left, so this firing means renewal has been failing for over three weeks. Emails on ALARM and on OK. |
| Lightsail alarm `recipes-web-low-burst-capacity` | `BurstCapacityPercentage` of `recipes-web` ≤ 20% (`BurstCapacityPercentThreshold`) for 3 of 3 five-minute periods; emails on ALARM and OK. Lightsail metrics aren't in CloudWatch and Lightsail alarms can't send to SNS: they email the region's **Lightsail Email contact method**, which CloudFormation can't create, so `lightsail-contact.sh` makes it. A new instance starts with no burst capacity and gains about 4 points an hour, so expect one alarm (and OK) after a rebuild. |

The server's half is in `ops/` (see `ops/README.md`): the CloudWatch agent ships the app's journald entries to `/recipes/app`, and a daily timer publishes `CertificateDaysLeft`.

Deploy (first time: the contact method first, then click both confirmation emails, SNS's and Lightsail's):

```bash
infra/lightsail-contact.sh <address>      # once; Lightsail emails a verification link
aws cloudformation deploy --stack-name recipes-monitoring --template-file infra/monitoring.yaml --tags Project=recipes --parameter-overrides AlertEmail=<address>
```

Later updates keep the address with `--parameter-overrides AlertEmail=<address>` again (or `ParameterKey=AlertEmail,UsePreviousValue=true` with `update-stack`).

Test the certificate alarm by raising the threshold above the days left, then restoring it (each change sends an email once the subscription is confirmed). CloudWatch evaluates this one-day-period alarm only about once an hour: on 2026-12-07 the first evaluation after creating it came 62 minutes later, so allow up to an hour for each state change.

```bash
aws cloudformation deploy ... --parameter-overrides AlertEmail=<address> CertificateDaysLeftThreshold=365   # ALARM
aws cloudformation deploy ... --parameter-overrides AlertEmail=<address> CertificateDaysLeftThreshold=7     # back to OK
```

**Cost** (us-east-1 list prices, checked 2026-12-07 with the Price List API): the health check is 0.50 USD basic plus 1.00 USD for HTTPS if Route 53 counts the Lightsail IP as an AWS endpoint (the first 50 basic AWS-endpoint checks are free), or 0.75 + 2.00 USD if it counts as non-AWS: **1.00 to 2.75 USD/month** (not confirmed which; the first bill will show). Two CloudWatch alarms at 0.10 USD and one custom metric at 0.30 USD (all inside CloudWatch's always-free 10 alarms and 10 metrics). SNS email: the first 1,000 a month are free. Lightsail alarms: no separate charge listed. Logs: 0.50 USD/GB ingested, 0.03 USD/GB-month stored, after the always-free 5 GB.

### Logs: the CloudWatch agent on a hybrid node

The agent runs on the server in on-premises mode (`amazon-cloudwatch-agent-ctl -a fetch-config -m onPremise`), reads journald directly (its `logs.logs_collected.journald` input, agent 1.300070.0 or later) and signs in with the **Systems Manager role's temporary credentials**: `common-config.toml` points `shared_credential_file` at `/root/.aws/credentials` (profile `default`), which the SSM Agent refreshes every 30 minutes, and the Region comes from `/root/.aws/config` beside it. So there is no IAM user and no access key (#63 dropped). Each event is the journald entry as JSON (`body.MESSAGE` is the log line; Logs Insights can filter on any field). Route 53's successful health checks (about 30 a minute) are dropped on the server to keep the volume down; failed ones are kept.

Docs used:
- CloudWatch agent on premises (download, signature check, `common-config.toml`): https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/install-CloudWatch-Agent-on-premise.html and https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/verify-CloudWatch-Agent-Package-Signature.html
- The journald input (`collect_list`, `matches`, `filters`, `priority`): https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Agent-Configuration-File-Details.html
- Using the SSM Agent's temporary credentials on a hybrid node: https://repost.aws/knowledge-center/cloudwatch-on-premises-temp-credentials
- Alarm period limits: https://docs.aws.amazon.com/AmazonCloudWatch/latest/APIReference/API_PutMetricAlarm.html
