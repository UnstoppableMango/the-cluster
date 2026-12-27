# AGENTS.md

This file provides guidance to AI agents when working with code in this repository.

## Overview

Homelab infrastructure-as-code for a single Kubernetes cluster, `rosequartz`, deployed entirely via Flux CD.
No stacks are defined in Pulumi.

## Commands

### Formatting and checks

```sh
make fmt        # nix fmt -> treefmt, which runs nixfmt only
make check      # nix flake check
dprint fmt      # JSON, Markdown, and TOML only; not wired into make fmt or CI
```

`make check` is what CI builds: Hercules builds the checks and packages through `mynix.flakeModules.ci`, and the `required` job in `.github/workflows/ci.yml` waits for it through `unmango/ci`'s `nix-ci.yml`.
`make check` runs the treefmt formatting check plus `checks.validate-flux`, which is kubeconform in strict mode against pinned Flux and flux-operator CRD schemas (`nix/validate.nix`).
It also runs `checks.prometheus-rules`, which reduces every PrometheusRule file to its `spec` and runs `promtool test rules` over each `*.test.yml` beside them in `apps/` and `infrastructure/`.
And it runs `checks.hack-scripts`, the `node --test` suites beside the Renovate post-upgrade scripts in `hack/` (`node --test 'hack/*.test.mjs'` runs them directly).
And `checks.vpn-monitor`, the unit tests of the VPN monitor's script (`python3 -m unittest test_vpn_monitor` from `apps/media`).
And `checks.manifests-unique`, which builds the rendered tree and fails when two apps render the same object.
Run it before pushing manifest changes.

### Other

```sh
make reconcile      # flux reconcile source git flux-system
make renovate       # run renovate now on every repo of one account; RENOVATE_JOB selects it
```

## Architecture

### Layout

1. **`clusters/`**: Flux's root path per cluster (only `rosequartz` exists): a `kustomization.yaml` listing every tree's `ks.yaml` and patching in the defaults they share
2. **`infrastructure/`**: Infrastructure manifests, split into `controllers/` (operator installs) and `configs/` (CRs against an installed controller)
3. **`apps/`**: Application manifests
4. **`charts/`**: Local Helm charts (`arc-runner-scale-set`, `redis`) referenced by HelmReleases in this repo
5. **`nix/`**: Flake packages and checks for manifest validation, cert-manager CRDs, and CRD generation
6. **`hack/`**: Scripts, the sealed-secrets public cert, and the `hack/secrets/` stub tree

No container images are built here.
The images this repo deploys that are not upstream come from `github.com/unmango/containers`, for example `ghcr.io/unmango/actions-runner` used by the ARC scale sets.

### GitOps

Flux manifests live in `clusters/`, `apps/`, and `infrastructure/`.
Each tree Flux applies carries a `ks.yaml` beside its `kustomization.yaml`, holding its Flux Kustomization's name, path and `dependsOn`.
`clusters/rosequartz/kustomization.yaml` lists every `ks.yaml` and patches in `sourceRef`, `interval`, `prune` and `wait`, so a new app adds its `ks.yaml` there and a departing one removes it.
A tree that differs from those defaults gets a patch there targeted by name.
Those files sit outside `clusters/rosequartz/`, which kustomize-controller allows because it builds with `LoadRestrictionsNone`; a local `kustomize build` needs `--load-restrictor=LoadRestrictionsNone` too.
Every such tree needs a `kustomization.yaml` that lists its resources, since Flux's generated one would apply the `ks.yaml` too.
Sealed Secrets are used for sensitive data.

When a Flux manifest deploys a Helm chart with a companion container image (e.g. a chart version and an app image version that must stay in sync), group them in `.github/renovate.json` so Renovate bumps both in a single PR.
Use a `packageRules` entry with `groupName` targeting the relevant `HelmRelease` chart dep and the container image dep together.

When a Flux manifest requires a Secret, always create a stub under `hack/secrets/` mirroring the path of the sealed secret (e.g. `hack/secrets/infrastructure/configs/crossplane-system/cloudflare-credentials.yml`).
Use `stringData` with empty values so the user can populate and seal it.
Never commit real credentials.
Create a stub with mode 0600, and scope that to the one command, as in `(umask 077; $EDITOR hack/secrets/<path>.yml)`.
Never tell anyone to run a bare `umask` in their shell: it outlives the stub, and every directory made afterwards, git's object directories included, loses its execute bit.

### Rendered manifests

`nix build .#manifests` renders the cluster's desired state as plain YAML, one directory per Flux Kustomization path and one file per object, named `<kind>-<namespace>-<name>.yaml`.
Nothing applies that tree yet; the [hermetic cluster map](https://github.com/UnstoppableMango/the-cluster/issues/4832) has the decisions behind it and what is still open.
Only `apps/thecluster-lan` renders so far, and `clusters/` is copied in as it is.

An app is a `default.nix` beside its manifests, found by scanning `apps/` and `infrastructure/`, that calls `mkApp` (`nix/mk-app.nix`).
`mkApp` runs `helm template` for each chart, with the Kubernetes version rosequartz runs and the API versions listed in `nix/manifests.nix`, then one `kustomize build` over the chart output, the directory's own `kustomization.yaml` and the app's `patches`.
An OCI chart is pinned inline with `fetchOciChart`, whose `hash` is the chart's layer digest in the registry.
A render fails when a chart emits a Helm hook.

Until something applies the tree, an app keeps its HelmRelease and chart source for Flux and deletes them from its render with a patch, so its values exist twice, and a change to one copy has to be made in the other.
`nix run .#diff` runs `kubectl diff` between the rendered apps and the cluster the current kubeconfig names.

### Nixery images

`nixery.thecluster.lan/<pkg>[/<pkg>...]:latest` is fine for tools, jobs and debugging, never for anything the cluster needs to come back up.
The tag carries nothing: every image builds from the nixpkgs commit in `apps/nixery/deployment.yml`'s `NIXERY_CHANNEL`.
`docs/adr/0001-nixery.md` has the reasons.

### External secrets

external-secrets (`infrastructure/controllers/external-secrets-system`) pulls Secrets from external stores, and `infra-configs-external-secrets` reconciles the `ClusterSecretStore`s in `infrastructure/configs/external-secrets-system`.
Give each backend its own store, authenticated by an identity that can read only the secrets its consumers need, and restrict it with `spec.conditions` to the namespaces that use it.
Prefer workload identity federation, which needs only a ServiceAccount beside the store; where a backend cannot federate, its credentials are the one thing sealed, as a SealedSecret beside the store in `external-secrets-system`.
A Flux Kustomization holding an `ExternalSecret` depends on `infra-configs-external-secrets`.
Never seal a credential the cluster already generates, such as an ObjectBucketClaim's keys, even when the consumer needs it in another shape.
Reshape it in place with a namespace-local `SecretStore` on the `kubernetes` provider, authenticated by a ServiceAccount whose Role can `get` only the source Secret, and an `ExternalSecret` whose `target.template` renders the shape the consumer wants.
`infrastructure/configs/velero-system/ceph-credentials.yml` is the example; its Kustomization depends on `infra-external-secrets` for the CRDs, since it needs no cluster store.

### Certificates

Two ClusterIssuers, split by who has to trust the cert:

- `thecluster.lan` signs what a browser or LAN device sees, from UnMango Private CA 01 in `UnstoppableMango/pki`, which chains to the UnMango Root CA G2.
  That CA is name-constrained to `thecluster.lan`, `internal`, `home.arpa`, `local`, and `localhost`, so a Service name or `*.svc` cannot come from it.
- `cluster-internal` signs in-cluster service and client certs from a self-signed CA that never leaves the cluster.

The private CA reaches the cluster through external-secrets: the `pki-keyvault` ClusterSecretStore reads the `UnstoppableMango/pki` Key Vault (`unmango-pki-kv`) as a managed identity that can read `private-cert` and `policy-cert` and nothing else, and only the `cert-manager` namespace may use it.
It authenticates through workload identity federation as the `pki-keyvault-reader` ServiceAccount, so nothing for it is sealed: Entra verifies that account's tokens against rosequartz's public service-account issuer, which the nixos repo sets and the pki repo publishes.
The `thecluster-lan-ca` Bundle fans both CAs (the root inline, the internal CA from its Secret) out to every namespace as a ConfigMap.

### Sealing and unsealing

`hack/secrets/` mirrors the manifest tree, and the Makefile pattern rules derive one path from the other:

```sh
make apps/<path>-sealed.yml            # seal hack/secrets/apps/<path>.yml
make infrastructure/<path>-sealed.yml  # seal hack/secrets/infrastructure/<path>.yml
make apps/<path>-unseal                # pull the live Secret back down into the stub
```

There is one pattern rule per top-level manifest directory rather than a bare `%-sealed.yml`, because make matches a slashless target pattern against the file name alone and would look for the stub in the wrong directory.
`apps/arc-runners/thecluster-bot-sealed.yml` overrides the pattern rule: those runner credentials are fanned out across every scale-set namespace by `hack/arc-fanout-secret.sh`.

## Code Style

- **Indentation:** 2 spaces in YAML and Nix; tabs elsewhere, per `.editorconfig` and `.dprint.json`
- **Versions:** chart and image versions are pinned inline in the HelmRelease or manifest and bumped by Renovate.
- **Storage classes:** a new claim picks a tier class, `fast-rwo`, `standard-rwo`, `standard-rwx`, `bulk-rwx`, or `bucket` (`fast-bucket` on SSD) for object storage.
  Never `unsafe-rbd`, `ssd-rbd`, `ec-cephfs`, `default-cephfs`, or `ceph-bucket`: those are deprecated aliases kept only because a bound claim's `storageClassName` is immutable.
  Copying an existing manifest carries a deprecated name along with it, so check the class before reusing one.
  The tier says how much loss the claim tolerates and whether the mount is shared; `docs/storage.md` has the pool behind each class and the replacement for each deprecated one.
- **Nested containers:** a pod that runs its own container runtime (dind, podman, buildkitd, kind) sets `runtimeClassName: nested-containers` and `hostUsers: false` rather than `privileged: true`.
  An admission policy enforces both; `docs/nested-containers.md` has the dind recipe.
- **Resources:** every container declares a CPU request, a memory request, and a memory limit.
  Requests are floored at 10m CPU and 32Mi; memory limits sit at two to three times the observed peak.
  How the rest is set depends on whether the workload is Interactive or Batch, as `CONTEXT.md` defines them.
  A pod template opts into Interactive with the label `thecluster.io/workload: interactive`, and anything without it is Batch.
  The label marks the kind and sets nothing itself, so the requests and limits below still have to be written.
  An Interactive workload requests the CPU and memory burst it must always get, since CPU shares under contention follow requests, and omits the CPU limit.
  A Batch workload requests measured steady-state usage rounded up, and keeps a CPU limit, so it cannot become a noisy neighbour.
  Interactive or Batch, a workload holding a leader lease or serving a dataplane omits the CPU limit.
  Setting a limit without a request is a trap: Kubernetes copies the limit into the request, and the workload reserves its ceiling.

Container resources deserve their own note, because a chart is not evidence that they are set.
Most charts size their main workload and leave a sidecar, an init container, a hook job, or an enabled subchart empty, and a `resources:` key in a values file says nothing about the containers it does not name.
Render the chart and read every container:

```sh
nix develop -c bash -c 'yq eval ".spec.values" <helm-release.yml> > /tmp/v.yaml
  helm template t <chart> --repo <url> --version <v> -f /tmp/v.yaml' \
  | yq eval 'select(.kind == "Deployment" or .kind == "DaemonSet" or .kind == "StatefulSet")
             | .metadata.name, (.spec.template.spec.containers[] | .name + " " + (.resources | tostring))' -
```

Where a container has no values key at all, reach it with `spec.postRenderers` on the HelmRelease, or `spec.patches` on the Flux Kustomization when the manifests come from an upstream path.
Give the patch an explicit `target`, so a chart bump that renames the object is a no-op rather than a reconcile failure.

## Development Environment

Nix flake (`flake.nix`) provides a reproducible devshell, and every tool the Makefile and `hack/` scripts shell out to comes from it.
They are called by their plain names and resolved off `PATH`, so `make` targets that seal secrets or render charts only work inside the devshell.
Copy `hack/example.envrc` to `.envrc` for direnv setup, or prefix one-off commands with `nix develop -c`.

## Agent skills

### Issue tracker

Issues live in this repo's GitHub Issues, worked with the `gh` CLI.
See `docs/agents/issue-tracker.md`.

### Triage labels

The five default triage labels, each named after its role.
See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `CONTEXT.md` and `docs/adr/` at the repo root.
See `docs/agents/domain.md`.
