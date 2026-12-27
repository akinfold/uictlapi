#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

docker buildx version
docker info >/dev/null

check_id="uictlapi-check-$(date +%s)-$$"
amd64_image="${check_id}:amd64"
arm64_image="${check_id}:arm64"
container_name="${check_id}-smoke"

cleanup() {
    docker container rm --force "$container_name" >/dev/null 2>&1 || true
    docker image rm --force "$amd64_image" "$arm64_image" >/dev/null 2>&1 || true
}
trap cleanup EXIT

# Single-platform loads work with the default Docker driver and rootless Docker.
for architecture in arm64 amd64; do
    image="${check_id}:${architecture}"
    docker buildx build --builder default --pull --no-cache \
        --platform "linux/${architecture}" --load --tag "$image" .
    actual_platform=$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")
    if [[ "$actual_platform" != "linux/${architecture}" ]]; then
        echo "Expected linux/${architecture}, got ${actual_platform}" >&2
        exit 1
    fi
done

docker run --name "$container_name" --rm --network none \
    --platform linux/amd64 "$amd64_image" --help
docker run --name "$container_name" --rm --network none \
    --platform linux/amd64 "$amd64_image" --version
docker run --name "$container_name" --rm --network none \
    --platform linux/amd64 --entrypoint python "$amd64_image" -c '
import importlib.metadata
import os
import pwd
import shutil

import click
import requests
import requests_unifi_auth
import uictlapi

assert os.getuid() != 0, "The image must run as a non-root user"
assert pwd.getpwuid(os.getuid()).pw_name == "app"
assert os.getcwd() == "/app"
assert os.access(os.path.expanduser("~"), os.W_OK)
assert shutil.which("gcc") is None, "The runtime must not include a compiler"
assert importlib.metadata.version("uictlapi") == uictlapi.__version__
'
