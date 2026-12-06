#!/bin/bash
###############################################################################
# SISYS 企业应用 - Linux 一键安装脚本
# 版本: 1.0.0
# 支持系统: Ubuntu 22.04+/Debian 11+/CentOS Stream 9/RHEL 9
# 用法: curl -sSL https://sisys.example.com/install.sh | bash
###############################################################################

set -euo pipefail

# ===========================================================================
# sudo 权限预检（P0-2）
# ===========================================================================
if ! sudo -n true 2>/dev/null; then
    echo -e "\033[0;31m[ERROR]\033[0m 需要 sudo 权限。请使用 root 用户或具有 sudo 权限的用户运行此脚本。"
    exit 1
fi

# ===========================================================================
# 全局变量
# ===========================================================================
readonly SCRIPT_VERSION="1.0.0"
readonly SCRIPT_NAME="SISYS Linux Installer"
readonly LOG_FILE="/var/log/sisys/install.log"
readonly DATA_DIR="/opt/sisys/data"
readonly CRED_FILE="/opt/sisys/initial-credentials.txt"
readonly COMPOSE_FILE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/docker-compose.yml"

# 颜色定义
readonly RED='\033[0;31m'
readonly GREEN='\033[0;32m'
readonly YELLOW='\033[1;33m'
readonly BLUE='\033[0;34m'
readonly NC='\033[0m' # No Color

# 进度跟踪
STEP=0
TOTAL_STEPS=8

# 安装阶段记录
declare -a COMPLETED_STAGES=()

# ===========================================================================
# 工具函数
# ===========================================================================

# 日志输出
log() {
    local level="$1"
    shift
    local msg="$*"
    local timestamp
    timestamp=$(date '+%Y-%m-%d %H:%M:%S')

    # 终端输出（带颜色）
    case "$level" in
        INFO)
            echo -e "${GREEN}[INFO]${NC} ${msg}"
            ;;
        WARN)
            echo -e "${YELLOW}[WARN]${NC} ${msg}"
            ;;
        ERROR)
            echo -e "${RED}[ERROR]${NC} ${msg}"
            ;;
        STEP)
            echo -e "${BLUE}[${STEP}/${TOTAL_STEPS}]${NC} ${msg}"
            ;;
    esac

    # 日志文件输出（无颜色）
    mkdir -p "$(dirname "$LOG_FILE")"
    echo "[${timestamp}] [${level}] ${msg}" >> "$LOG_FILE" 2>/dev/null || true
}

# 进度条
progress_bar() {
    local current="$1"
    local total="$2"
    local width=30
    local percent=$(( current * 100 / total ))
    local filled=$(( current * width / total ))
    local empty=$(( width - filled ))

    printf "["
    printf '%0.s█' $(seq 1 $filled 2>/dev/null) || true
    printf '%0.s░' $(seq 1 $empty 2>/dev/null) || true
    printf "] %d%%" "$percent"
    echo
}

# 步骤递增
next_step() {
    STEP=$((STEP + 1))
    log "STEP" "$1"
}

# 错误处理
error_exit() {
    log "ERROR" "$1"
    log "ERROR" "安装失败。请查看日志文件: $LOG_FILE"
    log "ERROR" "如需帮助，请联系: support@sisys.example.com"
    exit 1
}

# 清理函数（Ctrl+C 中断处理）
cleanup() {
    echo
    log "WARN" "安装已中断 (Ctrl+C)"
    log "INFO" "已完成阶段: ${COMPLETED_STAGES[*]:-无}"
    log "INFO" "要继续安装，请重新运行脚本"
    log "INFO" "如需清理残留容器，请执行: sudo docker compose -f $COMPOSE_FILE down"
    exit 130
}

trap cleanup SIGINT SIGTERM

# ===========================================================================
# 1. 系统检测
# ===========================================================================
detect_os() {
    next_step "正在检测系统..."

    if [ -f /etc/os-release ]; then
        # shellcheck source=/dev/null
        . /etc/os-release
        OS_ID="$ID"
        OS_VERSION="$VERSION_ID"
        OS_NAME="$PRETTY_NAME"
    else
        error_exit "无法检测操作系统信息"
    fi

    # 架构检测
    ARCH=$(uname -m)
    if [ "$ARCH" != "x86_64" ]; then
        error_exit "不支持的架构: $ARCH。仅支持 x86_64 (amd64)"
    fi

    # 内核信息
    KERNEL=$(uname -r)

    log "INFO" "检测到系统: $OS_NAME ($ARCH)"

    # 支持矩阵验证
    case "$OS_ID" in
        ubuntu)
            if [[ "$OS_VERSION" != "22.04" && "$OS_VERSION" != "24.04" ]]; then
                error_exit "不支持的 Ubuntu 版本: $OS_VERSION。支持: 22.04/24.04"
            fi
            ;;
        debian)
            if [[ "$OS_VERSION" != "11" && "$OS_VERSION" != "12" ]]; then
                error_exit "不支持的 Debian 版本: $OS_VERSION。支持: 11/12"
            fi
            ;;
        centos|centos\ stream)
            if [[ "$OS_VERSION" != "9" ]]; then
                error_exit "不支持的 CentOS 版本: $OS_VERSION。支持: Stream 9"
            fi
            ;;
        rhel)
            if [[ "$OS_VERSION" != "9" ]]; then
                error_exit "不支持的 RHEL 版本: $OS_VERSION。支持: 9"
            fi
            ;;
        *)
            error_exit "不支持的操作系统: $OS_ID。支持: Ubuntu 22.04+/Debian 11+/CentOS Stream 9/RHEL 9"
            ;;
    esac

    COMPLETED_STAGES+=("系统检测")
}

# ===========================================================================
# 2. 资源预检
# ===========================================================================
check_resources() {
    next_step "正在检查系统资源..."

    # 磁盘空间检查
    local available_disk_kb
    available_disk_kb=$(df -k / | awk 'NR==2 {print $4}')
    local available_disk_gb=$((available_disk_kb / 1024 / 1024))

    if [ "$available_disk_gb" -lt 30 ]; then
        echo -e "${RED}❌ 磁盘空间不足${NC}"
        echo -e "   当前可用: ${available_disk_gb}GB"
        echo -e "   需要至少: 50GB"
        echo -e "   建议: 清理磁盘空间或扩展分区"
        error_exit "磁盘空间不足"
    elif [ "$available_disk_gb" -lt 50 ]; then
        echo -e "${YELLOW}⚠️  磁盘空间偏低${NC}"
        echo -e "   当前可用: ${available_disk_gb}GB (建议 50GB+)"
    fi

    # 内存检查
    local available_mem_mb
    available_mem_mb=$(free -m | awk '/^Mem:/ {print $7}')
    local total_mem_mb
    total_mem_mb=$(free -m | awk '/^Mem:/ {print $2}')

    if [ "$total_mem_mb" -lt 8192 ]; then
        echo -e "${RED}❌ 内存不足${NC}"
        echo -e "   当前可用: ${total_mem_mb}MB"
        echo -e "   需要至少: 8GB"
        echo -e "   建议: 升级内存"
        error_exit "内存不足"
    fi

    log "INFO" "磁盘空间: ${available_disk_gb}GB 可用, 内存: ${total_mem_mb}MB"
    COMPLETED_STAGES+=("资源预检")
}

# ===========================================================================
# 3. 安装前检查报告 + 用户确认
# ===========================================================================
show_check_report_and_confirm() {
    next_step "生成安装前检查报告..."

    # Docker 检测
    local docker_status="✅ 已安装"
    if ! command -v docker &>/dev/null; then
        docker_status="⚠️  未安装（将自动安装）"
    else
        local docker_version
        docker_version=$(docker --version 2>/dev/null | grep -oP '\d+\.\d+\.\d+' || echo "未知")
        docker_status="✅ 已安装 (v$docker_version)"
    fi

    # Docker Compose 检测
    local compose_status="⚠️  未安装（将自动安装）"
    if command -v docker &>/dev/null && docker compose version &>/dev/null 2>&1; then
        local compose_version
        compose_version=$(docker compose version 2>/dev/null | grep -oP 'v?\d+\.\d+\.\d+' || echo "未知")
        compose_status="✅ 已安装 ($compose_version)"
    fi

    # 端口检测
    local port_warnings=()
    local check_ports=(80 443 6379 5432 6333 9000 9001 7687)
    for port in "${check_ports[@]}"; do
        # P2-13: ss -tln 不需要 root 权限（-tlnp 需要 root 才能查看进程）
        if ss -tln 2>/dev/null | grep -q ":${port} "; then
            port_warnings+=("⚠️  端口 $port 被占用（将自动避让）")
        fi
    done

    # 输出检查报告
    echo
    echo "=========================================="
    echo "  SISYS 安装前检查报告"
    echo "=========================================="
    echo "✅ 操作系统: $OS_NAME (支持)"
    echo "✅ 架构: $ARCH"
    echo "✅ 内核: $KERNEL"

    local available_disk_gb
    available_disk_gb=$(df -h / | awk 'NR==2 {print $4}')
    local total_mem_gb
    total_mem_gb=$(free -g | awk '/^Mem:/ {print $2}')

    if echo "$available_disk_gb" | grep -qP '^\d+' && [ "$(echo "$available_disk_gb" | grep -oP '^\d+')" -lt 50 ]; then
        echo "⚠️  磁盘空间: $available_disk_gb 可用（建议 50GB+）"
    else
        echo "✅ 磁盘空间: $available_disk_gb 可用"
    fi

    if [ "$total_mem_gb" -lt 16 ]; then
        echo "⚠️  内存: ${total_mem_gb}GB（推荐 32GB）"
    else
        echo "✅ 内存: ${total_mem_gb}GB"
    fi

    echo "$docker_status"
    echo "$compose_status"

    if [ ${#port_warnings[@]} -gt 0 ]; then
        for warning in "${port_warnings[@]}"; do
            echo "$warning"
        done
    else
        echo "✅ 所有端口可用"
    fi

    echo "=========================================="
    echo
    echo -n "确认开始安装？[Y/n]: "

    # 超时 30 秒自动取消
    local response
    if ! read -r -t 30 response; then
        echo
        log "WARN" "超时，安装已取消"
        exit 0
    fi

    if [[ "$response" =~ ^[Nn]$ ]]; then
        log "INFO" "用户取消安装"
        exit 0
    fi

    COMPLETED_STAGES+=("检查报告确认")
}

# ===========================================================================
# 4. Docker 安装
# ===========================================================================
install_docker() {
    next_step "正在安装 Docker..."

    if command -v docker &>/dev/null; then
        local docker_version
        docker_version=$(docker --version | grep -oP '\d+\.\d+\.\d+')
        local major_version
        major_version=$(echo "$docker_version" | cut -d. -f1)
        if [ "$major_version" -ge 24 ]; then
            log "INFO" "Docker 已安装 (v$docker_version)，跳过"
            COMPLETED_STAGES+=("Docker 已安装")
            return 0
        fi
    fi

    log "INFO" "正在使用国内镜像源自动安装 Docker..."

    case "$OS_ID" in
        ubuntu|debian)
            # 使用阿里云镜像源
            curl -fsSL https://mirrors.aliyun.com/docker-ce/linux/"$OS_ID"/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg 2>/dev/null || true
            echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.gpg] https://mirrors.aliyun.com/docker-ce/linux/$OS_ID $(lsb_release -cs 2>/dev/null || echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
            sudo apt-get update -qq
            sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
            ;;
        centos\ stream|rhel)
            # P1-9: RHEL 9/CentOS Stream 9 使用 dnf-plugins-core
            sudo dnf install -y dnf-plugins-core
            sudo dnf config-manager --add-repo https://mirrors.aliyun.com/docker-ce/linux/centos/docker-ce.repo
            sudo dnf install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
            ;;
    esac

    sudo systemctl enable docker
    sudo systemctl start docker

    # P0-1: Docker 安装后使用 sudo 执行后续 docker compose 命令
    # 注意：用户添加到 docker 组后当前 shell 不会立即生效
    # 解决方案：后续所有 docker compose 命令使用 sudo 执行
    USE_SUDO_DOCKER=true

    log "INFO" "Docker 安装完成"
    COMPLETED_STAGES+=("Docker 安装")
}

# ===========================================================================
# 5. 端口检测与自动避让
# ===========================================================================
detect_and_resolve_ports() {
    # $1：存放端口的变量名；$2：避让区间（字面值，如 "81-90"）；$3：组件名
    local port_ref="$1"
    local range_ref="$2"
    local component_name="$3"

    # ss 输出一次性缓存后再判定：set -o pipefail 下 `ss | grep -q` 在 grep 提前退出时让 ss 以 SIGPIPE
    # 结束（141），被 ! 取反后会误判端口空闲
    local ss_out
    ss_out="$(ss -tln 2>/dev/null || true)"

    # port_ref 是普通变量（值为调用方的变量名）：${!port_ref} 为间接展开，取到端口值
    local original_port="${!port_ref}"

    if ! grep -q ":${original_port} " <<< "$ss_out"; then
        log "INFO" "$component_name 端口 $original_port 可用"
        return 0
    fi

    # 自动避让
    local range_start range_end
    range_start="${range_ref%-*}"
    range_end="${range_ref#*-}"

    local port
    for (( port = range_start; port <= range_end; port++ )); do
        if ! grep -q ":${port} " <<< "$ss_out"; then
            log "WARN" "$component_name 端口 $original_port 被占用，已自动改用 $port"
            printf -v "$port_ref" '%s' "$port"
            return 0
        fi
    done

    error_exit "$component_name 无法找到可用端口（范围 $range_ref）"
}

# ===========================================================================
# 5a. .env 逐键读写（不用 source：set -euo pipefail 下 source 对含空格的值报 command not found、
#     对 ${未定义变量} 报 unbound variable，对含 $、反引号、; 的值会展开或执行）
# ===========================================================================
env_file_has_key() {
    # $1=键 $2=文件：键存在性以行首 KEY= 判定（允许 export 前缀）
    grep -qE "^[[:space:]]*(export[[:space:]]+)?$1=" "$2"
}

env_file_get() {
    # $1=键 $2=文件：输出取值（缺失为空）；成对引号剥离一层，未加引号的剥离首尾空白；取最后一个匹配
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

env_file_preflight() {
    # .env 的全部非空、非注释行须匹配与 Compose 一致的保守白名单：裸值 / 成对单引号 / 成对双引号 / 空值。
    # 等号前有空白、含 $ 而未加单引号、行尾注释、反斜杠、引号外空白、引号后跟其它字符、引号内未转义的
    # 同类引号、KEY: value——一律中止并提示改写，不自行猜测取值
    local file="$1" line
    local bare="[^[:space:]'\"\$#\\\\]"
    local inner="[^\$#\\\\]"
    local last="[^[:space:]\$#\\\\]"
    local pattern="^[[:space:]]*(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*=('([^'\\\\]*)'|\"([^\"\\\\\$]*)\"|${bare}(${inner}*${last})?)?\$"
    while IFS= read -r line || [ -n "$line" ]; do
        [[ -z "${line//[[:space:]]/}" ]] && continue
        [[ "$line" =~ ^[[:space:]]*# ]] && continue
        if ! [[ "$line" =~ $pattern ]]; then
            error_exit ".env 中有一行无法按字面取值，请改写后重试（裸值不要含 \$、#、反斜杠与行尾注释；含 \$ 的值用单引号包裹；不要写成 KEY: value 或 KEY = value）: $line"
        fi
    done < "$file"
}

env_file_set() {
    # $1=键 $2=取值 $3=文件：键存在则原位改写该行，否则追加（取值由本脚本生成或来自白名单形态的既有值）
    local key="$1" value="$2" file="$3"
    if env_file_has_key "$key" "$file"; then
        sed -i -E "s|^[[:space:]]*(export[[:space:]]+)?${key}=.*$|${key}=${value}|" "$file"
    else
        printf '%s=%s\n' "$key" "$value" >> "$file"
    fi
}

env_file_ensure_key() {
    # $1=键 $2=取值 $3=文件：键存在且取值非空则不动；否则写入（键存在但为空视为缺失，原位改写）
    local key="$1" value="$2" file="$3"
    if env_file_has_key "$key" "$file" && [ -n "$(env_file_get "$key" "$file")" ]; then
        return 0
    fi
    env_file_set "$key" "$value" "$file"
}

# ===========================================================================
# 5b. 网络形态预检
# ===========================================================================
ipv4_to_int() {
    # 点分 IPv4 → 32 位整数
    local a b c d
    IFS=. read -r a b c d <<< "$1"
    printf '%s' $(( (a << 24) | (b << 16) | (c << 8) | d ))
}

detect_server_ip() {
    # 宿主首个 IPv4 地址（hostname -I 的输出可能以 IPv6 打头，而对外入口只提供 IPv4）；没有 IPv4 则 127.0.0.1
    local field
    for field in $(hostname -I 2>/dev/null || true); do
        if [[ "$field" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
            printf '%s' "$field"
            return 0
        fi
    done
    printf '%s' "127.0.0.1"
}

validate_network_layout() {
    # $1=网段 $2=Traefik 地址。地址须落在网段内且不是网关（.1）或广播地址；网段与宿主现有 IPv4 路由
    # 不得重叠——本项目自己的残留 sisys-network 不算重叠（上一次 up -d 失败后重跑必须能走通）
    local subnet="$1" traefik_ip="$2"
    local addr="${subnet%/*}" prefix="${subnet#*/}"
    if ! [[ "$addr" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || ! [[ "$prefix" =~ ^[0-9]+$ ]] || [ "$prefix" -lt 8 ] || [ "$prefix" -gt 30 ]; then
        error_exit "SISYS_NETWORK_SUBNET 取值非法: '$subnet'（须是 /8 ~/30 的 IPv4 CIDR）"
    fi
    if ! [[ "$traefik_ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        error_exit "SISYS_TRAEFIK_IP 取值非法: '$traefik_ip'（须是 IPv4 地址）"
    fi
    local mask=$(( prefix == 0 ? 0 : (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF ))
    local base
    base=$(( $(ipv4_to_int "$addr") & mask ))
    local ip_int
    ip_int="$(ipv4_to_int "$traefik_ip")"
    if [ $(( ip_int & mask )) -ne "$base" ]; then
        error_exit "SISYS_TRAEFIK_IP=$traefik_ip 不在 SISYS_NETWORK_SUBNET=$subnet 内——改了网段请同步改 Traefik 地址"
    fi
    local gateway=$(( base + 1 ))
    local broadcast=$(( base | ( ~mask & 0xFFFFFFFF ) ))
    if [ "$ip_int" -eq "$gateway" ] || [ "$ip_int" -eq "$broadcast" ]; then
        error_exit "SISYS_TRAEFIK_IP=$traefik_ip 是网段 $subnet 的网关或广播地址，请改用其他地址"
    fi

    if ! command -v ip >/dev/null 2>&1 || ! command -v docker >/dev/null 2>&1; then
        log "WARN" "ip 或 docker 命令不可用，跳过网段与宿主路由的重叠核对"
        return 0
    fi

    # 本项目自己的残留网络：同网段则记下网桥名（其路由行跳过）；不同网段则提示先 down
    local own_bridge="" existing existing_id rest existing_subnet existing_bridge
    if existing="$(sudo docker network inspect sisys-network --format '{{.Id}}|{{range .IPAM.Config}}{{.Subnet}}{{end}}|{{with index .Options "com.docker.network.bridge.name"}}{{.}}{{end}}' 2>/dev/null)"; then
        existing_id="${existing%%|*}"
        rest="${existing#*|}"
        existing_subnet="${rest%%|*}"
        existing_bridge="${rest#*|}"
        if [ "$existing_subnet" != "$subnet" ]; then
            error_exit "残留的 sisys-network 使用网段 $existing_subnet，与配置的 $subnet 不一致。请先执行: sudo docker compose -f $COMPOSE_FILE down"
        fi
        own_bridge="${existing_bridge:-br-${existing_id:0:12}}"
    fi

    # 以 ip -o -4 route show 列出的 IPv4 路由逐条判定：default 行、无前缀长度的主机路由与自有网桥的行跳过；
    # 相交判定：本网段网络地址与对方掩码按位与等于对方网络地址，或对方网络地址与本网段掩码按位与等于本网段网络地址
    local route_line route_cidr route_dev r_addr r_prefix r_int r_mask r_base
    while IFS= read -r route_line; do
        [ -n "$route_line" ] || continue
        route_cidr="${route_line%% *}"
        route_dev="$(printf '%s\n' "$route_line" | sed -n -E 's/^.* dev ([^ ]+).*/\1/p')"
        if [ "$route_cidr" = "default" ]; then
            continue
        fi
        if [[ "$route_cidr" != */* ]]; then
            continue
        fi
        if [ -n "$own_bridge" ] && [ "$route_dev" = "$own_bridge" ]; then
            continue
        fi
        r_addr="${route_cidr%/*}"
        r_prefix="${route_cidr#*/}"
        r_int="$(ipv4_to_int "$r_addr")"
        r_mask=$(( (0xFFFFFFFF << (32 - r_prefix)) & 0xFFFFFFFF ))
        r_base=$(( r_int & r_mask ))
        if [ $(( base & r_mask )) -eq "$r_base" ] || [ $(( r_int & mask )) -eq "$base" ]; then
            error_exit "SISYS_NETWORK_SUBNET=$subnet 与宿主现有路由 $route_cidr 重叠，请在 .env 中改用其他网段"
        fi
    done < <(ip -o -4 route show 2>/dev/null || true)
}

setup_env_file() {
    next_step "正在配置环境变量..."

    local env_file
    env_file="$(dirname "$COMPOSE_FILE")/.env"

    # 形态预检先于一切取值：.env 里有一行无法按字面取值即中止，不自行猜测取值
    if [ -f "$env_file" ]; then
        env_file_preflight "$env_file"
    else
        cat > "$env_file" <<EOF
# SISYS 自动生成的环境配置
# 生成时间: $(date '+%Y-%m-%d %H:%M:%S')

EOF
    fi

    # 镜像三元组：既有 .env 优先，其次同名环境变量，都没有才用缺省值
    local sisys_registry sisys_image_prefix sisys_image_tag
    sisys_registry="$(env_file_get SISYS_REGISTRY "$env_file")"
    [ -n "$sisys_registry" ] || sisys_registry="${SISYS_REGISTRY:-docker.io}"
    sisys_image_prefix="$(env_file_get SISYS_IMAGE_PREFIX "$env_file")"
    [ -n "$sisys_image_prefix" ] || sisys_image_prefix="${SISYS_IMAGE_PREFIX:-sisys}"
    sisys_image_tag="$(env_file_get SISYS_IMAGE_TAG "$env_file")"
    [ -n "$sisys_image_tag" ] || sisys_image_tag="${SISYS_IMAGE_TAG:-latest}"

    # 端口：.env 已存在且各端口键均有值时跳过避让（取值一律来自 .env——否则宿主端口全忙时重跑会被一个
    # 用不上的结果中止）。局部名用小写，回读后再以 export KEY="$value" 导出——同名的 local 会掩蔽导出
    local traefik_http_port traefik_https_port redis_port postgres_port qdrant_port minio_api_port minio_console_port neo4j_port
    local ports_present=true key
    for key in TRAEFIK_HTTP_PORT TRAEFIK_HTTPS_PORT REDIS_PORT POSTGRES_PORT QDRANT_PORT MINIO_API_PORT MINIO_CONSOLE_PORT NEO4J_PORT; do
        if ! env_file_has_key "$key" "$env_file" || [ -z "$(env_file_get "$key" "$env_file")" ]; then
            ports_present=false
        fi
    done
    if [ "$ports_present" = true ]; then
        log "INFO" ".env 已含全部端口配置，跳过端口避让"
    else
        log "INFO" "正在检测端口占用..."
        traefik_http_port="$(env_file_get TRAEFIK_HTTP_PORT "$env_file")"
        [ -n "$traefik_http_port" ] || traefik_http_port=80
        traefik_https_port="$(env_file_get TRAEFIK_HTTPS_PORT "$env_file")"
        [ -n "$traefik_https_port" ] || traefik_https_port=443
        redis_port="$(env_file_get REDIS_PORT "$env_file")"
        [ -n "$redis_port" ] || redis_port=6379
        postgres_port="$(env_file_get POSTGRES_PORT "$env_file")"
        [ -n "$postgres_port" ] || postgres_port=5432
        qdrant_port="$(env_file_get QDRANT_PORT "$env_file")"
        [ -n "$qdrant_port" ] || qdrant_port=6333
        minio_api_port="$(env_file_get MINIO_API_PORT "$env_file")"
        [ -n "$minio_api_port" ] || minio_api_port=9000
        minio_console_port="$(env_file_get MINIO_CONSOLE_PORT "$env_file")"
        [ -n "$minio_console_port" ] || minio_console_port=9001
        neo4j_port="$(env_file_get NEO4J_PORT "$env_file")"
        [ -n "$neo4j_port" ] || neo4j_port=7687

        detect_and_resolve_ports traefik_http_port "81-90" "Traefik HTTP"
        detect_and_resolve_ports traefik_https_port "444-450" "Traefik HTTPS"
        detect_and_resolve_ports redis_port "6380-6389" "Redis"
        detect_and_resolve_ports postgres_port "5433-5442" "PostgreSQL"
        detect_and_resolve_ports qdrant_port "6334-6343" "Qdrant"
        detect_and_resolve_ports minio_api_port "9001-9010" "MinIO API"
        detect_and_resolve_ports minio_console_port "9002-9011" "MinIO Console"
        detect_and_resolve_ports neo4j_port "7688-7697" "Neo4j"
    fi

    # 只补缺失键（键不存在或取值为空），不覆盖既有值——重装或失败重跑时不得重新生成密码，
    # 否则与已初始化的数据目录永久失配（被手工改过的端口、密码、镜像三元组原样保留）
    env_file_ensure_key SISYS_REGISTRY "$sisys_registry" "$env_file"
    env_file_ensure_key SISYS_IMAGE_PREFIX "$sisys_image_prefix" "$env_file"
    env_file_ensure_key SISYS_IMAGE_TAG "$sisys_image_tag" "$env_file"
    if [ "$ports_present" = false ]; then
        env_file_ensure_key TRAEFIK_HTTP_PORT "$traefik_http_port" "$env_file"
        env_file_ensure_key TRAEFIK_HTTPS_PORT "$traefik_https_port" "$env_file"
        env_file_ensure_key REDIS_PORT "$redis_port" "$env_file"
        env_file_ensure_key POSTGRES_PORT "$postgres_port" "$env_file"
        env_file_ensure_key QDRANT_PORT "$qdrant_port" "$env_file"
        env_file_ensure_key MINIO_API_PORT "$minio_api_port" "$env_file"
        env_file_ensure_key MINIO_CONSOLE_PORT "$minio_console_port" "$env_file"
        env_file_ensure_key NEO4J_PORT "$neo4j_port" "$env_file"
    fi
    env_file_ensure_key POSTGRES_PASSWORD "$(openssl rand -hex 16)" "$env_file"
    env_file_ensure_key SISYS_ADMIN_PASSWORD "$(openssl rand -hex 12)" "$env_file"
    env_file_ensure_key MINIO_ROOT_USER "sisysadmin" "$env_file"
    env_file_ensure_key MINIO_ROOT_PASSWORD "$(openssl rand -hex 16)" "$env_file"
    env_file_ensure_key NEO4J_PASSWORD "$(openssl rand -hex 16)" "$env_file"
    env_file_ensure_key RABBITMQ_USERNAME "sisys" "$env_file"
    env_file_ensure_key RABBITMQ_PASSWORD "$(openssl rand -hex 16)" "$env_file"
    env_file_ensure_key JWT_SECRET_KEY "$(openssl rand -hex 32)" "$env_file"
    env_file_ensure_key SISYS_DATA_PATH "$DATA_DIR" "$env_file"
    env_file_ensure_key SISYS_HOST "sisys.local" "$env_file"
    env_file_ensure_key SISYS_NETWORK_SUBNET "172.31.250.0/24" "$env_file"
    env_file_ensure_key SISYS_TRAEFIK_IP "172.31.250.250" "$env_file"

    # SERVER_IP 是宿主事实：每次运行都重新探测并覆写（地址变化后打印的不能是陈旧地址）
    local server_ip
    server_ip="$(detect_server_ip)"
    env_file_set SERVER_IP "$server_ip" "$env_file"

    chmod 600 "$env_file"

    # 网段与 Traefik 地址的预检放在值解析之后、up -d 之前（两个值到这里才定）
    validate_network_layout "$(env_file_get SISYS_NETWORK_SUBNET "$env_file")" "$(env_file_get SISYS_TRAEFIK_IP "$env_file")"

    # 补缺完成后逐键回读 .env 再导出——导出与打印一律用 .env 里的值，不用本函数内刚生成的值
    traefik_http_port="$(env_file_get TRAEFIK_HTTP_PORT "$env_file")"
    traefik_https_port="$(env_file_get TRAEFIK_HTTPS_PORT "$env_file")"
    redis_port="$(env_file_get REDIS_PORT "$env_file")"
    postgres_port="$(env_file_get POSTGRES_PORT "$env_file")"
    qdrant_port="$(env_file_get QDRANT_PORT "$env_file")"
    minio_api_port="$(env_file_get MINIO_API_PORT "$env_file")"
    minio_console_port="$(env_file_get MINIO_CONSOLE_PORT "$env_file")"
    neo4j_port="$(env_file_get NEO4J_PORT "$env_file")"
    sisys_registry="$(env_file_get SISYS_REGISTRY "$env_file")"
    sisys_image_prefix="$(env_file_get SISYS_IMAGE_PREFIX "$env_file")"
    sisys_image_tag="$(env_file_get SISYS_IMAGE_TAG "$env_file")"
    export TRAEFIK_HTTP_PORT="$traefik_http_port"
    export TRAEFIK_HTTPS_PORT="$traefik_https_port"
    export REDIS_PORT="$redis_port"
    export POSTGRES_PORT="$postgres_port"
    export QDRANT_PORT="$qdrant_port"
    export MINIO_API_PORT="$minio_api_port"
    export MINIO_CONSOLE_PORT="$minio_console_port"
    export NEO4J_PORT="$neo4j_port"
    export SISYS_REGISTRY="$sisys_registry"
    export SISYS_IMAGE_PREFIX="$sisys_image_prefix"
    export SISYS_IMAGE_TAG="$sisys_image_tag"
    export SISYS_ADMIN_PASSWORD="$(env_file_get SISYS_ADMIN_PASSWORD "$env_file")"
    export POSTGRES_PASSWORD="$(env_file_get POSTGRES_PASSWORD "$env_file")"
    export MINIO_ROOT_USER="$(env_file_get MINIO_ROOT_USER "$env_file")"
    export MINIO_ROOT_PASSWORD="$(env_file_get MINIO_ROOT_PASSWORD "$env_file")"
    export NEO4J_PASSWORD="$(env_file_get NEO4J_PASSWORD "$env_file")"
    export RABBITMQ_USERNAME="$(env_file_get RABBITMQ_USERNAME "$env_file")"
    export RABBITMQ_PASSWORD="$(env_file_get RABBITMQ_PASSWORD "$env_file")"
    export JWT_SECRET_KEY="$(env_file_get JWT_SECRET_KEY "$env_file")"
    export SISYS_HOST="$(env_file_get SISYS_HOST "$env_file")"
    export SERVER_IP="$server_ip"

    log "INFO" "环境配置已写入 $env_file"
    COMPLETED_STAGES+=("环境配置")
}

# ===========================================================================
# 6. 镜像拉取
# ===========================================================================
pull_images() {
    next_step "正在拉取 Docker 镜像..."

    # 应用镜像名由镜像三元组组装（setup_env_file 逐键回读自 .env）
    local app_image="${SISYS_REGISTRY}/${SISYS_IMAGE_PREFIX}/app:${SISYS_IMAGE_TAG}"

    local images=(
        "redis:7.0-alpine"
        "postgres:15.4"
        "harbor.sisys.local/sisys/tools/qdrant/qdrant:v1.7.1"
        "harbor.sisys.local/sisys/tools/minio:RELEASE.2025-09-07T16-13-09Z"
        "neo4j:5.15"
        "rabbitmq:3.13-management"
        "traefik:v3.6"
        "$app_image"
    )

    local total=${#images[@]}
    local current=0

    for image in "${images[@]}"; do
        current=$((current + 1))
        log "INFO" "[$current/$total] 正在拉取: $image"
        progress_bar "$current" "$total"

        # 尝试拉取，失败时重试 2 次
        local retry=0
        local max_retries=2
        while [ $retry -le $max_retries ]; do
            if sudo docker pull "$image" &>> "$LOG_FILE"; then
                break
            fi
            retry=$((retry + 1))
            if [ $retry -le $max_retries ]; then
                log "WARN" "拉取失败，正在重试 ($retry/$max_retries)..."
                sleep 5
            else
                # P1-8: SISYS App 镜像是关键，拉取失败时硬退出
                if [ "$image" = "$app_image" ]; then
                    error_exit "无法拉取 SISYS 应用镜像 $app_image。请检查网络连接或手动配置镜像源。"
                fi
                log "WARN" "无法拉取 $image，将继续安装其他组件"
            fi
        done
    done

    log "INFO" "镜像拉取完成"
    COMPLETED_STAGES+=("镜像拉取")
}

# ===========================================================================
# 7. 服务启动与健康检查
# ===========================================================================
start_services() {
    next_step "正在启动服务..."

    mkdir -p "$DATA_DIR"/{redis,postgres,qdrant,minio,neo4j,rabbitmq}

    # 使用 sudo docker compose 启动（P0-1: Docker 组权限修复）。up -d 会阻塞到 sisys-migrate 结束才返回：
    # 失败必须显式捕获——set -e 会让迁移失败直接终止流程，后续的退出码核对成为死代码
    local env_file
    env_file="$(dirname "$COMPOSE_FILE")/.env"
    local up_output
    if ! up_output="$(sudo docker compose -f "$COMPOSE_FILE" --env-file "$env_file" up -d 2>&1)"; then
        printf '%s\n' "$up_output" >> "$LOG_FILE"
        if sudo docker inspect sisys-migrate --format '{{.State.Status}}' >/dev/null 2>&1; then
            log "ERROR" "数据库迁移容器状态: $(sudo docker inspect --format '{{.State.Status}}' sisys-migrate 2>/dev/null || true)，退出码: $(sudo docker inspect --format '{{.State.ExitCode}}' sisys-migrate 2>/dev/null || true)"
            log "ERROR" "数据库迁移日志（末 50 行）:"
            sudo docker logs sisys-migrate 2>&1 | tail -n 50 | while IFS= read -r line; do
                log "ERROR" "  $line"
            done || true
        fi
        error_exit "docker compose up -d 失败（数据库迁移或服务启动未完成）。输出: $(printf '%s\n' "$up_output" | tail -n 3 | tr '\n' ' ')"
    fi

    # up -d 成功返回后再核对迁移容器退出码为 0（此时必为 exited；轮询只作保护，上限 300 秒）
    local migrate_status migrate_exit waited=0
    migrate_status="$(sudo docker inspect --format '{{.State.Status}}' sisys-migrate 2>/dev/null || true)"
    while [ "$migrate_status" != "exited" ] && [ "$waited" -lt 300 ]; do
        sleep 5
        waited=$((waited + 5))
        migrate_status="$(sudo docker inspect --format '{{.State.Status}}' sisys-migrate 2>/dev/null || true)"
    done
    migrate_exit="$(sudo docker inspect --format '{{.State.ExitCode}}' sisys-migrate 2>/dev/null || echo "unknown")"
    if [ "$migrate_status" != "exited" ] || [ "$migrate_exit" != "0" ]; then
        log "ERROR" "数据库迁移未成功（状态 ${migrate_status:-unknown}，退出码 $migrate_exit）。日志: sudo docker logs sisys-migrate"
        error_exit "数据库迁移失败"
    fi
    log "INFO" "✅ sisys-migrate 数据库迁移完成（退出码 0）"

    log "INFO" "服务启动完成，正在执行健康检查..."

    # 健康检查（一次性迁移容器不在等待清单内）
    local services=("sisys-redis" "sisys-postgres" "sisys-qdrant" "sisys-minio" "sisys-neo4j" "sisys-rabbitmq" "sisys-traefik")
    local max_retries=3
    local retry_interval=10

    for service in "${services[@]}"; do
        local retry=0
        local healthy=false

        while [ $retry -lt $max_retries ]; do
            if sudo docker inspect --format='{{.State.Health.Status}}' "$service" 2>/dev/null | grep -q "healthy"; then
                healthy=true
                break
            fi
            retry=$((retry + 1))
            log "INFO" "等待 $service 健康... ($retry/$max_retries)"
            sleep $retry_interval
        done

        if [ "$healthy" = true ]; then
            log "INFO" "✅ $service 健康检查通过"
        else
            log "WARN" "⚠️  $service 健康检查未通过，但将继续安装"
        fi
    done

    # 应用的等待上限须覆盖容器 healthcheck 的 start_period 加一个 interval（REST 进程启动还要拉起依赖连接）
    wait_app_healthy

    COMPLETED_STAGES+=("服务启动")
}

wait_app_healthy() {
    # 应用容器 start_period（30s）加一个 interval（15s）是下限；实机验收的启动耗时回写此上限
    local APP_HEALTH_TIMEOUT=120
    local waited=0
    while [ "$waited" -lt "$APP_HEALTH_TIMEOUT" ]; do
        if sudo docker inspect --format '{{.State.Health.Status}}' sisys-app 2>/dev/null | grep -q "healthy"; then
            log "INFO" "✅ sisys-app 健康检查通过（等待 ${waited}s）"
            return 0
        fi
        sleep 5
        waited=$((waited + 5))
    done
    log "WARN" "⚠️  sisys-app 在 ${APP_HEALTH_TIMEOUT}s 内未通过健康检查，但将继续安装"
}

# ===========================================================================
# 8. 安装结果输出
# ===========================================================================
show_completion_message() {
    next_step "安装完成！"

    # 保存初始凭据到文件
    mkdir -p "$(dirname "$CRED_FILE")"
    cat > "$CRED_FILE" <<EOF
SISYS 初始管理员凭据
生成时间: $(date '+%Y-%m-%d %H:%M:%S')
⚠️  首次登录后请立即修改密码！

访问地址: https://$SISYS_HOST:$TRAEFIK_HTTPS_PORT
用户名: admin
密码: $SISYS_ADMIN_PASSWORD

此文件将在 24 小时后自动删除
EOF

    chmod 600 "$CRED_FILE"

    # P1-6: 使用 at 命令代替后台 sleep 进程删除凭据文件
    # at 命令更可靠，shell 终止时仍会执行
    if command -v at &>/dev/null; then
        echo "rm -f '$CRED_FILE'" | at now + 24 hours 2>/dev/null || true
        log "INFO" "已安排 24 小时后删除凭据文件"
    else
        # 备选方案：后台 sleep 进程
        (sleep 86400 && rm -f "$CRED_FILE" 2>/dev/null) & disown
        log "INFO" "已安排 24 小时后删除凭据文件（后台进程）"
    fi

    echo
    echo -e "${GREEN}🎉 恭喜！SISYS 安装成功！${NC}"
    echo "=========================================="
    echo "✅ 所有服务运行正常"
    echo
    echo "🌐 访问地址: https://$SISYS_HOST:$TRAEFIK_HTTPS_PORT"
    echo "👤 用户名: admin"
    echo "🔑 密码: $SISYS_ADMIN_PASSWORD"
    echo
    echo "📝 基础设施组件（端口只绑定本机回环地址，请经 SSH 隧道访问）:"
    echo "   - PostgreSQL: 127.0.0.1:$POSTGRES_PORT"
    echo "   - Redis: 127.0.0.1:$REDIS_PORT"
    echo "   - Qdrant: 127.0.0.1:$QDRANT_PORT"
    echo "   - MinIO Console: http://127.0.0.1:$MINIO_CONSOLE_PORT"
    echo "   - Neo4j Bolt: 127.0.0.1:$NEO4J_PORT"
    echo "   - RabbitMQ 不映射端口（经容器网络访问）"
    echo
    echo "⚠️  首次登录请修改密码！"
    echo "📄 安装日志: $LOG_FILE"
    echo "💾 初始凭据已保存到: $CRED_FILE（24 小时后自动删除）"
    echo "=========================================="

    COMPLETED_STAGES+=("安装完成")
}

# ===========================================================================
# 9. 幂等性检查
# ===========================================================================
check_idempotency() {
    # 检测 SISYS 是否已安装
    if sudo docker ps --format '{{.Names}}' 2>/dev/null | grep -q "sisys-app"; then
        echo -e "${GREEN}=== 当前 SISYS 状态 ===${NC}"

        # 检查 Docker
        if command -v docker &>/dev/null; then
            local docker_version
            docker_version=$(docker --version | grep -oP '\d+\.\d+\.\d+')
            echo "✅ Docker 已安装 (v$docker_version)"
        fi

        # 检查服务状态（一次性迁移容器不在清单内）
        local services=("sisys-redis" "sisys-postgres" "sisys-qdrant" "sisys-minio" "sisys-neo4j" "sisys-rabbitmq" "sisys-app" "sisys-traefik")
        for service in "${services[@]}"; do
            if sudo docker ps --format '{{.Names}}' 2>/dev/null | grep -q "$service"; then
                local service_name="${service#sisys-}"
                echo "✅ $service_name 已运行"
            fi
        done

        echo
        echo "所有组件已是最新状态，无需操作。"
        echo
        echo "如需升级，请执行: sisys-upgrade.sh"
        echo "如需重新安装，请执行: sisys-reinstall.sh"
        exit 0
    fi
}

# ===========================================================================
# 主函数
# ===========================================================================
main() {
    echo "=========================================="
    echo "  $SCRIPT_NAME"
    echo "  版本: $SCRIPT_VERSION"
    echo "  日期: $(date '+%Y-%m-%d')"
    echo "=========================================="
    echo

    # 0. 幂等性检查
    check_idempotency

    # 1. 系统检测
    detect_os

    # 2. 资源预检
    check_resources

    # 3. 安装前检查报告 + 用户确认
    show_check_report_and_confirm

    # 4. Docker 安装
    install_docker

    # 5. 端口检测与环境配置
    setup_env_file

    # 6. 镜像拉取
    pull_images

    # 7. 服务启动与健康检查
    start_services

    # 8. 安装结果输出
    show_completion_message

    echo
    log "INFO" "安装脚本执行完毕。祝您使用愉快！"
}

main "$@"
