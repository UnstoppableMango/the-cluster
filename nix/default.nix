{
  perSystem =
    {
      self',
      inputs',
      pkgs,
      lib,
      ...
    }:
    let
      callPackage = lib.callPackageWith (pkgs // packages);
      inherit (self'.legacyPackages) kubelib;

      packages = {
        validate-flux = callPackage ./validate.nix { };
        cert-manager-crds = callPackage ./cert-manager-crds.nix { };
        thecluster-crds = callPackage ./crds.nix { inherit kubelib; };

        # The minor is the one cairn runs on rosequartz, versions.kubernetes in nixos' clan/rosequartz-cluster.nix.
        manifests = callPackage ./manifests.nix {
          inherit pkgs;
          kubeVersion = inputs'.kubepkgs.legacyPackages.kubernetes."1.37".kubectl.version;
        };

        # Compares the rendered apps with the cluster the current kubeconfig points at.
        diff = pkgs.writeShellApplication {
          name = "diff";
          runtimeInputs = [ pkgs.kubectl ];
          text = ''
            mapfile -t trees < <(find -L ${packages.manifests} -mindepth 1 -maxdepth 1 -not -name clusters)
            exec kubectl diff --recursive "''${trees[@]/#/--filename=}" "$@"
          '';
        };
      };
    in
    {
      inherit packages;

      # A file is named for its object's kind, namespace and name, so two apps rendering one object share a file name.
      checks.manifests-unique = pkgs.runCommand "manifests-unique-check" { } ''
        twice=$(find -L ${packages.manifests} -path '*/clusters' -prune -o -type f -printf '%f\n' | sort | uniq -d)
        if [ -n "$twice" ]; then
          echo "rendered by more than one app:" $twice >&2
          exit 1
        fi
        touch $out
      '';

      checks.validate-flux =
        let
          # The trees Flux applies, so a docs or hack/ change reuses the result.
          src = lib.fileset.toSource {
            root = ../.;
            fileset = lib.fileset.unions [
              ../apps
              ../clusters
              ../infrastructure
            ];
          };
        in
        pkgs.runCommand "validate-flux-check" { } ''
          ${packages.validate-flux}/bin/validate-flux --dir ${src}
          touch $out
        '';

      # promtool test rules over every *.test.yml beside the PrometheusRules it names.
      checks.prometheus-rules =
        let
          src = lib.fileset.toSource {
            root = ../.;
            fileset = lib.fileset.intersection (lib.fileset.fileFilter (f: f.hasExt "yml") ../.) (
              lib.fileset.unions [
                ../apps
                ../infrastructure
              ]
            );
          };
        in
        pkgs.runCommand "prometheus-rules-check"
          {
            nativeBuildInputs = with pkgs; [
              prometheus.cli
              yq-go
            ];
          }
          ''
            cp -r ${src} tree
            chmod -R u+w tree
            # promtool reads rule files, not PrometheusRule objects. yq -i rewrites only its first file.
            grep -rlx 'kind: PrometheusRule' tree | xargs -r -n1 yq -i '.spec'
            find tree -name '*.test.yml' -print0 | xargs -0 -r promtool test rules
            touch $out
          '';

      checks.hack-scripts =
        let
          src = lib.fileset.toSource {
            root = ../hack;
            fileset = lib.fileset.fileFilter (f: f.hasExt "mjs") ../hack;
          };
        in
        pkgs.runCommand "hack-scripts-check" { nativeBuildInputs = [ pkgs.nodejs ]; } ''
          cd ${src}
          node --test '*.test.mjs'
          touch $out
        '';

      checks.vpn-monitor =
        let
          src = lib.fileset.toSource {
            root = ../apps/media;
            fileset = lib.fileset.fileFilter (f: f.hasExt "py") ../apps/media;
          };
        in
        pkgs.runCommand "vpn-monitor-check" { nativeBuildInputs = [ pkgs.python3 ]; } ''
          cd ${src}
          python3 -m unittest test_vpn_monitor
          touch $out
        '';
    };
}
