# rosequartz

The homelab Kubernetes cluster and the services it hosts for one household.

## Language

### Reaching a service

**Canonical hostname**:
The one name a service is known by, which every client stores and which resolves wherever the client happens to be.
_Avoid_: public URL, LAN URL

**Shown namespace**:
A namespace Backstage may read; every other namespace is hidden from it, and from everyone signed in to it, by construction.
_Avoid_: public namespace, visible namespace

**Entry point**:
A path by which traffic reaches the cluster: the LAN, the Cloudflare tunnel, and later Tailscale.
_Avoid_: ingress (overloaded with the Kubernetes kind)

### People

**Household**:
The small, known set of people a service is run for, each with an account declared in Keycloak.
_Avoid_: users, tenants, customers

**Guest**:
A person outside the household with a Keycloak account, let into only the services that name them, such as coworkers shown Backstage.
_Avoid_: external user, demo user

**Visitor**:
A person with no account who reaches a public service through a link someone in the household gave them, such as a watch party room.
_Avoid_: anonymous user, public user

**Break-glass admin**:
A local administrator account inside a service that works when Keycloak does not.
_Avoid_: root, emergency user

### Secrets

**Secret store**:
The one source of truth for every machine secret a workload uses; workloads read their secrets from it and from nowhere else.
_Avoid_: vault (the name of one store's container), backend

**Producer**:
The program or provider that creates a secret and writes it into the secret store, so no person ever handles the value.
_Avoid_: owner, source

**Manual producer**:
A person acting as the producer for a secret that only a web page can issue, such as a GitHub App key; they write it once, through intake or directly into the secret store, and nowhere else.
_Avoid_: hand-copied, typed in

**Intake**:
The one path by which a value travels from the view into the secret store: a manual producer files it in Bitwarden, automation moves it into the store, and the intake copy is removed.
_Avoid_: reverse sync, two-way sync

**Consumer**:
A workload that reads a secret from the secret store.

**View**:
Bitwarden, holding copies of the human-facing secrets that automation writes there one way; a change made in the view is overwritten by the store.
_Avoid_: mirror, sync

**Break-glass copy**:
An offline, encrypted copy of the secrets a rebuild cannot proceed without, kept outside the cluster and the secret store.
_Avoid_: backup (which also means Velero and CNPG backups)

### Images

**Registry**:
Harbor, the place the cluster pulls container images and OCI charts from, falling back to the upstream only while Harbor is unreachable.
_Avoid_: mirror (that is one project kind), cache

**Proxy cache**:
A registry project that fetches an upstream image the first time someone asks for it and keeps it.
_Avoid_: mirror, pull-through

**Replica**:
A public registry project the registry fills itself on a schedule from an upstream we publish to, such as `ghcr.io/unmango`, so nobody pushes to it and nobody needs a credential to pull it.
_Avoid_: push target, copy

**Puller**:
Anything that reads from the registry: a node, a workload, or someone in the household.
_Avoid_: consumer (that means a workload reading the secret store), client

**Pusher**:
Anything that writes to the registry. Replicas leave the registry with few or none.
_Avoid_: publisher (CI publishes to ghcr.io, not to the registry)

**Registry credential**:
A login scoped to one registry project, issued only because someone declared a request for it, and written by the registry's producer into the secret store.
_Avoid_: robot account (Harbor's mechanism for it), pull secret, token

### Workloads

**Interactive workload**:
A workload someone in the household is waiting on while it runs, such as Plex, Nextcloud or a game server; it must get the CPU and memory it needs the moment it needs them.
_Avoid_: critical, high priority

**Batch workload**:
A workload nobody waits on while it runs, such as a CI runner, a backup or Renovate; it may take longer when the cluster is busy.
_Avoid_: background job, low priority

**Noisy neighbour**:
A workload that slows another on the same node by taking more than its share of CPU, memory or disk.

### Deploying

**CRD provider**:
The Flux Kustomization that brings a custom resource's API group into the cluster, so any Kustomization applying a resource of that group depends on it.
A CRD shipped in a tree's own manifests also serves that tree; one installed by a HelmRelease or a nested Flux Kustomization serves only the Kustomizations that depend on its provider.
_Avoid_: CRD owner, CRD Kustomization
