# VPN Component

Every media pod that reaches the internet leaves through a gluetun sidecar in that pod on PIA WireGuard (#4825).
gluetun's firewall is the kill switch, since flannel enforces no NetworkPolicy: only the pod and service CIDRs are reachable outside the tunnel.
Plex, copyparty, Configarr and the VPN monitor stay off the VPN.

A Deployment or StatefulSet opts in with the label `thecluster.io/vpn: pia`, and gets:

- `pia-config`, an init container writing `wg0.conf` and the server's hostname into the `vpn-config` emptyDir;
- `gluetun`, a native sidecar with its probes, reading both;
- gluetun's control server on port 8000, where the `vpn-control` key may read the status, public IP and forwarded port, for the VPN monitor (#4912).

## DNS

gluetun points the pod's shared `/etc/resolv.conf` at itself, resolves public names over DNS over TLS through the tunnel, and forwards cluster names to the kube-dns address it found in that file at start.
The sidecar keeps the first copy of the file and restores it before each gluetun start, so a restarted gluetun still finds kube-dns.
It also refuses DNS to the cluster CIDRs from every user but root, because kube-dns resolves public names from the node, outside the tunnel; only gluetun runs as root.
Each app's liveness probe also resolves a cluster name, as the app's user since root is exempt from that rule. A failure restarts only the app container, which does not rewrite `resolv.conf`; if that does not help, delete the pod.

When gluetun exits, the sidecar sets every iptables policy to DROP, because gluetun accepts everything after it fails to set up its firewall.

## Per-pod settings

The Component sets none of these.
A pod sets them in a patch listed under `patches` in `../kustomization.yaml`, which runs after the Component; `../qbittorrent-vpn.yml` is the example.
A strategic merge patch puts its list items ahead of the rest, so the patch lists `pia-config` before `gluetun` even when it changes only `gluetun`.

| Setting | Where | Default |
| --- | --- | --- |
| PIA region | `PREFERRED_REGION` on `pia-config` | `ca_toronto`, a CA region with port forwarding |
| Ports the Service reaches | `VPN_INPUT_PORTS` on `gluetun`, comma separated | none; 8000 is always open |
| Port forwarding | `VPN_PORT_FORWARDING=on` and the up and down commands on `gluetun` | off |
| Liveness probe | the app container's `livenessProbe`, resolving a cluster name as the app's user | none |

## Acceptance test

Before a pod joins the stack, record in its PR:

- its public IP is a PIA address in its region: `kubectl -n media exec <pod> -c gluetun -- wget -qO- https://ipinfo.io`;
- with the tunnel cut (`ip link set tun0 down` in the gluetun container, which names the WireGuard link `tun0`), outbound traffic from the app stops while a cluster Service still answers;
- after `kill 1` in the gluetun container, the app still resolves a cluster name.
- while gluetun is down after that kill, `iptables -S` shows DROP policies.
