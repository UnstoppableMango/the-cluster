# Keycloak serves TLS inside the cluster

In-cluster OIDC clients reach Keycloak at `https://keycloak-http.keycloak.svc`, on a listener whose certificate the `thecluster.lan` ClusterIssuer signs.
They verify it against the `thecluster-lan-ca` ConfigMap that trust-manager already writes into every namespace.
Those clients send a client secret and get tokens back, and the public host is no substitute: `auth.thecluster.io` sits behind Cloudflare and Anubis, which challenge anything that is not a browser.

The plain HTTP port stays open for the two proxies that terminate TLS themselves, the gateway and Anubis.
`KC_HOSTNAME` stays `https://auth.thecluster.io`, so issuers do not change.

## Considered options

- **Encrypt the pod network instead.** flannel's WireGuard backend would cover every Service at once, but it authenticates nodes, not Keycloak: a client still could not tell Keycloak from another pod answering on its address. It is also a cluster-wide change in cairn, on a CNI that does not enforce NetworkPolicy either.
- **A CA for Keycloak alone**, as its Postgres has. That limits who can mint a certificate for the Service name, and costs a second Bundle and a mount of a different name in every client. Any namespace can already ask a ClusterIssuer for any name, so this fixes nothing the other `thecluster.lan` certificates do not share.

## Consequences

- A new in-cluster client mounts `thecluster-lan-ca` and uses the `https://` Service address; `http://` to Keycloak is only for a proxy in front of it.
- Keycloak's management port serves TLS too, so its probes use HTTPS, and a ServiceMonitor added later has to as well.
- Clients trust whatever the bundle holds, so the `thecluster.lan` CA keeps its key across renewals (`rotationPolicy: Never`). Replacing that key means reissuing every certificate it signed.
