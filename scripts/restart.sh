#!/bin/sh
set -euf
SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd -P)
. "$SCRIPT_DIR/common.sh"
[ "$#" -le 1 ] || fail '只支持一个目标参数。'
select_target "${1:-all}"
check_database_start
prepare_directories
run_locked "$SCRIPT_DIR/restart.sh" "$@"
sh "$SCRIPT_DIR/stop.sh" "$TARGET"
sh "$SCRIPT_DIR/start.sh" "$TARGET"
