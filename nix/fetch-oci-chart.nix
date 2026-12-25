{
  lib,
  runCommand,
  kubernetes-helm,
  cacert,
}:
# The hash is the flat sha256 of the chart's .tgz, which is its layer digest in the registry.
{
  url,
  version,
  hash,
}:
runCommand "${baseNameOf url}-${version}.tgz"
  {
    nativeBuildInputs = [ kubernetes-helm ];
    SSL_CERT_FILE = "${cacert}/etc/ssl/certs/ca-bundle.crt";
    impureEnvVars = lib.fetchers.proxyImpureEnvVars;
    outputHash = hash;
    outputHashMode = "flat";
  }
  ''
    HOME=$TMPDIR helm pull ${url} --version ${version}
    mv ./*.tgz $out
  ''
