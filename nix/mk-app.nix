{
  lib,
  runCommand,
  writeText,
  kubernetes-helm,
  kustomize,
  yq-go,
  kubeVersion,
  apiVersions,
  clusterScoped,
}:
# One Flux Kustomization path, rendered to one file per object.
# `src` is the directory, whose kustomization.yaml lists its plain manifests.
# `charts` maps a release name to { chart, values, includeCRDs }.
# `patches` are kustomize patches over the plain manifests and the chart output together.
{
  name,
  src,
  namespace,
  charts ? { },
  patches ? [ ],
}:
let
  # Helm installs an object that names no namespace into the release's, and helm template leaves it off.
  stamp = ''(select(.metadata.namespace == null and (.kind | test("^(${lib.concatStringsSep "|" clusterScoped})$") | not)) | .metadata.namespace) = "${namespace}"'';

  render =
    release:
    {
      chart,
      values ? { },
      includeCRDs ? true,
    }:
    ''
      helm template ${release} ${chart} --namespace ${namespace} --skip-tests \
        --kube-version ${kubeVersion} ${
          lib.concatMapStringsSep " " (v: "--api-versions ${v}") apiVersions
        } \
        ${lib.optionalString includeCRDs "--include-crds"} \
        --values ${writeText "values.json" (builtins.toJSON values)} |
        yq 'select(. != null) | ${stamp}' >charts/${release}.yaml
    '';

  kustomization = writeText "kustomization.yaml" (
    builtins.toJSON {
      resources = [ "src" ] ++ map (release: "charts/${release}.yaml") (lib.attrNames charts);
      inherit patches;
    }
  );
in
runCommand name
  {
    nativeBuildInputs = [
      kubernetes-helm
      kustomize
      yq-go
    ];
  }
  ''
    export HOME=$TMPDIR
    cp -r ${
      builtins.path {
        inherit name;
        path = src;
      }
    } src
    mkdir charts $out
    ${lib.concatStrings (lib.mapAttrsToList render charts)}
    # Applied as a plain object, a hook loses its ordering and its delete policy.
    if grep -rl 'helm.sh/hook' charts; then
      echo "${name}: a chart renders Helm hooks" >&2
      exit 1
    fi

    cp ${kustomization} kustomization.yaml
    kustomize build . >all.yaml
    all=$PWD/all.yaml
    cd $out
    yq --no-doc --split-exp '(.kind | downcase) + "-" + ([.metadata.namespace, .metadata.name] | join("-")) + ".yaml"' $all

    # Two kinds of the same name in different API groups would share a file.
    objects=$(yq --no-doc '.kind' $all | wc -l)
    files=$(find . -type f | wc -l)
    if [ "$objects" != "$files" ]; then
      echo "${name}: $objects objects rendered to $files files" >&2
      exit 1
    fi
  ''
