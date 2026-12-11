# arc-runners

## Measurements

These numbers size the runner template in `helm-release.yml`, and `apps/unmango-runners` and `charts/arc-runner-scale-set` share them.

- An idle runner uses about 1m CPU and 60Mi.
  When requests matched the limits, each replica reserved 8 cores and runners doing nothing filled gaea.
- `init-dind-externals` copies about 600 MB of node runtimes.
- Unbounded fan-out put 39 runners on one node (#4436).
  runc's `openat2` gives up after a 2ms retry deadline while the mount table changes, which is what broke dind.
- The `work` volume uses `standard-rwo`, not `fast-rwo`.
  On 2026-11-27 the runners filled the SSD tier, about 2 TB usable: one OSD reached its full ratio, and every pool on it stopped taking writes.
  Deleting an RBD image needs writes too, so the volumes of finished runners could not be deleted, and 163 of them piled up in two days.
  The HDD pool has over 100 TiB free, so runner churn cannot fill it.
