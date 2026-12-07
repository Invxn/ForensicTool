#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd /root/forensictool-fabric-v2/test-network
export DOCKER_SOCK=/var/run/docker.sock
docker compose -f compose/compose-test-net.yaml -f compose/docker/docker-compose-test-net.yaml -f "$HERE/peer-upgrade.yaml" up -d --no-deps peer0.org1.example.com peer0.org2.example.com
