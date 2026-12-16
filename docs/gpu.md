# GPUs

rosequartz has two NVIDIA GPUs, one per node:

| Node   | GPU                                  | Driver                              | Holder            |
| ------ | ------------------------------------ | ----------------------------------- | ----------------- |
| apollo | GeForce GTX 1060 6GB (GP106, Pascal) | proprietary, 580 branch             | none              |
| vrk8s1 | GeForce RTX 2080 Ti (TU102, Turing)  | open kernel module, nixpkgs default | Plex's transcoder |

Pods reach them through the `nvidia` RuntimeClass and the `nvidia.com/gpu` extended resource.
The manifests are in `infrastructure/controllers/nvidia-system/`.

## Pod recipe

```yaml
spec:
  runtimeClassName: nvidia
  containers:
    - name: cuda
      image: nvcr.io/nvidia/cuda:12.9.1-base-ubuntu24.04
      resources:
        limits:
          nvidia.com/gpu: 1
```

Both halves are needed.
The resource limit is what the device plugin allocates against and what sets `NVIDIA_VISIBLE_DEVICES` to the GPU's UUID.
The RuntimeClass is what reads that variable and mounts the device nodes, the driver libraries and `nvidia-smi` into the container; without it the container starts with no GPU at all.
The class also schedules the pod onto a GPU node, through its `nvidia.com/gpu.present` node selector, but not onto a particular one, so a pod that needs a given card adds a `kubernetes.io/hostname` selector.

apollo's 580 branch is the last to support Pascal, and CUDA 13 dropped Pascal as a target, so images for apollo must be built against CUDA 12.

A GPU goes to one pod at a time, except on nodes labeled `nvidia.com/device-plugin.config=time-sliced`.
There the device plugin advertises each GPU twice, and two pods share it with no memory isolation.
vrk8s1 is labeled, so Plex and one other GPU pod can run on the 2080 Ti together.

## Plex

Plex (`apps/media/plex-helm-release.yml`) takes one of vrk8s1's two 2080 Ti slots for hardware transcoding.
The chart's `pms.gpu.nvidia.enabled` adds the `nvidia.com/gpu` limit and the `video` driver capability NVENC and NVDEC need.
It also sets `NVIDIA_VISIBLE_DEVICES=all`, overriding the device plugin's UUID, which is harmless only while vrk8s1 has one card.
A transcode the GPU handles shows `(hw)` beside it in Plex's dashboard.

## Node configuration

The host side is in `UnstoppableMango/nixos`, `modules/gpu-worker`, which apollo and vrk8s1 import:

- the NVIDIA driver with `nvidia-persistenced`; apollo overrides it to the proprietary 580 branch in `machines/apollo/configuration.nix`
- `hardware.nvidia-container-toolkit`, which writes a CDI spec to `/run/cdi` on boot, naming devices by UUID to match what the device plugin hands out
- a containerd handler `nvidia`: runc behind `nvidia-container-runtime.cdi`, which resolves `NVIDIA_VISIBLE_DEVICES` against that spec

`clan/rosequartz-cluster.nix` labels both nodes `nvidia.com/gpu.present=true`.
The device plugin chart's default affinity selects on that label, and the plugin itself runs under the `nvidia` class, since it needs NVML from the host.
