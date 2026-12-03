# Tutorly production deployment

Every push to `main` runs **Agent and orchestration tests**. A successful test job
builds a Linux image on a GitHub-hosted runner, pushes it to
`ghcr.io/lujainalqarni/tutorly`, then deploys its immutable digest to EC2.
Pull requests and other branches run tests only. Production jobs are serialized;
a superseded commit is skipped before deployment. Failed tests never deploy.

The runner connects to the dedicated `tutorly-deploy` account on port 2222. The
account accepts only `deploy <full commit SHA>` through a root-owned forced
command; it has no interactive shell access, forwarding, Docker group access,
or general sudo access. The host key is pinned. The workflow's short-lived
registry token is sent over SSH, used for the image pull, and discarded.

GitHub repository secrets:

- `TUTORLY_DEPLOY_KEY`: the dedicated Ed25519 private key.
- `TUTORLY_KNOWN_HOSTS`: the pinned `[54.92.214.230]:2222` host key.

Application provider credentials remain in `/opt/tutorly/shared/app.env` on the
server; images and workflow artifacts do not contain them.

The root-owned receiver at `/opt/tutorly/bin/receive-deploy` validates the bundle
and image revision, checks the app and sample course in a temporary database,
backs up SQLite using its online backup API, and updates only the `tutorly`
Compose project. Post-deploy startup and HTTPS health checks must pass before
`/opt/tutorly/current` advances. The previous image/configuration remains available
at `/opt/tutorly/previous` and is restored automatically if release health fails.
Database backups live in the `tutorly_runtime` volume under `backups/`.

Container rollback does not reverse database migrations. Database changes must
remain compatible with the preceding application release. Restore a database
backup manually only after reviewing the risk of losing newer learner data.

Production uses the same named volumes, resource limits, hostname, and separate
network as the initial deployment. Ranabot's containers and routing are outside
this Compose project. No Docker pruning or host-wide service restart is used.
Streamlit sessions may reconnect during deployment; this is not a zero-downtime
blue/green setup.

Inspect a release on the server:

```sh
sudo cat /opt/tutorly/current/revision
sudo docker compose --project-name tutorly \
  --env-file /opt/tutorly/current/release.env \
  -f /opt/tutorly/current/compose.yaml ps
```

To roll back containers manually, run the same Compose command against
`/opt/tutorly/previous` with `up -d --no-build --wait`; then repoint `current` after
checking health. Do not run `down -v`.

The receiver, SSH gateway, and shared Caddy configuration are bootstrap
infrastructure: changes to these files require reinstalling their reviewed
versions on the server. Application images and the production Compose definition
are deployed automatically. If the EC2 public IP changes, update the workflow
host, hostname/Caddy configuration, and pinned host entry before deploying.
