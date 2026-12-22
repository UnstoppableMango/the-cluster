{
  callPackage,
  fetchurl,
  kubelib,
  lib,
  symlinkJoin,
  runCommand,
  yq-go,
}:
let
  fluxSrc = callPackage ./src.nix { };

  # kubelib.fromYAML would be import-from-derivation. These manifests hold each
  # key once.
  readField =
    path: key:
    let
      lines = lib.splitString "\n" (builtins.readFile "${fluxSrc}/infrastructure/controllers/${path}");
      matches = map (builtins.match "[[:space:]]*${key}: ([^[:space:]#]+).*") lines;
    in
    builtins.head (lib.findFirst (m: m != null) (throw "no ${key} in ${path}") matches);

  downloadFluxHelmChart =
    { chartHash, releaseNamespace }:
    let
      field = file: readField "${releaseNamespace}/${file}.yml";
    in
    kubelib.downloadHelmChart {
      inherit chartHash;
      repo = field "helm-repository" "url";
      chart = field "helm-release" "chart";
      version = field "helm-release" "version";
    };

  agones = kubelib.buildHelmChart {
    name = "agones";
    chart = downloadFluxHelmChart {
      releaseNamespace = "agones-system";
      chartHash = "sha256-hJAzIEtGJaQUoAS2KOkTAA8gnJoZB1e60TucFB66mV8=";
    };
    includeCRDs = true;
  };

  cert-manager = fetchurl {
    url = "https://github.com/cert-manager/cert-manager/releases/download/v1.22.0/cert-manager.crds.yaml";
    hash = "sha256-F2zGSyWw/gaLwuX0dNKeDi8REU0cyeMT3V5QNb5Izxw=";
  };

  cert-manager-helm = kubelib.buildHelmChart {
    name = "cert-manager";
    chart = downloadFluxHelmChart {
      releaseNamespace = "cert-manager-system";
      chartHash = "sha256-wYVQXFLx1hxiNo70Q5FojZ4TEjRYM54swDegXXjJ0f0=";
    };
    includeCRDs = true;
    values = {
      installCRDs = true;
    };
  };

  cloudnative-pg = kubelib.buildHelmChart {
    name = "cloudnative-pg";
    chart = downloadFluxHelmChart {
      releaseNamespace = "cnpg-system";
      chartHash = "sha256-D9yTQtX2760EGI2pER91AaVtvy6GyUL1O1tF0fjoVsA=";
    };
    includeCRDs = true;
  };

  sliceCRDs =
    name: src:
    runCommand "${name}-crds" { } ''
      mkdir -p $out/crds
      ${lib.getExe yq-go} 'select(.kind == "CustomResourceDefinition")' ${src} >$out/crds/${name}.yml
    '';

  copyFile =
    name: src:
    runCommand "${name}-crds" { } ''
      mkdir -p $out/crds
      cp ${src} $out/crds/${name}.yml
    '';
in
symlinkJoin {
  name = "thecluster-crds";
  paths = [
    (sliceCRDs "agones" agones)
    (copyFile "cert-manager" cert-manager)
    (sliceCRDs "cert-manager-helm" cert-manager-helm)
    (sliceCRDs "cloudnative-pg" cloudnative-pg)
  ];
}
