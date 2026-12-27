{ mkApp, fetchOciChart }:
mkApp {
  name = "thecluster-lan";
  src = ./.;
  namespace = "thecluster-lan";

  charts.dashboard = {
    chart = fetchOciChart {
      url = "oci://ghcr.io/unstoppablemango/thecluster.lan/chart";
      version = "0.1.0";
      hash = "sha256-h7iaQoNhc+zUCG+YyNvB//+MLJdf1cJ6s9UbeHkBDxs=";
    };
    # https://github.com/UnstoppableMango/thecluster.lan/blob/main/charts/thecluster/values.yaml
    values = {
      fullnameOverride = "dashboard";
      image = {
        repository = "ghcr.io/unstoppablemango/thecluster.lan/dashboard";
        tag = "latest@sha256:9912386e80dee6d274b5a133b35b58832b6fb52cbf7b771ef84b3d63c062cd2d";
      };
      ingress.enabled = false;
      httpRoute = {
        enabled = true;
        parentRefs = [
          {
            name = "nginx";
            namespace = "nginx-gateway";
          }
        ];
        hostnames = [ "thecluster.lan" ];
      };
      resources = {
        requests = {
          cpu = "10m";
          memory = "32Mi";
        };
        limits = {
          cpu = "100m";
          memory = "64Mi";
        };
      };
    };
  };

  # Flux still installs the chart from these two, until something applies the rendered tree.
  # They and helm-release.yml's copy of the values go once it does.
  patches =
    map
      (kind: {
        target = { inherit kind; };
        patch = ''
          $patch: delete
          kind: ${kind}
          metadata:
            name: dashboard
        '';
      })
      [
        "HelmRelease"
        "OCIRepository"
      ];
}
