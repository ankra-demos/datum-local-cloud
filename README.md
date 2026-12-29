# datum-cloud: Datum's cloud portal, on its own

[![Deploy on Ankra](https://platform.ankra.app/deploy-on-ankra.svg)](https://platform.ankra.app/next/deploy?repo=ankra-demos/datum-local-cloud)

One Ankra stack that runs Datum's [cloud portal](https://github.com/datum-cloud/cloud-portal)
against its own sign-in and its own control plane, with nothing calling Datum's live services:

- **Zitadel** for sign-in, with a demo user,
- the **Milo** control plane (apiserver, controller-manager, etcd), seeded with one
  organization and one project,
- Datum's **cloud portal**, the upstream image, unmodified.

**This is a demo setup, not an official Datum release.** See [Limits](#limits).

```
browser ── https ──> datum.<cluster domain>        cloud portal          (namespace datum-portal)
   │                      │  https://milo-apiserver.datum-milo.svc:6443, trusting Milo's CA
   │                      v
   │                 Milo apiserver ──> etcd                              (namespace datum-milo)
   │                      │  accepts Zitadel's access tokens (JWT, sub = Milo user)
   │                 Milo controller-manager (webhooks, controllers)
   │
   └── https ──> datum-auth.<cluster domain>  Zitadel + login UI          (namespace datum-identity)
                      └──> PostgreSQL 17
```

Only `datum.<cluster domain>` and `datum-auth.<cluster domain>` are public. Milo's apiserver,
etcd and PostgreSQL have no Ingress and no LoadBalancer, and NetworkPolicies limit who reaches
them.

## Install

Press **Deploy on Ankra** above, pick a cluster or your playground, and press Deploy. The form
asks for one thing, **Demo user password** (at least 12 characters). Ankra fills in a random one
that you can reveal and copy.

When the stack is up (about 7 minutes on a fresh cluster), open `https://datum.<cluster domain>`
and sign in as user **`demo`** with that password. You land on the organization list:
organization **Datum Demo** with project **Demo Project**.

Inside an Ankra organisation that has the `datum-cloud` stack profile, the profile page's
**Copy deploy link** gives the same install as a link for colleagues.

### What the cluster needs

| Needs | Why | Without it |
|---|---|---|
| An Ankra cluster domain with DNS for its hostnames (playgrounds and Ankra Cloud clusters have both: Ankra installs external-dns there) | the two public hostnames are `datum.` and `datum-auth.` under it | no hostname resolves and the install is unusable |
| An ingress class Ankra can name (`${{ ankra.ingress_class }}`) | both Ingresses | the Ingresses are refused |
| A default StorageClass | two 2 GiB volumes (PostgreSQL, etcd) | both stay Pending and nothing starts |
| A publicly trusted certificate on `datum-auth.<cluster domain>` | the portal and the Milo apiserver fetch Zitadel's discovery document and keys over HTTPS, with verification | sign-in fails. On Ankra Cloud clusters (playgrounds included) Ankra's edge provides the certificate. Elsewhere you need cert-manager and a ClusterIssuer (`${{ ankra.cluster_issuer }}`) |
| About 1.3 GiB of memory and 0.5 vCPU of free requests | see [Resources](#resources) | pods stay Pending |

It does **not** need CloudNativePG or any other operator: PostgreSQL is a plain StatefulSet.
Without a NetworkPolicy implementation everything still works, unrestricted. Install it once
per cluster: the namespaces and hostnames are fixed.

### Next to another Milo or Zitadel

The stack creates nothing cluster-scoped except its three namespaces, `datum-identity`,
`datum-milo` and `datum-portal`. Every other object has its own name in one of those namespaces.
The Zitadel release is `datum-cloud-zitadel`. Milo's CRDs, webhooks and `ProjectControlPlane`
records live inside this stack's own Milo, which is also its own infra cluster, and are stored in
this stack's etcd. Another Milo or Zitadel on the same cluster shares nothing with it.

## Resources

Measured on a single-node cluster, idle after sign-in:

| | CPU requests | Memory requests | Memory used |
|---|---|---|---|
| PostgreSQL | 50m | 128 MiB | ~60 MiB |
| Zitadel + login UI | 120m | 288 MiB | ~210 MiB |
| etcd | 100m | 256 MiB | ~40 MiB |
| Milo apiserver + controller-manager | 150m | 352 MiB | ~310 MiB |
| cloud portal | 50m | 192 MiB | ~195 MiB |
| **total** | **~470m** | **~1.2 GiB** | **~0.8 GiB** |

Disk: 4 GiB of volumes. The memory limits add up to about 5 GiB, so the stack can grow past
its requests under load.

By these numbers the free playground (2 vCPU, 4 GB) fits it. What a playground already runs (the Ankra agent,
CoreDNS, Traefik, metrics-server, cert-manager and external-dns) uses about 0.8 GiB, and
Kubernetes and the operating system need roughly another 1 GiB. That leaves about 2 GiB for
this stack's ~0.8 GiB, with room to spare when idle. Anything else you run there competes for
the rest.

## Limits

- **Authorization is plain Kubernetes RBAC**, not Datum's OpenFGA webhook. Every member of the
  `datum-cloud:member` ClusterRole (inside Milo) can read every organization and project. That is
  fine for one demo user, not for tenants.
- **Milo services that are not deployed:** billing, activity, sessions, user identities, service
  account keys, passkeys, quota grants and notifications. Portal pages that use them show errors
  or empty states. `GRAPHQL_URL` points at Milo, which has no GraphQL endpoint.
- **Nothing runs workloads.** A project's control plane exists in Milo, but no networking, DNS or
  compute controller acts on it.
- **One replica of everything, no backups.** Removing the stack deletes its data.
- Users other than `demo` are added by hand, in Zitadel and as a Milo `User`.

## Sign-in cookie workaround

The portal's OAuth library (remix-auth-oauth2) names its sign-in state cookie `oauth2:<uuid>`.
Some proxies, including the edge in front of Ankra's `*.ankra.cc` preview domains, drop cookies
whose name contains `:`, and sign-in then fails with "Missing state on cookie.". The stack
therefore loads a small script, `state-cookie-shim.cjs`, with `NODE_OPTIONS=--require`. It lives
in the ConfigMap in `stack/manifests/cloud-portal.yaml` and renames such cookies to
`oauth2_<uuid>`. The library reads back every cookie whose name starts with `oauth2`. The image
itself is Datum's, unchanged.

## How it fits together

- **No hand-copied ids, no secrets in Git.**
  - The `datum-cloud-credentials` Job generates every credential inside the cluster: Zitadel's
    masterkey and admin password, the PostgreSQL password and certificate, the Milo admin token,
    Milo's CAs and certificates, and the portal's session secret.
  - It creates each Secret only when it is missing, so a re-apply rotates nothing, and it never
    prints a value.
  - The `zitadel-bootstrap` Job creates the OIDC application and the demo user. It then publishes
    the ids Zitadel assigned as the ConfigMap `datum-cloud-oidc`, which Milo's authentication
    config, the seed and the portal read.
- **Safe to re-apply and to reinstall.** Every Job finds what exists instead of duplicating it.
  The published ids are owned by a marker ConfigMap that Ankra deletes with the stack, and the
  volumes go with their StatefulSets. A reinstall therefore never starts from an earlier
  install's ids.
- **Removing it.** Deleting the stack removes its workloads, data and published ids. The three
  namespaces stay, with the generated credentials in them, and a reinstall reuses those
  credentials. To remove everything, delete the namespaces afterwards:
  `ankra cluster delete namespace datum-identity datum-milo datum-portal --yes`.
- **Pinned.**

  | Component | Version |
  |---|---|
  | Zitadel | v4.20.8 (chart 10.5.0) |
  | Milo | v0.43.0 |
  | etcd | v3.5.21 |
  | PostgreSQL | 17.7 |
  | cloud portal | v0.29.0 |

  Every image is pinned by digest, and all of them pull anonymously.

## Layout

```
stack/manifests/     the stack's manifests (milo-control-plane, milo-webhooks and
                     milo-infra-crd are generated by hack/render.sh)
stack/values/        the Zitadel chart values
milo/                kustomize overlay for Milo's apiserver and controller-manager
profile/             the stack profile as ClusterInfrastructureAsCode (generated)
hack/render.sh       re-renders the Milo manifests from milo-os/milo at the pinned tag
hack/build-profile.py  builds profile/datum-cloud.yaml from stack/
.ankra/deploy.yaml   what the Deploy on Ankra button installs
```

After changing anything under `stack/` or `milo/`:

```sh
sh hack/render.sh && python3 hack/build-profile.py
ankra stack-profiles import profile/datum-cloud.yaml --as-draft   # then validate and publish
```

## Licenses of the images

Zitadel (AGPL-3.0), Milo (AGPL-3.0), etcd (Apache-2.0), PostgreSQL (PostgreSQL License) and
Datum's cloud portal (Apache-2.0), each pulled unchanged from its project's registry.
