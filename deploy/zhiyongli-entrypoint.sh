#!/bin/sh
set -eu

# 必须在Python加载SQLite之前准备目录和环境，避免SQLite缓存小型/tmp。
state=/state
expect_state=0
for value do
  if [ "$expect_state" -eq 1 ]; then state=$value; break; fi
  case "$value" in
    --state) expect_state=1 ;;
    --state=*) state=${value#--state=}; break ;;
  esac
done
temporary=$state/tmp
if [ -L "$temporary" ]; then
  echo '评审临时目录不能重定向到状态卷之外' >&2
  exit 1
fi
mkdir -p "$temporary"
chmod 700 "$temporary"
export TMPDIR="$temporary" SQLITE_TMPDIR="$temporary"
exec python /app/tools/zhiyongli/worker.py "$@"
