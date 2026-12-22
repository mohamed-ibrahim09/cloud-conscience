<!-- copy this, fill it in, and upload it to s3://<report bucket>/agents/environment.md
     both AWS agents read it. keep the real one out of git, it describes your account. -->

- This is a sandbox. Nothing here serves customers.
- `lab-dc-*` in eu-central-1: Active Directory lab, owner Jane. In use until further notice.
- The three SSM interface endpoints in eu-central-1 belong to that lab. Session Manager needs them,
  because the instances have no public IP. They are not idle.
- Never suggest stopping or deleting anything without naming the owner to ask first.
