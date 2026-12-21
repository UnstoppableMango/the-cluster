{ pkgs }:
pkgs.fetchurl {
  name = "cert-manager-crds.yaml";
  url = "https://github.com/cert-manager/cert-manager/releases/download/v1.22.0/cert-manager.crds.yaml";
  hash = "sha256-F2zGSyWw/gaLwuX0dNKeDi8REU0cyeMT3V5QNb5Izxw=";
}
