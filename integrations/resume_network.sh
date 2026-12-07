#!/usr/bin/env bash
set -euo pipefail
# 启动既有教学网络，不重建证书，不清理任何其他实验容器。
docker start orderer.example.com peer0.org1.example.com peer0.org2.example.com forensictool-gateway
exec sleep infinity
