#!/usr/bin/env bash
# Copies one volume left over from the old cluster into the `archive` claim,
# then checks the copy file by file. The source is mounted read-only through
# a Retain PV of its own, so `clean` never touches it.
#
#   hack/archive-copy.sh rbd <image prefix> <dest>     e.g. rbd bab352fe personal/pictures
#   hack/archive-copy.sh cephfs <subvolume> <dest>     a subvolume of the `replicated` filesystem, group csi
#   kubectl -n archive logs -f job/archive-copy-<id>   # ends with "no differences" and both file counts
#   hack/archive-copy.sh clean <id>                    # the image or subvolume id the Job is named after
#
# To retry a failed Job, run `clean` and the same command again: the copy
# resumes, since rsync skips what already matches.
# Delete the source by hand only after the Job succeeded and the folder
# under the archive looks right.
set -euo pipefail

kind="$1" ref="$2"
tools=(kubectl -n rook-ceph exec deploy/rook-ceph-tools --)

if [ "$kind" = clean ]; then
	kubectl -n archive delete job "archive-copy-$ref" --ignore-not-found --wait
	kubectl -n archive delete pvc "archive-source-$ref" --ignore-not-found --wait
	kubectl delete pv "archive-source-$ref" --ignore-not-found
	exit
fi
dest="$3"

# Refuse a source that anything else still uses: a PV other than ours that
# names it, or an rbd client still watching the image.
in_use() {
	kubectl get pv -o jsonpath='{range .items[*]}{.metadata.name} {.spec.csi.volumeHandle} {.spec.csi.volumeAttributes.imageName} {.spec.csi.volumeAttributes.subvolumeName}{"\n"}{end}' |
		grep -v '^archive-source-' | grep -F -- "$1" && return
	[ "$kind" = rbd ] && "${tools[@]}" rbd status "unsafe-metadata/$1" | grep -A1 '^Watchers:' | grep -q watcher=
}

case "$kind" in
rbd)
	image="$("${tools[@]}" rbd ls unsafe-metadata | grep "^csi-vol-$ref")"
	[ "$(wc -l <<<"$image")" -eq 1 ] || {
		echo "prefix $ref matches: $image" >&2
		exit 1
	}
	id="$ref" name="$image"
	! in_use "$image" || {
		echo "$image is in use" >&2
		exit 1
	}
	# The images have no CSI omap entry, so they are static volumes named by
	# image. ext4 refuses a read-only mount whose journal needs replay, so a
	# mount that succeeds shows the whole filesystem. NOLOAD=1 mounts it anyway
	# and skips the journal, which can hide its last writes.
	source="  mountOptions: [${NOLOAD:+noload}]
  csi:
    driver: rook-ceph.rbd.csi.ceph.com
    readOnly: true
    fsType: ${FSTYPE:-ext4}
    volumeHandle: $image
    nodeStageSecretRef: {name: rook-csi-rbd-node, namespace: rook-ceph}
    volumeAttributes:
      clusterID: rook-ceph
      staticVolume: \"true\"
      pool: unsafe-metadata
      dataPool: unsafe-data
      imageName: $image
      imageFeatures: layering
      imageFormat: \"2\""
	mode=ReadWriteOnce
	;;
cephfs)
	uuid="${ref#csi-vol-}" id="${uuid%%-*}" name="$ref"
	! in_use "$uuid" || {
		echo "$ref is in use" >&2
		exit 1
	}
	# The subvolume keeps its CSI omap entry, so it is named by the handle the
	# old cluster's PV used: filesystem 3 is `replicated`.
	source="  csi:
    driver: rook-ceph.cephfs.csi.ceph.com
    readOnly: true
    volumeHandle: 0001-0009-rook-ceph-0000000000000003-$uuid
    nodeStageSecretRef: {name: rook-csi-cephfs-node, namespace: rook-ceph}
    volumeAttributes:
      clusterID: rook-ceph
      fsName: replicated
      pool: replicated-data
      subvolumeName: $ref
      subvolumeGroup: csi"
	mode=ReadOnlyMany
	;;
*)
	echo "unknown kind $kind" >&2
	exit 1
	;;
esac

kubectl apply -f - <<EOF
apiVersion: v1
kind: PersistentVolume
metadata:
  name: archive-source-$id
spec:
  capacity: {storage: 16Ti}
  accessModes: [$mode]
  persistentVolumeReclaimPolicy: Retain
  storageClassName: ""
  claimRef: {namespace: archive, name: archive-source-$id}
$source
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: archive-source-$id
  namespace: archive
spec:
  accessModes: [$mode]
  storageClassName: ""
  volumeName: archive-source-$id
  resources:
    requests: {storage: 16Ti}
---
apiVersion: batch/v1
kind: Job
metadata:
  name: archive-copy-$id
  namespace: archive
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: copy
          image: docker.io/instrumentisto/rsync-ssh:alpine3.23-r3
          env:
            - {name: DEST, value: /dst/$dest}
            - {name: SOURCE, value: $kind/$name}
          command:
            - /bin/sh
            - -c
            - |
              set -eu
              # Each folder holds one source, so a second source can never
              # overwrite files whose only copy is here.
              owner="/dst/.sources/\$(echo "\${DEST#/dst/}" | tr / _)"
              if [ -e "\$owner" ]; then
                [ "\$(cat "\$owner")" = "\$SOURCE" ] || { echo "\$DEST belongs to \$(cat "\$owner")"; exit 1; }
              elif [ -n "\$(ls -A "\$DEST" 2>/dev/null)" ]; then
                echo "\$DEST is not empty and has no owner"; exit 1
              fi
              mkdir -p /dst/.sources "\$DEST"
              echo "\$SOURCE" > "\$owner"
              rsync -aHAX --numeric-ids --exclude=/lost+found --info=stats2 /src/ "\$DEST/"
              echo "== verify"
              diff="\$(rsync -anHAX --numeric-ids --delete --checksum --itemize-changes --exclude=/lost+found /src/ "\$DEST/")"
              if [ -n "\$diff" ]; then
                echo "\$diff"
                echo "verification found differences"
                exit 1
              fi
              echo "no differences"
              src="\$(find /src -path /src/lost+found -prune -o -type f -print | wc -l)"
              dst="\$(find "\$DEST" -type f | wc -l)"
              echo "files: source \$src, archive \$dst"
              [ "\$src" -eq "\$dst" ]
          resources:
            requests: {cpu: 250m, memory: 128Mi}
            limits: {cpu: "2", memory: 1Gi}
          volumeMounts:
            - {name: src, mountPath: /src, readOnly: true}
            - {name: dst, mountPath: /dst}
      volumes:
        - name: src
          persistentVolumeClaim: {claimName: archive-source-$id, readOnly: true}
        - name: dst
          persistentVolumeClaim: {claimName: archive}
EOF
