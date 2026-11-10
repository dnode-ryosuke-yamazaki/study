"""監視スレッドの投稿先フォルダへの書き出し。

投稿先は teams-post と共用の設定ファイル ~/.claude/config/project-profiles.json の
user.teams.destinations から表示名「Digest監視」で引く。書き方は teams-post と同じで、
投稿先フォルダに post-<年月日-時分秒>.txt を新規作成し、Power Automate のフローが監視スレッドへ投稿する。
書式の正は specs/failure-notification/appendix.md「本文」「投稿先の設定」。
"""

import ctypes
import ctypes.util
import datetime as dt
import json
import os
import sys
import time

LABEL = "Digest監視"
DEFAULT_PROFILES = os.path.join("~", ".claude", "config", "project-profiles.json")
ATTEMPTS = 3
INTERVAL_SECONDS = 10
MAX_SEQUENCE = 1000

# setiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_PROCESS, IOPOL_MATERIALIZE_DATALESS_FILES_ON)
_IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES = 3
_IOPOL_SCOPE_PROCESS = 0
_IOPOL_MATERIALIZE_DATALESS_FILES_ON = 2


class _NoDestination(Exception):
    """投稿先の設定やフォルダが無い。試し直しても変わらないので、やり直さずに諦める。"""


def materialize_dataless_files():
    """launchd から OneDrive の同期フォルダへ書くと EDEADLK になる例への備え(読み上げプレーヤーと同じ値)。"""
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    if libc.setiopolicy_np(_IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, _IOPOL_SCOPE_PROCESS,
                           _IOPOL_MATERIALIZE_DATALESS_FILES_ON) != 0:
        raise OSError(ctypes.get_errno(), "setiopolicy_np failed")


def _folder(profiles_path):
    try:
        with open(os.path.expanduser(profiles_path), encoding="utf-8") as f:
            folder = json.load(f)["user"]["teams"]["destinations"][LABEL]["folder_path"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise _NoDestination(type(e).__name__) from None
    if not isinstance(folder, str) or not os.path.isdir(folder):
        # フォルダは作らない。同期が外れているのにローカルにだけ作って成功扱いにしないため
        raise _NoDestination("FileNotFoundError")
    return folder


def _names(now):
    stamp = now.strftime("%Y%m%d-%H%M%S")
    yield f"post-{stamp}.txt"
    for sequence in range(2, MAX_SEQUENCE + 1):
        yield f"post-{stamp}-{sequence}.txt"


def _write_once(folder, content, now, opener):
    for name in _names(now):
        path = os.path.join(folder, name)
        try:
            f = opener(path, "x", encoding="utf-8")
        except FileExistsError:
            continue  # 上書きすると新規作成のきっかけが出ないので、次の連番を試す
        try:
            with f:
                f.write(content)
        except OSError:
            try:
                os.remove(path)  # 書きかけのファイルが投稿されないように消す
            except OSError:
                pass
            raise
        return
    raise FileExistsError("空いているファイル名が無い")


def write_post(content, profiles_path=DEFAULT_PROFILES, now=None, sleep=time.sleep,
               set_policy=materialize_dataless_files, opener=open):
    """本文を投稿先フォルダへ書き出し、書けたかを返す。例外は外へ出さない。

    書き込みの失敗は INTERVAL_SECONDS おきに最大 ATTEMPTS 回まで試す。投稿先の設定やフォルダが無いときは1回で諦める。
    標準エラーには例外の種類だけを出し、フォルダのパスと本文は出さない。
    """
    try:
        set_policy()
    except Exception:
        pass  # 切り替えられなくても書き出しは続ける
    now = now or dt.datetime.now()
    try:
        folder = _folder(profiles_path)
    except _NoDestination as e:
        print(f"failure-notification: write_failed {e}", file=sys.stderr)
        return False
    for attempt in range(1, ATTEMPTS + 1):
        try:
            _write_once(folder, content, now, opener)
            return True
        except OSError as e:
            error = type(e).__name__
        if attempt < ATTEMPTS:
            sleep(INTERVAL_SECONDS)
    print(f"failure-notification: write_failed {error}", file=sys.stderr)
    return False
