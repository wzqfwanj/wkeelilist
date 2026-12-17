#!/bin/bash
# 部署 LangChain 镜像到 aliyun:/opt/langchain
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIST="$ROOT/tools/langchain-mirror/dist"
if [ ! -f "$DIST/index.html" ]; then
  echo "dist 不存在，请先运行: python tools/langchain-mirror/lc_mirror.py"
  exit 1
fi
TMP="$(mktemp -d)"
tar -czf "$TMP/langchain-mirror.tgz" -C "$DIST" .
scp -q "$TMP/langchain-mirror.tgz" aliyun:/tmp/langchain-mirror.tgz
ssh aliyun "rm -rf /opt/langchain && mkdir -p /opt/langchain && tar -xzf /tmp/langchain-mirror.tgz -C /opt/langchain && ls /opt/langchain"
rm -rf "$TMP"
echo "deployed"
