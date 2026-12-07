#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ORG=/root/forensictool-fabric-v2/test-network/organizations/peerOrganizations/org1.example.com
# 使用原位客户端身份；只读挂载，不在项目中复制私钥，不暴露 peer 私钥。
docker run -d --name forensictool-gateway --network fabric_test -p 127.0.0.1:8767:8767 \
  --mount "type=bind,src=$HERE/gateway,dst=/app,readonly" \
  --mount "type=bind,src=$HERE/../data/anchor.json,dst=/data/anchor.json,readonly" \
  --mount "type=bind,src=$ORG/users/User1@org1.example.com/msp,dst=/identity/users/User1@org1.example.com/msp,readonly" \
  --mount "type=bind,src=$ORG/peers/peer0.org1.example.com/tls/ca.crt,dst=/identity/peers/peer0.org1.example.com/tls/ca.crt,readonly" \
  -e FABRIC_ORG_PATH=/identity -e FABRIC_PEER=peer0.org1.example.com:7051 -e FORENSIC_GATEWAY_BIND=0.0.0.0 \
  --entrypoint node hyperledger/fabric-nodeenv:2.5 /app/server.cjs
