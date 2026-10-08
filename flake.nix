{
  description = "THECLUSTER";

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs?ref=nixos-unstable";
    flake-parts.url = "github:hercules-ci/flake-parts";
    systems.url = "github:UnstoppableMango/nix-systems";
    nix-kube-generators.url = "github:farcaller/nix-kube-generators";

    # Only a version string is read from it, so nothing of its own nixpkgs is needed.
    kubepkgs = {
      url = "github:unmango/kubepkgs";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.flake-parts.follows = "flake-parts";
      inputs.systems.follows = "systems";
      inputs.treefmt-nix.follows = "treefmt-nix";
      inputs.gomod2nix.follows = "mangopkgs/gomod2nix";
    };

    treefmt-nix.url = "github:numtide/treefmt-nix";
    treefmt-nix.inputs.nixpkgs.follows = "nixpkgs";

    mangopkgs = {
      url = "github:unmango/pkgs";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.flake-parts.follows = "flake-parts";
      inputs.systems.follows = "systems";
    };

    mynix = {
      url = "github:unstoppablemango/nix";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.flake-parts.follows = "flake-parts";
      inputs.gomod2nix.follows = "mangopkgs/gomod2nix";
      inputs.systems.follows = "systems";
      inputs.treefmt-nix.follows = "treefmt-nix";
    };
  };

  outputs =
    inputs@{ flake-parts, ... }:
    flake-parts.lib.mkFlake { inherit inputs; } {
      systems = import inputs.systems;

      imports = with inputs; [
        systems.flakeModule or { }
        treefmt-nix.flakeModule
        mynix.flakeModules.ci
        ./nix
      ];

      perSystem =
        { pkgs, system, ... }:
        {
          _module.args.pkgs = import inputs.nixpkgs {
            inherit system;
            overlays = with inputs; [
              mangopkgs.overlays.default
            ];
          };

          legacyPackages.kubelib = inputs.nix-kube-generators.lib {
            inherit pkgs;
          };

          devShells.default = pkgs.mkShellNoCC {
            packages = with pkgs; [
              bash # For copilot
              azure-cli
              crossplane-cli
              git
              nixfmt
              treefmt
              dprint
              docker
              fluxcd
              gnumake
              kubernetes-helm
              kubectl
              kubeseal
              nixfmt-tree
              nurl
              openssl
              shellcheck
              velero
              watchexec
              yq-go
            ];
          };

          treefmt = {
            programs.nixfmt.enable = true;
          };
        };
    };
}
