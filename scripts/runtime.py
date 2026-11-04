#!/usr/bin/env python3
"""为缺少 flock / setsid 的开发环境提供短生命周期的进程管理辅助。"""
import fcntl
import os
import subprocess
import sys


def main():
    mode, *args = sys.argv[1:]
    if mode == "lock":
        lock_path, script, *script_args = args
        with open(lock_path, "a", encoding="utf-8") as lock:
            os.chmod(lock_path, 0o600)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 75
            return subprocess.call(["sh", script, *script_args], close_fds=True)
    if mode == "launch":
        log_path, working_dir, *command = args
        environment = os.environ.copy()
        environment.pop("QA_DIAMOND_LOCK_ROOT", None)
        with open(log_path, "ab", buffering=0) as log:
            child = subprocess.Popen(
                command, cwd=working_dir, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT,
                close_fds=True, start_new_session=True, env=environment,
            )
        print(child.pid, flush=True)
        return 0
    raise ValueError("未知运行模式")


if __name__ == "__main__":
    sys.exit(main())
