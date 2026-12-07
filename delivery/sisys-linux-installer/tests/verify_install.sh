#!/bin/bash
###############################################################################
# SISYS 企业应用 - 安装验证脚本
# 用法: 在安装包根目录执行 sudo bash tests/verify_install.sh（.env 由安装脚本以 600 权限写入，属主是 root）
###############################################################################

set -uo pipefail  # P0-4: 移除 -e，避免首个检查失败时直接退出

readonly RED='\033[0;31m'
readonly GREEN='\033[0;32m'
readonly YELLOW='\033[1;33m'
readonly NC='\033[0m'

PASS_COUNT=0
FAIL_COUNT=0

# .env 逐键回读（与安装脚本同一写法——不用 source：set -u 下含 ${未定义变量} 的手写值会让本脚本直接退出，
# 含空格的值会报 command not found，含 $、反引号、; 的值会被展开或执行）
env_file_has_key() {
    grep -qE "^[[:space:]]*(export[[:space:]]+)?$1=" "$2"
}

env_file_get() {
    local key="$1" file="$2" raw
    raw="$(sed -n -E "s/^[[:space:]]*(export[[:space:]]+)?${key}=(.*)$/\\2/p" "$file" 2>/dev/null | tail -n 1 || true)"
    if [[ "$raw" == \"*\" && ${#raw} -ge 2 ]]; then
        raw="${raw:1:${#raw}-2}"
    elif [[ "$raw" == \'*\' && ${#raw} -ge 2 ]]; then
        raw="${raw:1:${#raw}-2}"
    else
        raw="${raw#"${raw%%[![:space:]]*}"}"
        raw="${raw%"${raw##*[![:space:]]}"}"
    fi
    printf '%s' "$raw"
}

# P0-5: 从 .env 逐键读取实际端口与入口，避免与安装脚本的自动避让不匹配
ENV_FILE="$(cd "$(dirname "$0")/.." && pwd)/linux/.env"
# .env 存在但读不了（权限 600，属主是 root）：逐键回读会静默得到空值并落到缺省端口，必须提示改用 sudo
if [ -f "$ENV_FILE" ] && ! [ -r "$ENV_FILE" ]; then
    echo -e "${RED}❌ 无法读取 $ENV_FILE：请用 sudo 运行本脚本${NC}"
    exit 1
fi
if [ -f "$ENV_FILE" ]; then
    REDIS_PORT="$(env_file_get REDIS_PORT "$ENV_FILE")"
    POSTGRES_PORT="$(env_file_get POSTGRES_PORT "$ENV_FILE")"
    QDRANT_PORT="$(env_file_get QDRANT_PORT "$ENV_FILE")"
    MINIO_API_PORT="$(env_file_get MINIO_API_PORT "$ENV_FILE")"
    NEO4J_PORT="$(env_file_get NEO4J_PORT "$ENV_FILE")"
    TRAEFIK_HTTPS_PORT="$(env_file_get TRAEFIK_HTTPS_PORT "$ENV_FILE")"
    SISYS_HOST="$(env_file_get SISYS_HOST "$ENV_FILE")"
    SERVER_IP="$(env_file_get SERVER_IP "$ENV_FILE")"
fi
# 缺省值（.env 不存在或键缺失时）
TRAEFIK_HTTPS_PORT="${TRAEFIK_HTTPS_PORT:-443}"
SISYS_HOST="${SISYS_HOST:-sisys.local}"
SERVER_IP="${SERVER_IP:-127.0.0.1}"
REDIS_PORT="${REDIS_PORT:-6379}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
QDRANT_PORT="${QDRANT_PORT:-6333}"
MINIO_API_PORT="${MINIO_API_PORT:-9000}"
NEO4J_PORT="${NEO4J_PORT:-7687}"

# Docker 守护进程不可达时，后面的每一项都会报成「容器未运行」——先指明真实原因
if ! docker info >/dev/null 2>&1; then
    echo -e "${RED}❌ 无法连接 Docker 守护进程（docker info 失败）。请确认 Docker 已启动，或用 sudo 运行本脚本${NC}"
    exit 1
fi

# 验证函数
check_service() {
    # $1=容器名 $2=描述：容器在运行，且 Docker 健康状态恰为 healthy（精确相等——unhealthy 含 healthy 子串；
    # 没有健康检查或容器不存在时 docker inspect 输出为空，同样不通过）
    local service_name="$1"
    local description="$2"

    echo -n "检查 $description... "

    # 检查容器是否运行（整行相等；输出缓存后判定，不与 grep 构成管道）
    local running
    running="$(docker ps --format '{{.Names}}' 2>/dev/null)"
    if ! grep -qx "$service_name" <<< "$running"; then
        echo -e "${RED}❌ 失败 (容器未运行)${NC}"
        FAIL_COUNT=$((FAIL_COUNT + 1))
        return 1
    fi

    local health
    health="$(docker inspect --format '{{.State.Health.Status}}' "$service_name" 2>/dev/null)"
    if [ "$health" = "healthy" ]; then
        echo -e "${GREEN}✅ 通过${NC}"
        PASS_COUNT=$((PASS_COUNT + 1))
        return 0
    else
        echo -e "${YELLOW}⚠️  警告 (健康检查未通过，状态: ${health:-无健康检查})${NC}"
        FAIL_COUNT=$((FAIL_COUNT + 1))
        return 1
    fi
}

echo "=========================================="
echo "  SISYS 安装验证"
echo "=========================================="
echo

# 1. 检查所有 Docker 容器运行状态
echo "--- Docker 容器状态 ---"
check_service "sisys-redis" "Redis"
check_service "sisys-postgres" "PostgreSQL"
check_service "sisys-qdrant" "Qdrant"
check_service "sisys-minio" "MinIO"
check_service "sisys-neo4j" "Neo4j"
check_service "sisys-rabbitmq" "RabbitMQ"
check_service "sisys-app" "SISYS App"
check_service "sisys-traefik" "Traefik"

# 数据库迁移一次性容器：已退出且退出码为 0（仍在运行时 Docker 的退出码就是 0——必须同时看运行状态）
echo -n "检查数据库迁移... "
MIGRATE_STATE="$(docker inspect --format '{{.State.Status}}|{{.State.ExitCode}}' sisys-migrate 2>/dev/null || echo "unknown|unknown")"
if [ "$MIGRATE_STATE" = "exited|0" ]; then
    echo -e "${GREEN}✅ 迁移完成（已退出，退出码 0）${NC}"
    PASS_COUNT=$((PASS_COUNT + 1))
else
    echo -e "${RED}❌ 迁移未成功（状态 ${MIGRATE_STATE%%|*}，退出码 ${MIGRATE_STATE#*|}）。日志: docker logs sisys-migrate${NC}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
fi

echo
echo "--- 组件健康检查 ---"

# 2. 验证各组件端口可达性 + 3. 验证组件健康检查端点

# Redis PING
echo -n "检查 Redis PING... "
if docker exec sisys-redis redis-cli ping 2>/dev/null | grep -q "PONG"; then
    echo -e "${GREEN}✅ PONG${NC}"
    PASS_COUNT=$((PASS_COUNT + 1))
else
    echo -e "${RED}❌ 无响应${NC}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
fi

# PostgreSQL pg_isready
echo -n "检查 PostgreSQL 连接... "
if docker exec sisys-postgres pg_isready -U sisys 2>/dev/null | grep -q "accepting connections"; then
    echo -e "${GREEN}✅ accepting connections${NC}"
    PASS_COUNT=$((PASS_COUNT + 1))
else
    echo -e "${RED}❌ 无法连接${NC}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
fi

# Qdrant /healthz
echo -n "检查 Qdrant 健康端点... "
if curl -sf "http://localhost:${QDRANT_PORT}/healthz" &>/dev/null; then
    echo -e "${GREEN}✅ 200 OK${NC}"
    PASS_COUNT=$((PASS_COUNT + 1))
else
    echo -e "${RED}❌ 无法访问${NC}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
fi

# MinIO /minio/health/live
echo -n "检查 MinIO 健康端点... "
if curl -sf "http://localhost:${MINIO_API_PORT}/minio/health/live" &>/dev/null; then
    echo -e "${GREEN}✅ 200 OK${NC}"
    PASS_COUNT=$((PASS_COUNT + 1))
else
    echo -e "${RED}❌ 无法访问${NC}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
fi

# Neo4j Bolt 端口 (P2-14: 使用 /dev/tcp 替代 nc；写 127.0.0.1 而非 localhost——compose 把它绑在 127.0.0.1，
# bash 的 /dev/tcp 不做地址族回退，localhost 先解析到 ::1 的环境里会误报端口不可达)
echo -n "检查 Neo4j Bolt 端口... "
if (echo > /dev/tcp/127.0.0.1/${NEO4J_PORT}) 2>/dev/null; then
    echo -e "${GREEN}✅ 端口可达${NC}"
    PASS_COUNT=$((PASS_COUNT + 1))
else
    echo -e "${RED}❌ 端口不可达${NC}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
fi

# 应用健康端点——经 Traefik（--resolve 把入口主机名解析到本机；证书是 Traefik 自动生成的默认证书，-k 跳过校验）
echo -n "检查应用健康端点（经 Traefik）... "
if curl -k --resolve "${SISYS_HOST}:${TRAEFIK_HTTPS_PORT}:${SERVER_IP}" \
    --fail --silent "https://${SISYS_HOST}:${TRAEFIK_HTTPS_PORT}/api/v1/system/health" &>/dev/null; then
    echo -e "${GREEN}✅ 200 OK${NC}"
    PASS_COUNT=$((PASS_COUNT + 1))
else
    echo -e "${RED}❌ 无法经 https://${SISYS_HOST}:${TRAEFIK_HTTPS_PORT} 访问${NC}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
fi

# 应用端口发布——应当没有宿主端口映射（应用只经 Traefik 对外）。以 docker port 的输出判定：容器存在且未发布端口时
# 退出码为 0 且无输出；改用 curl 探 8080 会被宿主上恰好监听 8080 的其他服务误报
echo -n "检查应用端口未发布到宿主... "
APP_PORT_OUTPUT="$(docker port sisys-app 2>/dev/null)"
APP_PORT_RC=$?
if [ "$APP_PORT_RC" -eq 0 ] && [ -z "$APP_PORT_OUTPUT" ]; then
    echo -e "${GREEN}✅ 未发布${NC}"
    PASS_COUNT=$((PASS_COUNT + 1))
else
    echo -e "${RED}❌ 应用容器发布了宿主端口（端口暴露边界被破坏）: ${APP_PORT_OUTPUT:-容器不存在}${NC}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
fi

# 4. 输出验证报告
echo
echo "=========================================="
echo "  验证报告"
echo "=========================================="
echo -e "✅ 通过: $PASS_COUNT"
echo -e "❌ 失败: $FAIL_COUNT"
echo

if [ $FAIL_COUNT -eq 0 ]; then
    echo -e "${GREEN}🎉 所有检查通过！SISYS 安装成功。${NC}"
    exit 0
else
    echo -e "${RED}⚠️  有 $FAIL_COUNT 项检查未通过。${NC}"
    echo "请查看安装日志: /var/log/sisys/install.log"
    exit 1
fi
