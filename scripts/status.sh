#!/bin/sh
set -euf
SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd -P)
. "$SCRIPT_DIR/common.sh"
[ "$#" -le 1 ] || fail '只支持一个目标参数。'
select_target "${1:-all}"
STATUS_RESULT=0
if [ "$TARGET" != frontend ]; then status_service backend || STATUS_RESULT=1; fi
if [ "$TARGET" != backend ]; then status_service frontend || STATUS_RESULT=1; fi
exit "$STATUS_RESULT"
