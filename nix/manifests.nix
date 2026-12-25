{
  lib,
  pkgs,
  kubeVersion,
}:
let
  # The CRD group/versions rosequartz serves, for charts that ask .Capabilities.
  # Helm already answers yes for every built-in API.
  apiVersions = [
    "gateway.networking.k8s.io/v1"
  ];

  # Kinds that take no namespace. A cluster-scoped custom resource joins this list with the chart that renders it.
  clusterScoped = [
    "APIService"
    "CSIDriver"
    "ClusterRole"
    "ClusterRoleBinding"
    "CustomResourceDefinition"
    "IngressClass"
    "MutatingWebhookConfiguration"
    "Namespace"
    "PersistentVolume"
    "PriorityClass"
    "RuntimeClass"
    "StorageClass"
    "ValidatingAdmissionPolicy"
    "ValidatingAdmissionPolicyBinding"
    "ValidatingWebhookConfiguration"
  ];

  callPackage = lib.callPackageWith (
    pkgs
    // {
      fetchOciChart = callPackage ./fetch-oci-chart.nix { };
      mkApp = callPackage ./mk-app.nix { inherit kubeVersion apiVersions clusterScoped; };
    }
  );

  # Every default.nix under apps/ and infrastructure/ is an app, rendered at its own path.
  apps =
    lib.pipe
      [ ../apps ../infrastructure ]
      [
        (lib.concatMap lib.filesystem.listFilesRecursive)
        (lib.filter (file: baseNameOf file == "default.nix"))
        (map (file: {
          name = lib.removePrefix "./" (lib.path.removePrefix ../. (dirOf file));
          value = callPackage file { };
        }))
        lib.listToAttrs
      ];
in
pkgs.linkFarm "manifests" (
  apps
  // {
    clusters = builtins.path {
      name = "clusters";
      path = ../clusters;
    };
  }
)
