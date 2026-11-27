"""Launcher 自更新模块：下载新版本 → 原子替换当前可执行文件 → 重启。

设计要点：
- Windows 下 .exe 被锁定，不能直接覆盖。解决方案：
  1. 下载新 exe → launcher.new
  2. 生成 updater 脚本（等待当前 PID 退出 → 备份/替换 → 重启）
  3. 后台 spawn updater，然后主进程退出
- Linux 下同样思路：updater.sh
- 脚本完成后清理 launcher.new / updater 脚本 / .old 备份；
  新版 Launcher 启动时也会兜底清理这些临时文件，避免残留。
"""

import os
import subprocess
import sys
from pathlib import Path


# 自更新期间允许出现的临时文件；其余历史残留一律在启动时清理。
# updater-trace.log 也在列表里：升级成功后新实例把它删掉；
# 升级失败时它不会被删（新实例没起来），完整保留现场供排障。
_UPDATE_TEMP_NAMES = (
    "launcher.new",
    "updater.bat",
    "updater.sh",
    "launcher.exe.old",
    "launcher.old",
    "updater-trace.log",
    # 旧版独立 stdout 日志（已并入 launcher.log）
    "launcher-stdout.log",
    "launcher-stdout.log.1",
    "launcher-stdout.log.2",
)


def cleanup_update_artifacts(base_dir=None, keep=None):
    """清理自更新临时文件；升级完成后 / 新实例启动时调用。

    keep 用于刚下载好的 launcher.new（马上要交给 updater 使用）。
    """
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).parent
    elif base_dir is not None:
        base = Path(base_dir)
    else:
        base = Path(__file__).resolve().parent.parent
    keep_resolved = {Path(p).resolve() for p in (keep or [])}
    removed = []
    for name in _UPDATE_TEMP_NAMES:
        p = base / name
        try:
            if not p.exists() or p.resolve() in keep_resolved:
                continue
            p.unlink()
            removed.append(name)
        except OSError:
            continue
    return removed


def launch_self_update(new_exe: Path):
    """安排后台脚本替换当前 exe 并重启。new_exe 为已下载好的新二进制路径。

    仅在打包态（frozen）可调用：开发态由 do_launcher_update 走 zip 覆盖分支，
    不会到这里（防御性检查，避免误替换 python 解释器）。
    调用方应先下载好 launcher.new 再调用本函数（避免重复下载）。
    返回 (ok, msg)。
    """
    if not getattr(sys, "frozen", False):
        return False, "仅打包模式支持二进制自更新"
    current_exe = Path(sys.executable)
    exe_dir = current_exe.parent

    if not new_exe.exists():
        return False, f"新二进制不存在: {new_exe}"

    # 清掉上次失败遗留的 updater / 旧备份 / 独立 stdout 日志；
    # 本次下载好的 launcher.new 要保留。
    cleanup_update_artifacts(exe_dir, keep={new_exe})

    # 生成 updater 脚本
    is_windows = os.name == "nt"
    if is_windows:
        script_path = _write_windows_updater(current_exe, new_exe)
    else:
        script_path = _write_linux_updater(current_exe, new_exe)

    # 后台 spawn updater 脚本
    try:
        if is_windows:
            # 只用 CREATE_NO_WINDOW（隐藏但存在的控制台，子进程继承）。
            # 不要加 DETACHED_PROCESS：cmd 没有控制台时，tasklist/find/ping
            # 等每个子进程都会各自新建一个"可见"控制台窗口，导致黑框残留。
            CREATE_NO_WINDOW = 0x08000000
            # CREATE_BREAKAWAY_FROM_JOB：脱离任何外层 Job Object。
            # 某些启动器/安全软件会把 launcher 放进 kill-on-close 的 Job，
            # updater 若继承 Job 成员身份，launcher 一退出就会被连带击杀，
            # 表现为"下载完成但永远不替换"。作业不允许脱离时 CreateProcess
            # 直接失败，回退到不带 breakaway 的普通启动。
            CREATE_BREAKAWAY_FROM_JOB = 0x01000000
            popen_kwargs = dict(
                cwd=str(exe_dir),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
            try:
                subprocess.Popen(
                    ["cmd", "/c", str(script_path)],
                    creationflags=CREATE_NO_WINDOW | CREATE_BREAKAWAY_FROM_JOB,
                    **popen_kwargs,
                )
            except OSError:
                subprocess.Popen(
                    ["cmd", "/c", str(script_path)],
                    creationflags=CREATE_NO_WINDOW,
                    **popen_kwargs,
                )
        else:
            # Linux: nohup 后台运行
            subprocess.Popen(
                ["nohup", str(script_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(exe_dir),
                start_new_session=True,
            )
        return True, "update scheduled"
    except Exception as e:
        return False, f"failed to spawn updater: {e}"


def _write_windows_updater(current_exe: Path, new_exe: Path) -> Path:
    """生成 Windows updater.bat：等待当前 PID 退出 → 备份/替换 → 重启。

    每一步都追加写入 updater-trace.log：升级成功后新实例启动时会把它清掉；
    升级失败（新实例没起来）时它完整保留，是排障的唯一现场。
    """
    script = current_exe.parent / "updater.bat"
    trace = current_exe.parent / "updater-trace.log"
    image_name = current_exe.name
    old_exe = current_exe.with_name(current_exe.name + ".old")
    my_pid = os.getpid()
    # 注意：cmd.exe 按系统 ANSI 代码页解析批处理。注释保持 ASCII；
    # 路径必须用 mbcs 编码写入，否则中文目录会被读成乱码路径。
    script_content = f"""@echo off
setlocal EnableDelayedExpansion
set "TARGET={current_exe}"
set "NEW={new_exe}"
set "OLD={old_exe}"
set "IMAGE={image_name}"
set "PID={my_pid}"
set "TRACE={trace}"
set /a TRY=0
set /a WAIT=0

echo %DATE% %TIME% updater start, waiting for pid %PID% >> "%TRACE%"

rem remove an old backup from a previous failed update
if exist "%OLD%" del /f /q "%OLD%" >NUL 2>&1

rem wait for THIS exact PID; the tasklist PID filter is exact and the
rem image-name match avoids matching the "INFO: no tasks" line.
rem Hard cap ~30s: if the old process refuses to exit, force kill it so
rem the update can never hang forever.
:wait_loop
%SystemRoot%\\System32\\tasklist.exe /FI "PID eq %PID%" /NH 2>NUL | %SystemRoot%\\System32\\find.exe /I "%IMAGE%" >NUL
if errorlevel 1 goto wait_done
set /a WAIT+=1
if %WAIT% GEQ 30 (
    echo %TIME% wait timeout, force kill pid %PID% >> "%TRACE%"
    %SystemRoot%\\System32\\taskkill.exe /F /PID %PID% >NUL 2>&1
    %SystemRoot%\\System32\\ping.exe -n 3 127.0.0.1 >NUL
    goto wait_done
)
%SystemRoot%\\System32\\ping.exe -n 2 127.0.0.1 >NUL
goto wait_loop
:wait_done
echo %TIME% old process gone after %WAIT% checks >> "%TRACE%"
%SystemRoot%\\System32\\ping.exe -n 3 127.0.0.1 >NUL

rem the new binary must exist BEFORE we touch the target: a missing
rem launcher.new is a hard failure, not a silent success
set "HADNEW="
if exist "%NEW%" set "HADNEW=1"
if not defined HADNEW (
    echo %TIME% launcher.new MISSING, abort without touching target >> "%TRACE%"
    del /f /q "%~f0" >NUL 2>&1
    exit /b 1
)

rem move target to .old (rename is more reliable than delete on Windows)
:replace_loop
if exist "%TARGET%" ren "%TARGET%" "%OLD%" >NUL 2>&1
if exist "%TARGET%" (
    %SystemRoot%\\System32\\ping.exe -n 2 127.0.0.1 >NUL
    set /a TRY+=1
    if !TRY! LSS 20 goto replace_loop
)
echo %TIME% rename done, try=!TRY! >> "%TRACE%"

rem install the new binary
move /Y "%NEW%" "%TARGET%" >NUL 2>&1
if exist "%NEW%" (
    echo %TIME% move FAILED, rollback old launcher >> "%TRACE%"
    rem failed: restore the old launcher, clean temp files and do not restart
    if not exist "%TARGET%" if exist "%OLD%" ren "%OLD%" "%TARGET%" >NUL 2>&1
    if exist "%OLD%" del /f /q "%OLD%" >NUL 2>&1
    del /f /q "%NEW%" >NUL 2>&1
    if exist "%TARGET%" start "" "%TARGET%"
    echo %TIME% rollback finished, updater exit 1 >> "%TRACE%"
    del /f /q "%~f0" >NUL 2>&1
    exit /b 1
)

rem success: clean backup, restart, then delete this script
echo %TIME% replace OK, restarting new launcher >> "%TRACE%"
if exist "%OLD%" del /f /q "%OLD%" >NUL 2>&1
start "" "%TARGET%"
del /f /q "%~f0" >NUL 2>&1
exit /b 0
"""
    try:
        script.write_text(script_content, encoding="mbcs", newline="\r\n")
    except (LookupError, UnicodeError, OSError):
        # 极少见：无 mbcs 编码时退回 UTF-8（路径此时应保持 ASCII）
        script.write_text(script_content, encoding="utf-8", newline="\r\n")
    return script


def _write_linux_updater(current_exe: Path, new_exe: Path) -> Path:
    """生成 Linux updater.sh：等待当前 PID 退出 → 备份/替换 → 重启。"""
    script = current_exe.parent / "updater.sh"
    old_exe = current_exe.with_name(current_exe.name + ".old")
    my_pid = os.getpid()
    script_content = f"""#!/bin/bash
TARGET="{current_exe}"
NEW="{new_exe}"
OLD="{old_exe}"
PID={my_pid}

# wait for THIS launcher process (by PID) to exit; force kill after ~30s
WAIT=0
while kill -0 "$PID" 2>/dev/null; do
    WAIT=$((WAIT+1))
    if [ "$WAIT" -ge 30 ]; then
        kill -9 "$PID" 2>/dev/null || true
        sleep 2
        break
    fi
    sleep 1
done
sleep 1

# remove an old backup from a previous failed update
rm -f -- "$OLD"

# move target to .old first, then install the new binary
mv -f -- "$TARGET" "$OLD" 2>/dev/null || true
if ! mv -f -- "$NEW" "$TARGET"; then
    mv -f -- "$OLD" "$TARGET" 2>/dev/null || true
    rm -f -- "$NEW"
    chmod +x "$TARGET" 2>/dev/null || true
    rm -f -- "$0"
    if [ -f "$TARGET" ]; then exec "$TARGET"; fi
    exit 1
fi

# success: clean backup and this script, then restart
rm -f -- "$OLD"
chmod +x "$TARGET"
rm -f -- "$0"
exec "$TARGET"
"""
    script.write_text(script_content, encoding="utf-8")
    script.chmod(0o755)
    return script
