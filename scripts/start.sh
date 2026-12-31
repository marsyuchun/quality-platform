#!/bin/sh
set -euf
SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd -P)
. "$SCRIPT_DIR/common.sh"
[ "$#" -le 1 ] || fail '只支持一个目标参数。'
select_target "${1:-all}"
check_database_start
prepare_directories
run_locked "$SCRIPT_DIR/start.sh" "$@"
require_command curl
require_command ps
prepare_directories
STARTED_BACKEND=0
STARTED_FRONTEND=0

rollback_start() {
    START_EXIT=$?
    trap - 0
    if [ "$START_EXIT" -ne 0 ]; then
        message '启动失败，回收本次新启动的进程，已有运行进程保持不变。' >&2
        [ "$STARTED_FRONTEND" -eq 0 ] || stop_service frontend || :
        [ "$STARTED_BACKEND" -eq 0 ] || stop_service backend || :
    fi
    exit "$START_EXIT"
}
trap rollback_start 0
trap 'exit 130' INT
trap 'exit 143' TERM

[ "$TARGET" = frontend ] || preflight_service backend
[ "$TARGET" = backend ] || preflight_service frontend
[ "$TARGET" = frontend ] || start_service backend
[ "$TARGET" = backend ] || start_service frontend
message "前端：http://127.0.0.1:$FRONTEND_PORT"
message "后端：http://127.0.0.1:$BACKEND_PORT/api/health"
