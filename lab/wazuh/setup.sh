#!/usr/bin/env bash
# 在 wazuh-manager 这台 Ubuntu VM 里执行。
# 用官方 wazuh-docker 仓库起单机版（indexer + manager + dashboard），不手写 compose。
set -euo pipefail

WAZUH_VERSION="${WAZUH_VERSION:-v4.9.0}"
GITHUB_MIRROR="${GITHUB_MIRROR:-}"
WORKDIR="${WORKDIR:-$HOME/wazuh-docker}"

command -v docker >/dev/null 2>&1 || { echo "先装 Docker：https://docs.docker.com/engine/install/ubuntu/"; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "需要 docker compose v2（apt install docker-compose-plugin）"; exit 1; }

if [ -d "$WORKDIR/.git" ]; then
  echo "==> 更新已有仓库到 $WAZUH_VERSION"
  git -C "$WORKDIR" fetch --depth 1 origin "$WAZUH_VERSION"
  git -C "$WORKDIR" checkout FETCH_HEAD
else
  URL="https://github.com/wazuh/wazuh-docker.git"
  if [ -n "$GITHUB_MIRROR" ]; then
    URL="${GITHUB_MIRROR%/}/$URL"
    echo "==> 使用镜像：$GITHUB_MIRROR"
  fi
  echo "==> 克隆 $URL ($WAZUH_VERSION)"
  git clone --depth 1 -b "$WAZUH_VERSION" "$URL" "$WORKDIR"
fi

cd "$WORKDIR/single-node"

echo "==> 生成 indexer 证书（只需一次）"
docker compose -f generate-indexer-certs.yml run --rm generator

echo "==> 启动 Wazuh 单机栈"
docker compose up -d

echo "==> 状态"
docker compose ps

cat <<'EOF'

完成。默认账号：
  dashboard  https://<本机IP>   admin / admin
  API        https://<本机IP>:55000  wazuh / wazuh

第一件事：登录后改掉默认密码。
GitHub 慢的时候可以这样重跑：
  GITHUB_MIRROR=https://ghfast.top bash lab/wazuh/setup.sh
EOF
