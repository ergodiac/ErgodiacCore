#!/bin/sh
# Download the check tools that uv and cargo do not manage into .tools/bin, and verify them.
# Linux only. On other systems, install the same versions of cargo-deny and gitleaks yourself.
set -eu
cd "$(dirname "$0")/.."

deny=0.22.3
gitleaks=8.30.1

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64)
    deny_target=x86_64-unknown-linux-musl
    deny_sum=f035cdae94653ba549241b4ef9e442b35649e9f7f5c1ee462381571763a9ff8c
    gitleaks_target=linux_x64
    gitleaks_sum=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
    ;;
  Linux-aarch64)
    deny_target=aarch64-unknown-linux-musl
    deny_sum=7058ed596d0c395c793f8b9da2a5f9c1701bcf80988bead0e3774b30fc15b68d
    gitleaks_target=linux_arm64
    gitleaks_sum=e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080
    ;;
  *)
    echo "No download for this system. Install cargo-deny $deny and gitleaks $gitleaks." >&2
    exit 1
    ;;
esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p .tools/bin

# fetch URL SHA256: download an archive, check it, and unpack it into $work.
fetch() {
  curl --fail --silent --show-error --location --retry 3 --output "$work/archive" "$1"
  echo "$2  $work/archive" | sha256sum --check --quiet
  tar -xzf "$work/archive" -C "$work"
}

name="cargo-deny-$deny-$deny_target"
fetch "https://github.com/EmbarkStudios/cargo-deny/releases/download/$deny/$name.tar.gz" "$deny_sum"
mv "$work/$name/cargo-deny" .tools/bin/

name="gitleaks_${gitleaks}_$gitleaks_target"
fetch "https://github.com/gitleaks/gitleaks/releases/download/v$gitleaks/$name.tar.gz" "$gitleaks_sum"
mv "$work/gitleaks" .tools/bin/

.tools/bin/cargo-deny --version
.tools/bin/gitleaks version
