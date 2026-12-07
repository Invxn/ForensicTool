#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST=/root/forensictool-fabric-v2
test -x "$DEST/bin/peer"
mkdir -p "$DEST/anchor-chaincode"
cp -a "$HERE/anchor-chaincode/." "$DEST/anchor-chaincode/"
cd "$DEST/test-network"
export CONTAINER_CLI_COMPOSE='docker compose'
docker tag ghcr.io/hyperledger/fabric-ccenv:2.5.12 hyperledger/fabric-ccenv:2.5
docker tag ghcr.io/hyperledger/fabric-baseos:2.5.12 hyperledger/fabric-baseos:2.5
docker tag ghcr.io/hyperledger/fabric-nodeenv:2.5 hyperledger/fabric-nodeenv:2.5
# 两组织均需要背书；原始证据和关联详情始终留在链下。
bash network.sh deployCC -c forensic -ccn forensic-anchor -ccp ../anchor-chaincode -ccl javascript -ccep "AND('Org1MSP.peer','Org2MSP.peer')"
