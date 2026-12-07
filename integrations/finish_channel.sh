#!/usr/bin/env bash
set -eo pipefail
cd /root/forensictool-fabric-v2/test-network
export PATH="/root/forensictool-fabric-v2/bin:$PATH"
export FABRIC_CFG_PATH=/root/forensictool-fabric-v2/config
export VERBOSE=false
source scripts/utils.sh
source scripts/envVar.sh
source scripts/setAnchorPeer.sh 1 forensic
source scripts/setAnchorPeer.sh 2 forensic
