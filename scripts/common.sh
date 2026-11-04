#!/bin/sh
# 由同目录入口脚本加载，兼容 POSIX sh（Portable Operating System Interface，可移植操作系统接口）。

PROJECT_ROOT=$(CDPATH= cd "$SCRIPT_DIR/.." && pwd -P)
BACKEND_DIR="$PROJECT_ROOT/backend"
FRONTEND_DIR="$PROJECT_ROOT/frontend"
RUNTIME_DIR="$PROJECT_ROOT/.runtime"
BACKEND_RUNTIME_JAR="$RUNTIME_DIR/qa-diamond-backend.jar"
CACHE_DIR="$PROJECT_ROOT/.cache"
LOG_DIR="$PROJECT_ROOT/logs"

fail() { printf '错误：%s\n' "$*" >&2; exit 1; }
message() { printf '%s\n' "$*"; }
require_command() { command -v "$1" >/dev/null 2>&1 || fail "缺少命令 $1，请先安装。"; }

if [ -f "$PROJECT_ROOT/.env" ]; then
    set -a
    . "$PROJECT_ROOT/.env"
    set +a
fi

BACKEND_HOST=${BACKEND_HOST:-127.0.0.1}
BACKEND_PORT=${BACKEND_PORT:-9090}
FRONTEND_HOST=${FRONTEND_HOST:-127.0.0.1}
FRONTEND_PORT=${FRONTEND_PORT:-6173}
SPRING_PROFILES_ACTIVE=${SPRING_PROFILES_ACTIVE:-local}
BACKEND_PROXY_TARGET=${BACKEND_PROXY_TARGET:-http://127.0.0.1:$BACKEND_PORT}
BACKEND_BUILD_ON_START=${BACKEND_BUILD_ON_START:-true}
START_TIMEOUT=${START_TIMEOUT:-60}
STOP_TIMEOUT=${STOP_TIMEOUT:-60}
MAVEN_SETTINGS_FILE=${MAVEN_SETTINGS_FILE:-$BACKEND_DIR/.mvn/settings.xml}
QA_RUNTIME_DIR=${QA_RUNTIME_DIR:-$RUNTIME_DIR}
export QA_RUNTIME_DIR
export BACKEND_HOST BACKEND_PORT FRONTEND_HOST FRONTEND_PORT SPRING_PROFILES_ACTIVE BACKEND_PROXY_TARGET

validate_number() {
    case "$2" in ''|*[!0-9]*) fail "$1 必须为正整数。" ;; esac
    [ "${#2}" -le 5 ] && [ "$2" -gt 0 ] || fail "$1 超出有效范围。"
}
validate_number BACKEND_PORT "$BACKEND_PORT"
validate_number FRONTEND_PORT "$FRONTEND_PORT"
[ "$BACKEND_PORT" -le 65535 ] && [ "$FRONTEND_PORT" -le 65535 ] || fail '端口必须在 1–65535 之间。'
[ "$BACKEND_PORT" -ne "$FRONTEND_PORT" ] || fail '前后端端口不能相同。'
validate_number START_TIMEOUT "$START_TIMEOUT"
validate_number STOP_TIMEOUT "$STOP_TIMEOUT"
case "$BACKEND_HOST" in 127.0.0.1|0.0.0.0) ;; *) fail 'BACKEND_HOST 仅支持 127.0.0.1 或 0.0.0.0。' ;; esac
case "$FRONTEND_HOST" in 127.0.0.1|0.0.0.0) ;; *) fail 'FRONTEND_HOST 仅支持 127.0.0.1 或 0.0.0.0。' ;; esac
case "$SPRING_PROFILES_ACTIVE" in local|database) ;; *) fail '当前工程支持 local 或 database 模式，请勿同时启用。' ;; esac
case "$BACKEND_BUILD_ON_START" in true|false) ;; *) fail 'BACKEND_BUILD_ON_START 必须为 true 或 false。' ;; esac

select_target() {
    TARGET=${1:-all}
    case "$TARGET" in all|backend|frontend) ;; *) fail '用法：sh scripts/脚本名.sh [all|backend|frontend]' ;; esac
}

prepare_directories() { mkdir -p "$RUNTIME_DIR" "$CACHE_DIR" "$LOG_DIR"; chmod 700 "$RUNTIME_DIR"; }

# 启动、停止、重启与构建共用文件锁；文件保留，锁随进程退出自动释放。
# 重启内部调用 stop/start 时复用外层锁，不会在两步之间被其他命令插入。
run_locked() {
    [ "${QA_DIAMOND_LOCK_ROOT:-}" != "$PROJECT_ROOT" ] || return 0
    LOCK_RESULT=0
    if command -v flock >/dev/null 2>&1; then
        QA_DIAMOND_LOCK_ROOT="$PROJECT_ROOT" flock -n -E 75 --close "$RUNTIME_DIR/lifecycle.lock" sh "$@" || LOCK_RESULT=$?
    elif command -v python3 >/dev/null 2>&1; then
        QA_DIAMOND_LOCK_ROOT="$PROJECT_ROOT" python3 "$SCRIPT_DIR/runtime.py" lock "$RUNTIME_DIR/lifecycle.lock" "$@" || LOCK_RESULT=$?
    else
        fail '启停互斥需要 flock（Linux 的 util-linux）或 Python 3。'
    fi
    if [ "$LOCK_RESULT" -eq 75 ]; then message '已有启动、停止、重启或构建操作正在执行，请待其结束后重试。' >&2; fi
    exit "$LOCK_RESULT"
}

# 创建独立会话并关闭继承的描述符，启动脚本退出后不必保留空闲终端。
launch_detached() {
    DETACHED_LOG=$1
    DETACHED_CWD=$2
    shift 2
    if command -v python3 >/dev/null 2>&1; then
        NEW_PID=$(python3 "$SCRIPT_DIR/runtime.py" launch "$DETACHED_LOG" "$DETACHED_CWD" "$@") || fail '后台进程创建失败。'
    elif command -v setsid >/dev/null 2>&1; then
        (cd "$DETACHED_CWD" && unset QA_DIAMOND_LOCK_ROOT && exec nohup setsid "$@") >> "$DETACHED_LOG" 2>&1 < /dev/null &
        NEW_PID=$!
    else
        fail '后台启动需要 setsid（Linux 的 util-linux）或 Python 3。'
    fi
}

select_service() {
    SERVICE=$1
    PID_FILE="$RUNTIME_DIR/$SERVICE.pid"
    SERVICE_LOG="$LOG_DIR/$SERVICE.log"
    case "$SERVICE" in
        backend) SERVICE_PORT=$BACKEND_PORT; SERVICE_URL="http://127.0.0.1:$BACKEND_PORT/actuator/health" ;;
        frontend) SERVICE_PORT=$FRONTEND_PORT; SERVICE_URL="http://127.0.0.1:$FRONTEND_PORT/" ;;
        *) fail '未知服务。' ;;
    esac
}

process_fingerprint() { LC_ALL=C ps -p "$1" -o lstart= -o args= 2>/dev/null | sed 's/^[[:space:]]*//'; }

# 返回 0：本项目进程；1：未运行；2：记录异常或进程被复用，禁止发送停止信号。
owned_process() {
    select_service "$1"
    CURRENT_PID=''
    [ -s "$PID_FILE" ] || return 1
    CURRENT_PID=$(sed -n '1p' "$PID_FILE")
    case "$CURRENT_PID" in ''|*[!0-9]*) return 2 ;; esac
    [ "${#CURRENT_PID}" -le 10 ] && [ "$CURRENT_PID" -gt 1 ] || return 2
    # 一次 ps 同时取得状态与身份，避免进程退出发生在多次查询之间。
    PROCESS_SNAPSHOT=$(LC_ALL=C ps -p "$CURRENT_PID" -o stat= -o lstart= -o args= 2>/dev/null) || return 1
    PROCESS_STATE=$(printf '%s\n' "$PROCESS_SNAPSHOT" | awk '{print $1}')
    case "$PROCESS_STATE" in *Z*) return 1 ;; esac
    RECORDED_FINGERPRINT=$(sed -n '2p' "$PID_FILE")
    ACTUAL_FINGERPRINT=$(printf '%s\n' "$PROCESS_SNAPSHOT" | sed 's/^[[:space:]]*[^[:space:]]*[[:space:]]*//')
    case "$SERVICE" in
        backend)
            # 兼容旧的 target 路径，当前版本从独立运行包启动。
            case "$RECORDED_FINGERPRINT" in *"$BACKEND_RUNTIME_JAR"*|*"$BACKEND_DIR/target/qa-diamond-backend.jar"*) ;; *) return 2 ;; esac
            ;;
        frontend)
            case "$RECORDED_FINGERPRINT" in *"$FRONTEND_DIR/node_modules/vite/bin/vite.js"*) ;; *) return 2 ;; esac
            ;;
    esac
    # 退出时系统可能先清空命令行，再回收进程；启动时间才是此时稳定的身份依据。
    RECORDED_START=$(printf '%s\n' "$RECORDED_FINGERPRINT" | awk '{print $1, $2, $3, $4, $5}')
    ACTUAL_START=$(printf '%s\n' "$ACTUAL_FINGERPRINT" | awk '{print $1, $2, $3, $4, $5}')
    [ -n "$RECORDED_START" ] && [ "$RECORDED_START" = "$ACTUAL_START" ] || return 2
}

check_port() {
    if command -v lsof >/dev/null 2>&1; then
        PORT_RESULT=0
        lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1 || PORT_RESULT=$?
        case "$PORT_RESULT" in 0) fail "端口 $1 已被占用，不会停止占用它的进程。" ;; 1) ;; *) fail "无法检查端口 $1。" ;; esac
    elif command -v ss >/dev/null 2>&1; then
        PORT_LISTENERS=$(ss -ltnH "sport = :$1") || fail "无法检查端口 $1。"
        [ -z "$PORT_LISTENERS" ] || fail "端口 $1 已被占用，不会停止占用它的进程。"
    else
        fail '端口检测需要 lsof 或 ss，请先安装其中之一。'
    fi
}

check_java() {
    if [ -n "${JAVA_HOME:-}" ]; then JAVA_BIN="$JAVA_HOME/bin/java"; else JAVA_BIN=$(command -v java) || fail '请安装 Java 17。'; fi
    [ -x "$JAVA_BIN" ] || fail '找不到 Java，请检查 JAVA_HOME。'
    JAVA_MAJOR=$("$JAVA_BIN" -version 2>&1 | sed -n '1s/.*version "\([0-9][0-9]*\).*/\1/p')
    [ "$JAVA_MAJOR" = 17 ] || fail '本项目使用 Java 17，请将 JAVA_HOME 指向 Java 17。'
}

check_node() {
    require_command node
    require_command npm
    node -e 'const [major, minor] = process.versions.node.split(".").map(Number); process.exit(major > 22 || (major === 22 && minor >= 12) ? 0 : 1)' || fail '前端需要 Node.js 22.12 或更高版本。'
    NODE_BIN=$(command -v node)
}

build_backend() {
    check_java
    message '构建后端（Java 17 / Maven Wrapper）…'
    (
        cd "$BACKEND_DIR"
        MAVEN_USER_HOME="$CACHE_DIR/maven" sh ./mvnw -B -ntp -s "$MAVEN_SETTINGS_FILE" \
            "-Dmaven.repo.local=$CACHE_DIR/maven/repository" "$@" package
    )
}

prepare_frontend() {
    check_node
    [ -f "$FRONTEND_DIR/package-lock.json" ] || fail '缺少 frontend/package-lock.json，请先在前端目录执行 npm install。'
    DEPS_FINGERPRINT=$(cksum "$FRONTEND_DIR/package-lock.json" | awk '{print $1 ":" $2}')
    SAVED_DEPS=''
    if [ -f "$RUNTIME_DIR/frontend-deps.checksum" ]; then SAVED_DEPS=$(cat "$RUNTIME_DIR/frontend-deps.checksum"); fi
    if [ ! -f "$FRONTEND_DIR/node_modules/vite/bin/vite.js" ] || [ "$SAVED_DEPS" != "$DEPS_FINGERPRINT" ]; then
        message '按锁定版本安装前端依赖…'
        (cd "$FRONTEND_DIR" && npm ci --cache "$CACHE_DIR/npm" --no-audit --no-fund)
        printf '%s\n' "$DEPS_FINGERPRINT" > "$RUNTIME_DIR/frontend-deps.checksum"
    fi
}

preflight_service() {
    PROCESS_STATUS=0
    owned_process "$1" || PROCESS_STATUS=$?
    case "$PROCESS_STATUS" in
        0) message "$1 已运行（进程号 $CURRENT_PID）。" ;;
        1) check_port "$SERVICE_PORT" ;;
        2) fail "$PID_FILE 与当前进程不匹配，请先核对该记录；未操作其他进程。" ;;
    esac
}

start_service() {
    PROCESS_STATUS=0
    owned_process "$1" || PROCESS_STATUS=$?
    [ "$PROCESS_STATUS" -ne 0 ] || return 0
    [ "$PROCESS_STATUS" -ne 2 ] || fail '进程记录异常，拒绝启动。'
    if [ "$SERVICE" = backend ]; then
        if [ "$SPRING_PROFILES_ACTIVE" = database ]; then
            [ -f "$BACKEND_DIR/config/application-database.yml" ] || fail '请先填写 backend/config/application-database.yml。'
        fi
        if [ "$BACKEND_BUILD_ON_START" = true ]; then build_backend -DskipTests; else check_java; fi
        [ -f "$BACKEND_DIR/target/qa-diamond-backend.jar" ] || fail '后端运行包不存在，请执行 sh scripts/build.sh backend。'
        # 运行包独立于构建产物，避免构建替换 jar 时影响当前进程的类加载。
        cp "$BACKEND_DIR/target/qa-diamond-backend.jar" "$BACKEND_RUNTIME_JAR"
        # 按空格拆分 JVM 参数，不使用 eval，禁用文件名展开。
        set -- ${BACKEND_JAVA_OPTS:--Xms128m -Xmx512m -Dfile.encoding=UTF-8}
        launch_detached "$SERVICE_LOG" "$PROJECT_ROOT" "$JAVA_BIN" "$@" "-Dqa.diamond.root=$PROJECT_ROOT" \
            -jar "$BACKEND_RUNTIME_JAR" \
            "--spring.config.additional-location=optional:file:$BACKEND_DIR/config/"
        STARTED_BACKEND=1
    else
        prepare_frontend
        launch_detached "$SERVICE_LOG" "$FRONTEND_DIR" "$NODE_BIN" "$FRONTEND_DIR/node_modules/vite/bin/vite.js" \
            --host "$FRONTEND_HOST" --port "$FRONTEND_PORT" --strictPort
        STARTED_FRONTEND=1
    fi
    # 等待 nohup / 子 shell 完成 exec，避免把过渡进程命令记录为最终身份。
    PROCESS_READY=false
    for PROCESS_ATTEMPT in 1 2 3 4 5; do
        NEW_FINGERPRINT=$(process_fingerprint "$NEW_PID") || fail "$SERVICE 启动失败，请查看 $SERVICE_LOG。"
        printf '%s\n%s\n' "$NEW_PID" "$NEW_FINGERPRINT" > "$PID_FILE"
        # lstart 固定为五个字段，使用同一快照中的命令判断，避免 nohup -> java/node 的竞态。
        PROCESS_COMMAND=$(printf '%s\n' "$NEW_FINGERPRINT" | awk '{print $6}')
        case "$SERVICE:${PROCESS_COMMAND##*/}" in backend:java|frontend:node) PROCESS_READY=true; break ;; esac
        sleep 1
    done
    [ "$PROCESS_READY" = true ] || fail "$SERVICE 未完成进程初始化，请查看 $SERVICE_LOG。"
    STARTED_AT=$(date +%s)
    while :; do
        owned_process "$SERVICE" || fail "$SERVICE 已退出或进程记录发生变化，请查看 $SERVICE_LOG。"
        if curl --noproxy '*' --fail --silent --output /dev/null --max-time 2 "$SERVICE_URL"; then
            owned_process "$SERVICE" || fail "$SERVICE 在启动检查期间退出。"
            message "$SERVICE 启动成功，端口 $SERVICE_PORT，进程号 $CURRENT_PID。"
            return 0
        fi
        [ $(( $(date +%s) - STARTED_AT )) -lt "$START_TIMEOUT" ] || fail "$SERVICE 启动超时，请查看 $SERVICE_LOG。"
        sleep 1
    done
}

stop_service() {
    PROCESS_STATUS=0
    owned_process "$1" || PROCESS_STATUS=$?
    case "$PROCESS_STATUS" in
        1) [ ! -f "$PID_FILE" ] || : > "$PID_FILE"; message "$1 未运行。"; return 0 ;;
        2) message "$1 的进程记录不匹配，已拒绝停止。" >&2; return 1 ;;
    esac
    STOP_PID=$CURRENT_PID
    kill -TERM "$STOP_PID" || return 1
    STOPPED_AT=$(date +%s)
    while kill -0 "$STOP_PID" 2>/dev/null; do
        PROCESS_STATUS=0
        owned_process "$SERVICE" || PROCESS_STATUS=$?
        [ "$PROCESS_STATUS" -ne 1 ] || break
        [ "$PROCESS_STATUS" -eq 0 ] || { message '停止期间进程身份发生变化，已中止。' >&2; return 1; }
        if [ $(( $(date +%s) - STOPPED_AT )) -ge "$STOP_TIMEOUT" ]; then
            message "$SERVICE 未在限定时间退出，终止本项目进程 $STOP_PID。"
            kill -KILL "$STOP_PID" || return 1
            break
        fi
        sleep 1
    done
    : > "$PID_FILE"
    message "$SERVICE 已停止。"
}

status_service() {
    PROCESS_STATUS=0
    owned_process "$1" || PROCESS_STATUS=$?
    case "$PROCESS_STATUS" in
        0) message "$1：运行中，进程号 $CURRENT_PID，日志 $SERVICE_LOG" ;;
        1) message "$1：未运行" ;;
        2) message "$1：进程记录异常，未操作任何进程"; return 1 ;;
    esac
}
