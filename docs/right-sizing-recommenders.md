# Right-sizing recommenders

This document compares tools that could recommend container requests and limits on rosequartz without a controller that fights Flux.
It answers [#5115](https://github.com/UnstoppableMango/the-cluster/issues/5115).
Nothing here is deployed.

## Summary

Recommendation: none of the tools.
Each tool fails at least one criterion that matters here, and the recorded series in `infrastructure/configs/monitoring-system/` already hold most of what a recommender needs.
[What to do instead](#what-to-do-instead) sketches a small follow-up that adds recommended values to those series.

| Tool                     | Flux                        | Data source                         | Interactive vs Batch         | Coverage                       | Cost                                    |
| ------------------------ | --------------------------- | ----------------------------------- | ---------------------------- | ------------------------------ | --------------------------------------- |
| VPA, `updateMode: "Off"` | Safe                        | Own history, 8 days                 | One strategy per recommender | No init containers             | Recommender pod, CRDs, a VPA per workload |
| Goldilocks               | Safe, but writes VPAs       | VPA's                               | No                           | Same as VPA                    | VPA recommender, controller, dashboard  |
| KRR                      | Safe as a CLI               | Existing Prometheus, 14 days        | Only with custom Python      | No init containers             | A CronJob or a manual run               |
| resizeback (PRs)         | No Flux support             | VPA, or KRR JSON                    | No                           | No init containers or CronJobs | Operator, CRDs, a Git credential        |
| Recorded series (today)  | Safe, read only             | Existing Prometheus and `longterm`  | After a label join           | Init containers included       | Already running                         |

Source permalinks are pinned to the commits read on 2026-12-25:
[kubernetes/autoscaler `e74ca6b`](https://github.com/kubernetes/autoscaler/tree/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler),
[FairwindsOps/goldilocks `6311d4a`](https://github.com/FairwindsOps/goldilocks/tree/6311d4acaaccd91ce3f3bbace46646900c9880ee),
[robusta-dev/krr `d1ea9c9`](https://github.com/robusta-dev/krr/tree/d1ea9c995c78297f4a22a1db957aa008bf92757c),
[spro1/resizeback `2c5cc9d`](https://github.com/spro1/resizeback/tree/2c5cc9d44c9d39f563cb46bbfaf8f0ef7ca96cf2).

## Criteria

- **Flux:** the tool must not write to an object Flux owns, and must not evict pods to apply a value.
  Recommend-only output or a pull request passes.
- **Data source:** the tool reads the existing Prometheus or the `longterm` series, or it keeps its own history.
  The main Prometheus keeps raw series for 15 days (`infrastructure/controllers/monitoring-system/helm-release.yml`).
  `longterm` keeps only the federated recorded series, for 90 days.
- **Interactive vs Batch:** `CONTEXT.md` defines both kinds.
  A Batch request is steady-state use, with a CPU limit.
  A workload that holds a leader lease or serves a dataplane omits the CPU limit, whatever its kind.
  An Interactive request covers the burst, with no CPU limit.
  The pod-template label `thecluster.io/workload: interactive` marks the kind.
- **Coverage:** the sweeps (#5111 to #5114) found that init containers, sidecars and hook jobs miss requests most often.
- **Cost:** what the tool runs in the cluster or in CI, and the upkeep it adds.

## VPA in recommend-only mode

**Flux: passes.**
With `updateMode: "Off"`, VPA "does not automatically change the resource requirements of the pods" ([quickstart.md#L38](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/docs/quickstart.md#L38)).
Only the recommender is needed, so the updater and the admission webhook stay uninstalled ([Goldilocks installation.md#L25](https://github.com/FairwindsOps/goldilocks/blob/6311d4acaaccd91ce3f3bbace46646900c9880ee/docs/installation.md#L25)).
The recommender writes to the `status` of VerticalPodAutoscaler objects, which Flux would apply from this repository but does not reconcile in `status`.

**Data source: its own history.**
The default storage is `checkpoint`, a CRD the recommender writes; `--storage=prometheus` reads history from Prometheus instead ([flags.md#L142](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/docs/flags.md#L142), [faq.md#L135-L159](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/docs/faq.md#L135-L159)).
It reads raw cAdvisor series, by default 8 days of them at 1 hour resolution ([flags.md#L86-L89](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/docs/flags.md#L86-L89)), so it cannot use `longterm`.
Its label defaults (`job="kubernetes-cadvisor"`, `up{job="kubernetes-pods"}`, `kubernetes_pod_name`) are not the labels kube-prometheus-stack writes, so each needs a flag override ([flags.md#L112-L127](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/docs/flags.md#L112-L127)).
The memory model keeps one peak per 24 hours over 8 intervals ([flags.md#L108-L109](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/docs/flags.md#L108-L109)).

**Interactive vs Batch: one strategy per recommender.**
The CPU target is one percentile for the whole recommender, 0.9 by default, with a 15% margin ([flags.md#L132-L143](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/docs/flags.md#L132-L143)).
A second recommender with other flags can run under its own `--recommender-name`, and each VPA picks one through `spec.recommenders` ([flags.md#L136](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/docs/flags.md#L136), [types.go#L112](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/pkg/apis/autoscaling.k8s.io/v1/types.go#L112)).
The choice is made in each VPA object, not from the pod-template label.
The minimum recommendation is 25m CPU and 250 MB memory per pod, far above the 10m/32Mi floor in `AGENTS.md`, until a flag lowers it ([flags.md#L121-L122](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/docs/flags.md#L121-L122)).

**Coverage: no init containers.**
The recommender drops every sample from an init container ([cluster_feeder.go#L497-L501](https://github.com/kubernetes/autoscaler/blob/e74ca6b38ff380c6d4a5023b25285657e3ba8ed5/vertical-pod-autoscaler/pkg/recommender/input/cluster_feeder.go#L497-L501)).
Native sidecars are init containers, so they get no recommendation either.
Ordinary sidecars under `containers` are covered.
A hook Job gets one only if a VPA targets it, and Helm usually deletes the Job after it runs.

**Cost:** a recommender Deployment, the VerticalPodAutoscaler and VerticalPodAutoscalerCheckpoint CRDs, and metrics-server, which rosequartz already runs.
Each workload needs a VPA manifest in this repository, so every chart release adds one file per Deployment, StatefulSet or DaemonSet.

## Goldilocks

**Flux: passes, with a caveat.**
The controller creates a VPA for each workload in a namespace labelled `goldilocks.fairwinds.com/enabled=true`, with update mode `off` by default ([advanced usage](https://goldilocks.docs.fairwinds.com/advanced)).
Those VPAs are cluster state that is not in Git.
Flux does not own them, so it does not prune them, but nothing reviews them either.
A namespace or workload label can change the update mode, so a typo is one label away from pod evictions, if the VPA updater were installed.

**Data source: VPA's.**
Goldilocks "doesn't do any recommending of resource requests/limits by itself"; it reads the VPA recommender ([faq.md#L12](https://github.com/FairwindsOps/goldilocks/blob/6311d4acaaccd91ce3f3bbace46646900c9880ee/docs/faq.md#L12)).
Everything in the VPA section applies.

**Interactive vs Batch: no.**
The dashboard shows two views: `Guaranteed` sets request and limit to the VPA target, and `Burstable` sets the request to `lowerBound` and the limit to `upperBound` ([faq.md#L51-L54](https://github.com/FairwindsOps/goldilocks/blob/6311d4acaaccd91ce3f3bbace46646900c9880ee/docs/faq.md#L51-L54)).
Neither is the Interactive rule (burst request, no CPU limit) or the Batch rule (steady-state request, CPU limit).

**Coverage:** the same as VPA.
`goldilocks.fairwinds.com/exclude-containers` can hide containers, but cannot add init containers ([advanced usage](https://goldilocks.docs.fairwinds.com/advanced)).

**Cost:** the VPA recommender, metrics-server ([installation.md#L13](https://github.com/FairwindsOps/goldilocks/blob/6311d4acaaccd91ce3f3bbace46646900c9880ee/docs/installation.md#L13)), a controller and a dashboard Deployment, and a namespace label on each namespace to cover.

## KRR

**Flux: passes as a CLI.**
KRR is a CLI that reads Prometheus and prints recommendations ([README.md#L61](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/README.md#L61)).
It can also run in the cluster as a Job, with a ClusterRole that only gets, lists and watches ([README.md#L206-L209](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/README.md#L206-L209), [krr-in-cluster-job.yaml](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/docs/krr-in-cluster/krr-in-cluster-job.yaml)).
The separate KRR Enforcer is a mutating webhook that patches pods at creation and needs a Robusta SaaS account ([enforcer/README.md#L1-L14](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/enforcer/README.md#L1-L14)).
The Enforcer fails the Flux criterion and is out of scope.
Pull requests come only from the Robusta SaaS platform ([README.md#L266-L276](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/README.md#L266-L276)).

**Data source: the existing Prometheus.**
It queries `container_cpu_usage_seconds_total` and `container_memory_working_set_bytes{job="kubelet", metrics_path="/metrics/cadvisor"}`, which kube-prometheus-stack already scrapes ([README.md#L127-L131](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/README.md#L127-L131), [README.md#L460-L474](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/README.md#L460-L474)).
The default history is 14 days ([strategies.py#L47-L48](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/robusta_krr/core/abstract/strategies.py#L47-L48)), which fits the 15-day retention.
The queries are fixed, so it cannot read `longterm` ([README.md#L474](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/README.md#L474)).

**Interactive vs Batch: only with custom Python.**
The `simple` strategy sets the CPU request at p95 with no limit, and memory request and limit at the peak plus 15% ([simple.py#L28-L30](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/robusta_krr/strategies/simple.py#L28-L30), [simple.py#L138](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/robusta_krr/strategies/simple.py#L138), [simple.py#L181](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/robusta_krr/strategies/simple.py#L181)).
That is neither kind: Batch wants a CPU limit, and the memory limit in `AGENTS.md` is two to three times the peak.
`--selector` filters on the workload's own labels, which it passes to the list call ([kubernetes/\_\_init\_\_.py#L303](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/robusta_krr/core/integrations/kubernetes/__init__.py#L303)), and the scanned object carries only `metadata.labels` ([kubernetes/\_\_init\_\_.py#L241-L246](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/robusta_krr/core/integrations/kubernetes/__init__.py#L241-L246)).
The kind label is on the pod template, so a split by kind needs a custom strategy ([README.md#L112](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/README.md#L112)) that reaches into a private attribute for the template.

**Coverage: no init containers.**
Every lister reads `spec.template.spec.containers` and never `initContainers`, so it covers ordinary sidecars but not native ones ([kubernetes/\_\_init\_\_.py#L419-L535](https://github.com/robusta-dev/krr/blob/d1ea9c995c78297f4a22a1db957aa008bf92757c/robusta_krr/core/integrations/kubernetes/__init__.py#L419-L535)).
It does list Jobs and CronJobs, but a deleted hook Job is no longer there to list.

**Cost:** nothing that runs all the time.
nixpkgs packages it, at 1.28.0 on the commit read ([package.nix](https://github.com/NixOS/nixpkgs/blob/23bf3288d87fd6d46b0f2ef6e7050b770839f5d6/pkgs/by-name/kr/krr/package.nix)), and it pins Pydantic 1 to stay on Python 3.13.
Prometheus is LAN-only, so a run happens in the cluster or through Remote Control on hades, the same as the Prometheus queries the sweeps ran.

## Tools that open pull requests

[resizeback](https://github.com/spro1/resizeback/blob/2c5cc9d44c9d39f563cb46bbfaf8f0ef7ca96cf2/README.md) is the only open-source tool found that turns recommendations into pull requests.
It is alpha, at `v0.1` ([ROADMAP.md#L7](https://github.com/spro1/resizeback/blob/2c5cc9d44c9d39f563cb46bbfaf8f0ef7ca96cf2/ROADMAP.md#L7)).

**Flux: fails today.**
It does not support Flux, inline Helm values, charts pulled from a Helm repository, CronJobs or init containers ([README.md, Not supported yet](https://github.com/spro1/resizeback/blob/2c5cc9d44c9d39f563cb46bbfaf8f0ef7ca96cf2/README.md#not-supported-yet)).
Most workloads here are HelmReleases with inline values from a Helm repository, so even a hand-written `SourceBinding` would not reach them.
A Flux resolver, CronJobs and init containers are planned for `v0.2` in May 2027 ([ROADMAP.md#L8](https://github.com/spro1/resizeback/blob/2c5cc9d44c9d39f563cb46bbfaf8f0ef7ca96cf2/ROADMAP.md#L8)).

**Data source:** VPA status in the operator, KRR JSON in the CLI ([architecture.md#L30](https://github.com/spro1/resizeback/blob/2c5cc9d44c9d39f563cb46bbfaf8f0ef7ca96cf2/docs/architecture.md#L30)), so it inherits their limits.

**Interactive vs Batch: no.**
Limits follow one per-policy strategy, `requestsOnly` or `keepRatio` ([architecture.md#L95](https://github.com/spro1/resizeback/blob/2c5cc9d44c9d39f563cb46bbfaf8f0ef7ca96cf2/docs/architecture.md#L95)).
A policy selects workloads by workload label ([usage.md#L95](https://github.com/spro1/resizeback/blob/2c5cc9d44c9d39f563cb46bbfaf8f0ef7ca96cf2/docs/usage.md#L95)).

**Cost:** an operator, three CRDs, VPA, and a GitHub credential that can push and open pull requests ([README.md, Security](https://github.com/spro1/resizeback/blob/2c5cc9d44c9d39f563cb46bbfaf8f0ef7ca96cf2/README.md#security)).

Commercial products that open pull requests were not scored: each needs a vendor account.

## What the recorded series already do

`workload-requests-rules.yml` records, per namespace, owning workload and container:

- the 5-minute CPU rate and memory working set, init containers included;
- current requests, and a series for each request that is missing;
- the 14-day p95 of CPU and memory, recomputed hourly.

Only the throttling series in `workload-cpu-rules.yml` carry `label_thecluster_io_workload`, joined from `kube_pod_labels`.
The usage and request series do not carry it yet.
The series are keyed on the owning workload through `namespace_workload_pod:kube_pod_owner:relabel`, so a replaced pod keeps its history.
Hook Jobs show up for the time they ran.
None of the tools above sees more than this, and each sees less.

## What to do instead

Add the recommendation itself as recording rules, and show it beside the current request on the Workload resources dashboard.
This is a sketch for a follow-up ticket, not part of this change.

- **Kind label:** join `kube_pod_labels{job="kube-state-metrics"}` at pod level with `group_left (label_thecluster_io_workload)` before aggregation, as `workload-cpu-rules.yml` does, and keep the label in the usage rules.
  An empty value is a Batch workload.

- **Batch:** CPU request is the 14-day p95 of the CPU rate, rounded up.
  Memory request is the 14-day p95 of the working set.
- **Interactive:** CPU request is the 14-day peak of the CPU rate, which needs a `max_over_time` rule beside the p95 one.
  Memory request is the 14-day peak.
- **Both:** floor at 10m and 32Mi, as `AGENTS.md` says.
  Memory limit is two to three times the 14-day peak.
  `longterm` evaluates no rules, so a rule cannot see the 90-day peak.
  The dashboard can show it beside the rule, as `max_over_time` over `longterm`'s `max_1d` series.

The rules are tested with `promtool` through `checks.prometheus-rules`, like the existing ones.
A person, or an agent working a sweep ticket, still edits the manifests and opens the pull request, so Flux stays the only writer.

Revisit resizeback when it supports Flux and inline HelmRelease values.
It could then take recommendations from this repository's rules if it gains a Prometheus input, or from KRR JSON otherwise.
