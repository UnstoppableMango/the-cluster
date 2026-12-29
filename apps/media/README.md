# media

## Plex backups

Velero's daily schedules take `plex-config-v2` to Backblaze and the in-cluster store.
The whole claim is backed up, caches and preview thumbnails included, because Velero cannot exclude paths inside a volume.
If the backups grow too large, move `Media/`, where the thumbnails live, onto a claim with no backup labels.

The snapshot is only crash-consistent, which SQLite recovers from like a power cut.
Plex also copies its databases every three days to dated files beside them in `Plug-in Support/Databases/`, which the backup includes.

### Restoring

Flux recreates a deleted claim empty, so suspend the Kustomization as well as the HelmRelease.
The subshell stops at the first step that fails:

```sh
(
  set -eu
  flux -n flux-system suspend kustomization apps-media
  flux -n media suspend helmrelease plex
  kubectl -n media scale statefulset plex-plex-media-server --replicas=0
  kubectl -n media wait --for=delete pod/plex-plex-media-server-0 --timeout=5m
  kubectl -n media delete pvc plex-config-v2
  velero backup get # pick the newest Completed thecluster-daily or backblaze-daily
  read -r -p 'backup: ' backup
  velero restore create --from-backup "$backup" --include-namespaces media \
    --include-resources persistentvolumeclaims,persistentvolumes \
    --selector app.kubernetes.io/name=plex --wait
  kubectl -n media scale statefulset plex-plex-media-server --replicas=1
  flux -n media resume helmrelease plex
  flux -n flux-system resume kustomization apps-media
)
```

If the restored database will not open, scale Plex to 0 again and, in `Plug-in Support/Databases/`, replace `com.plexapp.plugins.library.db` and `com.plexapp.plugins.library.blobs.db` with their newest dated copies, deleting their `-wal` and `-shm` files.

## Configarr

`configarr-cronjob.yml` applies `configarr-config.yml` to Sonarr, Sonarr 4K, Radarr and Radarr 4K at 04:00 Chicago time.
It manages the TRaSH profiles and custom formats, quality sizes, naming, root folders, the qBittorrent download clients and hardlinks. Settings it does not manage survive a run, even when changed in a UI.
It deletes no profile, custom format or download client it does not manage, but `root_folders` is the whole list: a root folder added in a UI and not in `configarr-config.yml` is removed on the next run.
Setting `DRY_RUN` to `"true"` on the CronJob makes a run only log what it would change.

To run it now and read what it changed:

```sh
job="configarr-manual-$(date +%s)"
kubectl -n media create job --from=cronjob/configarr "$job"
kubectl -n media logs -f "job/$job"
```

Anime is a series type in Sonarr, not a root folder setting.
Add an anime series under `/data/anime/media` with the `[Anime] Remux-1080p` profile, the Anime series type and the `anime` tag, which sends its downloads to the `anime` category.

## Seerr

Seerr is public at `requests.thecluster.io` through the Cloudflare tunnel, the one media UI outside the LAN.
It signs people in with their Plex accounts, so only accounts the Plex server is shared with get in.
Its lookups to TMDB and plex.tv leave through the VPN Component, and it reaches Plex, Sonarr and Radarr over their Services.

Its settings live in its UI and on the `seerr-config` claim.
On a fresh claim, the first Plex account to sign in becomes the owner, so finish the setup as soon as the pod is Ready:

1. Sign in with Erik's Plex account.
2. Under Plex, use `plex-plex-media-server.media.svc.cluster.local`, port 32400, without SSL, and sync the libraries.
3. Under Services, add Radarr at `radarr`, port 7878, as the default server, and Radarr 4K at `radarr-4k`, port 7878, as the default 4K server.
   Each takes its key from the `arr-api-keys` Secret, and its root folder and profile from what Configarr set.
4. Add Sonarr at `sonarr`, port 8989, and Sonarr 4K at `sonarr-4k`, port 8989, the same way, with `/data/anime/media` as Sonarr's anime root folder.
5. Under General, set the Application URL to `https://requests.thecluster.io` and turn on Enable Proxy Support, since requests arrive through Envoy.
6. Under Users, turn on Enable Plex Sign-In and set the default permissions to Request and Auto-Approve, without any 4K permission.

The owner has every permission, 4K included, so Erik needs no grant of his own.
