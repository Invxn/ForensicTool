#!/usr/bin/env bash
set -eo pipefail
if [[ ! "$1" =~ ^[a-f0-9]{40}$ ]]; then exit 2; fi
cd /root/forensictool-fabric-v2/test-network
export PATH="/root/forensictool-fabric-v2/bin:$PATH"
export FABRIC_CFG_PATH=/root/forensictool-fabric-v2/config
export VERBOSE=false
source scripts/envVar.sh
setGlobals 2 >/dev/null
printf -v query '{"Args":["Read","%s"]}' "$1"
peer chaincode query -C forensic -n forensic-anchor -c "$query"
