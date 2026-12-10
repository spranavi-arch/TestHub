#!/bin/sh
# Builds TestHub's production image in Azure Container Registry (no Docker needed locally) and
# prints the tag to deploy. The browser extension inside it is built for TESTHUB_URL, so the zip
# people download signs in to this TestHub.
#
#   sh infra/scripts/build-image.sh <registry-name> https://testhub.cloudlex.com [tag]
#
# The tag defaults to the current commit, so every image is traceable to its code.
set -eu

REGISTRY="${1:?usage: build-image.sh <registry-name> <https://address> [tag]}"
ADDRESS="${2:?usage: build-image.sh <registry-name> <https://address> [tag]}"
TAG="${3:-$(git rev-parse --short=12 HEAD)}"

case "$ADDRESS" in
  https://*) ;;
  *) echo "The address must start with https://" >&2; exit 1 ;;
esac
if [ -n "$(git status --porcelain)" ]; then
  echo "Note: you have uncommitted changes; they are included in this image." >&2
fi

az acr build --registry "$REGISTRY" --image "testhub:$TAG" \
  --file Dockerfile.prod --build-arg "TESTHUB_URL=$ADDRESS" .
echo "Built testhub:$TAG"
