# media

## Plex backups

Velero's daily schedules take `plex-config-v2` to Backblaze and the in-cluster store.
Plex's caches and generated thumbnails are left out: the `backup-excludes` init container writes them to `/config/.kopiaignore`, which Velero's Kopia data mover reads.
They regenerate on their own, so a restored server shows missing preview thumbnails until Plex's scheduled tasks rebuild them.
`Metadata/` is kept, because it holds custom artwork, and refetching the rest is slow.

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
