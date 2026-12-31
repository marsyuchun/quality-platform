#!/bin/sh
set -euf
SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd -P)
. "$SCRIPT_DIR/common.sh"
[ "$#" -le 1 ] || fail '只支持一个目标参数。'
select_target "${1:-all}"
prepare_directories
run_locked "$SCRIPT_DIR/stop.sh" "$@"
STOP_RESULT=0
if [ "$TARGET" != backend ]; then stop_service frontend || STOP_RESULT=1; fi
if [ "$TARGET" != frontend ]; then stop_service backend || STOP_RESULT=1; fi
exit "$STOP_RESULT"
