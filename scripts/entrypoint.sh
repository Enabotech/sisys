#!/bin/bash
# 应用入口脚本
# 功能：环境检查后按模式启动服务——三条路径互斥：
#   1. 带参数：exec "$@"（k8s 的 command 覆盖、安装包的迁移服务与调试入口）
#   2. SISYS_ENTRYPOINT_MODE=placeholder：占位服务（k3s 过渡形态，须显式设置才进入）
#   3. 缺省：REST 进程（uvicorn 应用工厂）
# 其他取值一律报错退出，不做任何猜测。

set -e

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1" >&2
}

# 环境检查
log_info "环境检查..."
log_info "Python 版本：$(python3 --version)"
log_info "运行用户：$(whoami)"

# GPU 检查
if command -v nvidia-smi &> /dev/null; then
    log_info "本应用环境 GPU 可用:"
    nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -n 1
else
    log_warn "GPU 不可用，使用 CPU 模式"
fi

# 启动逻辑
main() {
    if [ $# -gt 0 ]; then
        # 带参数：原样执行（支持 K8s command 覆盖）
        exec "$@"
    elif [ "${SISYS_ENTRYPOINT_MODE:-rest}" = "placeholder" ]; then
        # 占位模式：对任意路径返回 200 的简易 HTTP 服务（k8s 探针需要；绑定 0.0.0.0）
        log_warn "占位模式：在 ${SISYS_APP_LISTEN_PORT:-8080} 端口启动 HTTP 响应服务..."
        exec python3 -c "
import sys
from http.server import HTTPServer, BaseHTTPRequestHandler
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/plain')
        self.end_headers()
        self.wfile.write(b'Development Placeholder OK')
    def log_message(self, format, *args): pass
HTTPServer(('0.0.0.0', int(sys.argv[1])), Handler).serve_forever()
" "${SISYS_APP_LISTEN_PORT:-8080}"
    elif [ "${SISYS_ENTRYPOINT_MODE:-rest}" = "rest" ]; then
        # REST：必须用 /app/.venv/bin/python -m——src 未装入虚拟环境，只有 python -m 才把工作目录
        # /app 放进 sys.path；--no-proxy-headers：客户端地址解析只在网关实现一处
        log_info "启动 REST 服务：0.0.0.0:${SISYS_APP_LISTEN_PORT:-8080}"
        exec /app/.venv/bin/python -m uvicorn src.entrypoints.api_app:create_app --factory \
            --host 0.0.0.0 --port "${SISYS_APP_LISTEN_PORT:-8080}" --no-proxy-headers
    else
        log_error "SISYS_ENTRYPOINT_MODE 取值非法：'${SISYS_ENTRYPOINT_MODE}'（合法取值：rest（缺省）、placeholder）"
        exit 1
    fi
}

main "$@"
