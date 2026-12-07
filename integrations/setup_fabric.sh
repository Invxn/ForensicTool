#!/usr/bin/env bash
set -euo pipefail
# 只在本实验专用 Linux 目录运行，避免官方脚本对现有网络执行 down。
SOURCE="$(cd "$(dirname "$0")/fabric-samples" && pwd)"
DEST=/root/forensictool-fabric-v2
mkdir -p "$DEST"
cp -a "$SOURCE/." "$DEST/"
python3 - <<'PY'
from pathlib import Path
for p in Path('/root/forensictool-fabric-v2').rglob('*'):
    if p.is_file() and (p.suffix in ('.sh','.config') or p.name=='.env'):
        p.write_bytes(p.read_bytes().replace(b'\r\n',b'\n'))
PY
cd "$DEST"
if [ ! -x bin/peer ]; then
  curl -fsSL -C - --retry 4 --retry-all-errors --max-time 1800 https://github.com/hyperledger/fabric/releases/download/v2.5.12/hyperledger-fabric-linux-amd64-2.5.12.tar.gz -o /root/forensictool-fabric-2.5.12.tar.gz
  tar -xzf /root/forensictool-fabric-2.5.12.tar.gz
fi
for component in peer orderer baseos; do
  if ! docker image inspect "hyperledger/fabric-${component}:2.5.12" >/dev/null 2>&1; then
    if ! docker image inspect "ghcr.io/hyperledger/fabric-${component}:2.5.12" >/dev/null 2>&1; then
      docker pull "ghcr.io/hyperledger/fabric-${component}:2.5.12"
    fi
    docker tag "ghcr.io/hyperledger/fabric-${component}:2.5.12" "hyperledger/fabric-${component}:2.5.12"
  fi
  docker tag "hyperledger/fabric-${component}:2.5.12" "hyperledger/fabric-${component}:latest"
  docker tag "hyperledger/fabric-${component}:2.5.12" "hyperledger/fabric-${component}:2.5"
done
cd test-network
export CONTAINER_CLI_COMPOSE='docker compose'
bash network.sh up createChannel -c forensic -i 2.5.12
