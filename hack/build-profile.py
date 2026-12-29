#!/usr/bin/env python3
"""Builds profile/datum-cloud.yaml, the ClusterInfrastructureAsCode document of
the datum-cloud stack profile, from the files under stack/.

    python3 hack/build-profile.py            write profile/datum-cloud.yaml
    python3 hack/build-profile.py --check    fail if the committed file is stale

Import it with `ankra stack-profiles import profile/datum-cloud.yaml --as-draft`.
It runs on a workstation only and never talks to a cluster.
"""
import base64
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
STACK = ROOT / "stack"
OUTPUT = ROOT / "profile" / "datum-cloud.yaml"

DESCRIPTION = (
    "A demo of Datum's cloud portal running on its own: Zitadel for sign-in, the Milo control "
    "plane (apiserver, controller-manager and etcd) and Datum's upstream cloud portal image, "
    "with one demo user, organization and project already in place. This is a demo setup, not "
    "an official Datum release. Limits: authorization is plain Kubernetes RBAC, so every "
    "member can read every organization; there is no billing, activity log or session "
    "service; everything runs as one replica with no backups, and removing the stack deletes "
    "its data. Sign in at https://datum.<cluster domain> as user demo with the password from "
    "the form. The cluster needs: an Ankra cluster domain (playgrounds and Ankra Cloud "
    "clusters have one), an ingress class, a default StorageClass (two 2 GiB volumes) and "
    "about 1.3 GiB of free memory. datum-auth.<cluster domain> must serve a publicly trusted "
    "certificate, because the portal and Milo fetch Zitadel's keys over HTTPS: Ankra Cloud's "
    "edge provides it, elsewhere cert-manager with a ClusterIssuer is needed. No database "
    "operator is needed. It creates nothing cluster-scoped except its three namespaces. One install per cluster."
)

# (name, file, parents); parents are (name, kind).
MANIFESTS = [
    ("namespaces", "namespaces.yaml", []),
    ("demo-password", "demo-password.yaml", [("namespaces", "manifest")]),
    ("install-markers", "install-markers.yaml", [("namespaces", "manifest")]),
    ("rbac", "rbac.yaml", [("namespaces", "manifest")]),
    ("credentials", "credentials.yaml", [("rbac", "manifest")]),
    ("postgres", "postgres.yaml", [("credentials", "manifest")]),
    ("zitadel-bootstrap", "zitadel-bootstrap.yaml",
     [("datum-cloud-zitadel", "addon"), ("demo-password", "manifest"), ("install-markers", "manifest")]),
    ("milo-etcd", "etcd.yaml", [("credentials", "manifest")]),
    ("milo-infra-crd", "milo-infra-crd.yaml", [("namespaces", "manifest")]),
    ("milo-config", "milo-config.yaml", [("namespaces", "manifest")]),
    ("milo-control-plane", "milo-control-plane.yaml",
     [("milo-etcd", "manifest"), ("milo-config", "manifest"), ("milo-infra-crd", "manifest")]),
    ("milo-webhooks", "milo-webhooks.yaml", [("namespaces", "manifest")]),
    ("milo-seed", "milo-seed.yaml",
     [("milo-control-plane", "manifest"), ("milo-webhooks", "manifest"), ("zitadel-bootstrap", "manifest")]),
    ("cloud-portal", "cloud-portal.yaml", [("credentials", "manifest"), ("zitadel-bootstrap", "manifest")]),
]

SECRET_PATHS = {"demo-password": ["password"]}


def encoded(path):
    return base64.b64encode(path.read_bytes()).decode()


def manifest(name, file, parents):
    return {
        "name": name,
        "manifest_base64": encoded(STACK / "manifests" / file),
        "encrypted_paths": SECRET_PATHS.get(name, []),
        "namespace": None,
        "parents": [{"name": parent, "kind": kind} for parent, kind in parents],
    }


def document():
    return {
        "apiVersion": "v1",
        "kind": "ImportCluster",
        "metadata": {
            "name": "datum-cloud",
            "description": DESCRIPTION,
            "parameters": [
                {
                    "name": "manifest.demo-password.password",
                    "title": "Demo user password",
                    "description": (
                        "At least 12 characters. Sign in at https://datum.<cluster domain> "
                        "as user demo with this password."
                    ),
                    "type": "secret",
                    "required": True,
                    "default": None,
                    "enum_values": [],
                    "group": "secrets",
                    "resource_kind": "manifest",
                    "resource_name": "demo-password",
                    "path": "password",
                    "pattern": None,
                },
            ],
        },
        "spec": {
            "stacks": [
                {
                    "name": "datum-cloud",
                    "description": DESCRIPTION,
                    "variables": {},
                    "manifests": [manifest(*entry) for entry in MANIFESTS],
                    "addons": [
                        {
                            "name": "datum-cloud-zitadel",
                            "chart_name": "zitadel",
                            "chart_version": "10.5.0",
                            "namespace": "datum-identity",
                            "registry_name": "zitadel",
                            "registry_url": "https://charts.zitadel.com",
                            "registry_credential_name": None,
                            "configuration": {
                                "values_base64": encoded(STACK / "values" / "zitadel.yaml"),
                                "encrypted_paths": [],
                            },
                            "parents": [
                                {"name": "postgres", "kind": "manifest"},
                                {"name": "credentials", "kind": "manifest"},
                            ],
                        }
                    ],
                    "applications": [],
                }
            ]
        },
    }


def main():
    rendered = "# GENERATED by hack/build-profile.py from stack/. Do not edit.\n" + yaml.safe_dump(
        document(), sort_keys=False, width=100
    )
    if sys.argv[1:] == ["--check"]:
        if not OUTPUT.exists() or OUTPUT.read_text() != rendered:
            print(f"{OUTPUT.relative_to(ROOT)} is stale: run hack/build-profile.py")
            return 1
        return 0
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
