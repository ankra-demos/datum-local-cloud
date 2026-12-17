# Datum local cloud

An independent Datum cloud on an Ankra cluster: Datum's
[cloud portal](https://github.com/ankra-demos/cloud-portal) signs users in
through **our own Zitadel** and reads **our own Milo control plane**. Nothing
calls Datum's live services (`auth.datum.net`, `api.datum.net`).

This repository holds the pieces the portal was missing, as Ankra stacks.

**Phase 1 (this repository today):** a demo user signs in at the portal and
sees a seeded organization and project.

```
browser ── https ──> cloud-portal.<domain>  (Ankra application, namespace datum)
   │                      │  API_URL = https://milo-apiserver.milo-system.svc:6443
   │                      │  trusts Milo's CA through NODE_EXTRA_CA_CERTS
   │                      v
   │                 Milo apiserver ──> etcd            (milo-system, cluster-internal)
   │                      │  validates Zitadel JWT access tokens (sub = Milo User)
   │                 Milo controller-manager (webhooks, controllers)
   │
   └── https ──> auth.<domain>  Zitadel + login UI v2 (namespace zitadel)
                      └──> PostgreSQL (CloudNativePG, cluster-internal)
```

Only two hostnames are public: `auth.<domain>` (Zitadel) and the existing
`cloud-portal.<domain>`. Milo's apiserver, etcd and Zitadel's database have no
Ingress and no LoadBalancer; NetworkPolicies limit etcd to the Milo apiserver
and the Milo apiserver to the `datum` and `milo-system` namespaces.

## Where it runs

| | |
|---|---|
| Ankra organisation | Datum (`ebd4ef7e-c8d3-408e-b539-7a6443df77a0`) |
| Cluster | `playground-79042e` (domain `g81aemgbu1.xcq8xpsxwg.ankra.cc`) |
| Portal | https://cloud-portal.g81aemgbu1.xcq8xpsxwg.ankra.cc (Ankra application `cloud-portal`) |
| Identity provider | https://auth.g81aemgbu1.xcq8xpsxwg.ankra.cc (Zitadel, login UI at `/ui/v2/login`) |
| Milo API | `https://milo-apiserver.milo-system.svc.cluster.local:6443` (in-cluster only) |

## Components and versions

| Component | Version | Source |
|---|---|---|
| Zitadel | image `ghcr.io/zitadel/zitadel:v4.20.8`, chart `zitadel` 10.5.0 (charts.zitadel.com) | `stacks/dlc-identity/values/zitadel.yaml` |
| Zitadel login UI v2 | `ghcr.io/zitadel/zitadel-login:v4.20.8` | same chart |
| PostgreSQL for Zitadel | `ghcr.io/cloudnative-pg/postgresql:17.7`, CloudNativePG operator already on the cluster | `stacks/dlc-identity/manifests/postgres.yaml` |
| Milo apiserver and controller-manager | `ghcr.io/milo-os/milo:v0.43.0` | rendered from `milo/` by `hack/render.sh` |
| etcd | `quay.io/coreos/etcd:v3.5.21` | `stacks/dlc-milo/manifests/etcd.yaml` |
| Certificates | cert-manager (already on the cluster) | `stacks/dlc-milo/manifests/pki.yaml` |
| Jobs (bootstrap, seed, proof) | `docker.io/alpine/k8s:1.37.4`, `docker.io/library/busybox:1.37.0` | |

## Layout

```
cluster.yaml                      the Ankra stacks (ImportCluster); ankra cluster apply -f
stacks/dlc-identity/              Zitadel, its database, the bootstrap Job
stacks/dlc-milo/                  Milo, etcd, certificates, authentication, seed Job
stacks/dlc-verify/                the end-to-end sign-in proof Job (applied on demand)
milo/                             kustomize overlay over upstream milo-os/milo (pinned tag)
hack/render.sh                    re-renders the generated Milo manifests (no cluster access)
```

`stacks/dlc-milo/manifests/milo-control-plane.yaml`, `milo-infra-crds.yaml` and
`milo-webhooks.yaml` are generated: change `milo/` and run `hack/render.sh`
(`hack/render.sh --check` fails when they are stale).

What differs from upstream Milo's `config/overlays/test-infra`:

- etcd is a plain StatefulSet with TLS and client-certificate authentication,
  not a Flux HelmRelease of the Bitnami chart; no Envoy routes, no argo-events,
  no audit or tracing sinks.
- Authentication: Zitadel JWT access tokens through `--authentication-config`
  (username and uid both = `sub`) plus one generated static admin token. No
  client-certificate authentication. Authorization: RBAC only.
- The controller-manager's webhook certificate is a cert-manager Certificate
  Secret (no CSI driver); its kubeconfig verifies Milo's CA and reads the token
  from a file.
- On the host cluster the controller-manager may only manage
  `ProjectControlPlane` objects (upstream binds a ClusterRole that can read
  every resource, Secrets included).

## Deploying, in order

Everything goes through the `ankra` CLI; nothing here needs kubectl or helm.

```sh
export ANKRA_ORG=ebd4ef7e-c8d3-408e-b539-7a6443df77a0
ankra helm registries create --name zitadel --url https://charts.zitadel.com   # once per organisation
```

1. **Identity.** With only the `dlc-identity` stack in `cluster.yaml`:
   `ankra cluster apply -f cluster.yaml --cluster playground-79042e`.
   The Zitadel chart's init and setup jobs create the instance; the
   `zitadel-bootstrap-vN` Job then creates the `datum-cloud` project, the
   `cloud-portal` OIDC application and the `demo` user, and writes the ids to
   the ConfigMap `zitadel/zitadel-bootstrap-result`:
   ```sh
   ankra cluster get configmaps zitadel-bootstrap-result -n zitadel --cluster playground-79042e -o yaml
   ```
2. **Milo.** Copy `projectId`, `clientId` and `demoUserId` into the `dlc-milo`
   stack's variables in `cluster.yaml`, then apply again. The `milo-seed-vN`
   Job installs the webhooks into Milo and seeds the demo user, its platform
   access, the organization `datum-demo` (with the user as a member) and the
   project `demo-project`.
3. **Portal.** The cloud portal is the Ankra application `cloud-portal`
   (`e9e94cac-25c0-44d3-8da3-e4fff98dd322`). Its fork mounts the Secret
   `datum/milo-ca-bundle` (issued by cert-manager from the `milo-serving-ca`
   ClusterIssuer) and sets `NODE_EXTRA_CA_CERTS` (ankra-demos/cloud-portal#2).
   Point it at our services and roll it:
   ```sh
   APP=e9e94cac-25c0-44d3-8da3-e4fff98dd322 D=g81aemgbu1.xcq8xpsxwg.ankra.cc
   printf '%s' "https://auth.$D" | ankra application env-secrets set $APP AUTH_OIDC_ISSUER
   printf '%s' "<clientId>"      | ankra application env-secrets set $APP AUTH_OIDC_CLIENT_ID
   printf '%s' "<projectId>"     | ankra application env-secrets set $APP AUTH_ZITADEL_PROJECT_ID
   printf '%s' "https://cloud-portal.$D/login" | ankra application env-secrets set $APP AUTH_OIDC_POST_LOGOUT_REDIRECT_URI
   printf '%s' "https://milo-apiserver.milo-system.svc.cluster.local:6443" | ankra application env-secrets set $APP API_URL
   printf '%s' "https://milo-apiserver.milo-system.svc.cluster.local:6443/graphql" | ankra application env-secrets set $APP GRAPHQL_URL
   ankra application env-secrets apply $APP
   ```
   The application also runs on the `datum-solution` cluster (stack
   `datum-portals`, its own `cloud-portal-env` manifest); env secrets are
   application-wide, so check that cluster's stack history after an apply. On
   2026-12-17 it was not changed.
4. **Proof.** The `dlc-verify` stack (in `cluster.yaml`) runs the sign-in end
   to end; bump its Job name to run it again, then read the log:
   ```sh
   ankra cluster logs -l app.kubernetes.io/name=login-proof -n zitadel --cluster playground-79042e --follow=false
   ```

A Job's pod template cannot change in place: when a Job's spec changes, bump
the `-vN` suffix of its name so Ankra creates a new one.

## Secrets

No secret value is in this repository, in a command line or in a log. Values
Ankra generates live in Ankra's secret store as **secret slots**; the YAML
carries only their `${SECRET_SLOT:<id>}` sentinel at a key that
`encrypted_paths` declares, and Ankra seals it with SOPS on delivery.

| Secret | Where the value lives | Used by |
|---|---|---|
| Zitadel masterkey (32 chars) | Ankra secret slot `dlc-zitadel-masterkey` -> Secret `zitadel/zitadel-masterkey` | Zitadel |
| Zitadel first admin `zitadel-admin` password | slot `dlc-zitadel-admin-password` -> Secret `zitadel/zitadel-bootstrap-credentials` key `admin-password` | Zitadel setup |
| Demo user `demo` password | slot `dlc-demo-user-password` -> Secret `zitadel/zitadel-bootstrap-credentials` key `demo-password` | bootstrap Job (sets it in Zitadel), proof Job |
| Milo admin token (system:masters) | slot `dlc-milo-admin-token` -> Secret `milo-system/milo-admin-token` | Milo apiserver, controller-manager, seed Job |
| Zitadel database password | generated by CloudNativePG -> Secret `zitadel/zitadel-db-app` | Zitadel |
| Zitadel `iam-admin` machine key and PAT | generated by Zitadel setup -> Secrets `zitadel/iam-admin`, `zitadel/iam-admin-pat` | bootstrap and proof Jobs |
| Zitadel login UI service key | generated by the chart -> Secret `zitadel/zitadel-login-service-key` | login UI |
| Certificates and CA keys | cert-manager -> `cert-manager/milo-serving-ca`, `milo-system/*-tls`, `milo-system/milo-etcd-ca` | Milo, etcd |
| Portal session secret, HelpScout keys | Ankra application env secrets of `cloud-portal` | portal |

`ankra secrets list` shows the slots and what uses them; `ankra secrets rotate
<name> --generate` replaces a value in place (re-run the bootstrap Job after
rotating `dlc-demo-user-password`, which sets the new password in Zitadel).
Zitadel's masterkey must not be rotated: it encrypts data in the database.

The Zitadel instance refuses self-registration and external identity
providers, and requires passwords of at least 16 characters.

## Adding a user

1. Create the human in Zitadel: the console at
   `https://auth.<domain>/ui/console` (sign in as `zitadel-admin`, password in
   slot `dlc-zitadel-admin-password`), or the API as the bootstrap Job does.
   Note the user's id (Zitadel shows it as the user's ID; it is the token's `sub`).
2. In Milo, add to the seed (`stacks/dlc-milo/manifests/milo-seed.yaml`) and
   bump the Job name: a `User` named after that id, a `PlatformAccess` of the
   same name with `state: Approved`, a subject in the
   `datum-local-cloud:member` ClusterRoleBinding (kind `User`, name = the id),
   and an `OrganizationMembership` in `organization-<org>`.

## Signing in as the demo user

Open https://cloud-portal.g81aemgbu1.xcq8xpsxwg.ankra.cc, which sends the
browser to `auth.<domain>`. The login name is `demo`; the password is the
Ankra secret slot `dlc-demo-user-password`. Slot values are never shown by
`ankra secrets`; a person who needs to type it reads the sealed Secret with
`ankra cluster decrypt manifest zitadel-credentials --cluster playground-79042e`
(prints to the terminal: do not paste it anywhere).

## Proof (2026-12-17)

The `dlc-verify` stack's Job `login-proof-v6` ran the browser's flow against
the public addresses from inside the cluster:

```
GET https://cloud-portal.<domain>/login -> 302, redirect host auth.<domain>
GET authorize -> 302, redirect https://auth.<domain>/ui/v2/login/login (auth request V2_...)
session created with a verified password for demo (404358826746203542)
GET callback -> 302, redirect https://cloud-portal.<domain>/account/organizations
GET /account/organizations -> 200, contains "Datum Demo", "datum-demo"; <title>Datum - Account Organizations</title>
GET /org/datum-demo/projects -> 200, contains "Datum Demo", "Demo Project", "demo-project"; <title>Datum - Projects</title>
proof complete
```

The login step creates a Zitadel session with the password check and links it
to the auth request, which is what Zitadel's login UI does when a person types
the password; the login UI itself answers at `/ui/v2/login` ("Welcome back!").
The portal's only logged errors during the run are the 404s of the billing API
(not deployed).

## What works and what does not yet

Works in phase 1: sign-in at the portal through our Zitadel (PKCE, JWT access
tokens, refresh tokens), the portal's calls to Milo with the user's token, the
organization list and the organization's project list.

Found on the way: the Ankra edge in front of `*.ankra.cc` drops cookies whose
name contains `:` (not allowed by RFC 6265), and remix-auth-oauth2 names its
PKCE state cookie `oauth2:<uuid>`, so every callback failed with "Missing
state on cookie.". The same request carried the cookie when sent straight to
the pod or through Traefik. The portal fork now names the cookie
`oauth2_<uuid>` (ankra-demos/cloud-portal#3).

Not yet:

- **Authorization is Kubernetes RBAC**, not Datum's OpenFGA webhook
  (auth-provider-openfga): members of `datum-local-cloud:member` read every
  organization and project in this Milo. Fine for one demo user, not for
  tenants.
- **Milo services that are not deployed**: sessions, user identities, service
  account keys, passkeys, activity, quota grants, billing, notifications. The
  portal pages that use them (account security, billing, usage, activity)
  answer with errors or empty states. Milo's quota registrations and service
  roles from `config/services` are not installed for the same reason.
- **GraphQL**: `GRAPHQL_URL` points at Milo, which has no GraphQL endpoint;
  features that query GraphQL fail.
- **No controllers for project resources** (networking, DNS, compute): a
  project's control plane exists in Milo, but nothing acts on what is created
  in it.
- **Staff portal and auth-ui** still point at Datum's services.
- **zitadel-provider** (Zitadel actions server that creates Milo users on
  sign-up) is not deployed: users are added by hand (above).
- Single replicas, no backups of etcd or the Zitadel database yet.
- Zitadel's `iam-admin` machine user also holds `IAM_LOGIN_CLIENT` so the
  proof Job can complete a sign-in; give the proof its own machine user with
  only that role in phase 2.

## Next phases

- **Phase 2 - real authorization and identity sync.** Deploy
  `milo-os/auth-provider-openfga` (OpenFGA on PostgreSQL) and switch Milo to
  `AUTHORIZATION_MODE=RBAC,Webhook`; install `config/services` (roles,
  protected resources, quota registrations) and `config/roles`; deploy
  `milo-os/zitadel-provider` (actions server + sessions/user-identities
  providers) so sign-up creates Milo users and the account pages work; move the
  Zitadel ids from `cluster.yaml` variables to a generated ConfigMap the Milo
  stack reads. Protect `dlc-identity` and `dlc-milo` into a backup vault.
- **Phase 3 - Datum's own front doors.** auth-ui at `auth.<domain>` instead of
  Zitadel's login UI v2; the staff portal against the same Zitadel (second OIDC
  app) and Milo; GraphQL gateway; activity and notifications (email through an
  SMTP relay).
- **Phase 4 - workloads.** Network services, DNS and compute controllers
  (galactic, dns, compute providers already running on the cluster) wired to
  Milo project control planes, so a project can actually run something; quotas
  and billing; HA (three etcd members, two apiserver replicas, CNPG with a
  replica).
