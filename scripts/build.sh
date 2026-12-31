#!/bin/sh
set -euf
SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd -P)
. "$SCRIPT_DIR/common.sh"
[ "$#" -le 1 ] || fail '只支持一个目标参数。'
select_target "${1:-all}"
prepare_directories
run_locked "$SCRIPT_DIR/build.sh" "$@"
[ "$TARGET" = frontend ] || build_backend
if [ "$TARGET" != backend ]; then
    prepare_frontend
    (cd "$FRONTEND_DIR" && npm run build)
fi
message '构建完成。'
