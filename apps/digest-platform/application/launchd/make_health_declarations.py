"""アプリ登録表(launchd/apps.json)から、日次ヘルスチェックの宣言の条目を作る。

    python3 launchd/make_health_declarations.py            # 条目を標準出力に出すだけ
    python3 launchd/make_health_declarations.py --apply    # 宣言ファイルへ反映する

識別名と時刻は make_plists.py と同じ関数・定数から取り、plist の起動時刻と点検の時刻の一覧をずらさない。
書式の正は specs/failure-notification/appendix.md「宣言の条目」。
"""

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import tempfile

LAUNCHD_DIR = os.path.dirname(os.path.abspath(__file__))
if LAUNCHD_DIR not in sys.path:
    sys.path.insert(0, LAUNCHD_DIR)

import make_plists
from digest_runner import registry

KIND_NAMES = {"publish": "記事公開", "review": "月次見直し"}
WEEKDAY_NAMES = "日月火水木金土"
NOT_ALWAYS_COMMENT = "配信曜日・見直しの日にしか動かないため、日々の稼働判定はしない"
LABEL_PREFIX = "com.example.digest-"
DEFAULT_DECLARATIONS = os.path.join("~", ".claude", "config", "automation-health-check.json")
JST = dt.timezone(dt.timedelta(hours=9))


class DeclarationsUnusable(Exception):
    """宣言ファイルが無い、または JSON の宣言として読めない。"""


def _hhmm(time):
    return f"{time[0]:02d}:{time[1]:02d}"


def _times(kind, spec):
    if kind == "review":
        return [_hhmm(make_plists.REVIEW_TIME)]
    times = [make_plists.PUBLISH_FIRST] + (list(make_plists.PUBLISH_RETRIES) if spec["maxAttempts"] >= 2 else [])
    return [_hhmm(t) for t in times]


def _description(app, kind, spec, daily):
    if kind == "review":
        return f"{app} の月次見直し案を作る(毎月{spec['dayOfMonth']}日)"
    if daily:
        return f"{app} の記事を作って公開する(失敗すると監視スレッドに届く)"
    days = "・".join(WEEKDAY_NAMES[w] for w in sorted(set(spec["weekdays"])))
    return f"{app} の記事を作って公開する({days}曜日)"


def build_entry(app, kind, spec):
    daily = kind == "publish" and set(spec["weekdays"]) == make_plists.ALL_WEEKDAYS
    entry = {
        "name": f"digest {app} {KIND_NAMES[kind]}",
        "label": make_plists.label(app, kind),
        "description": _description(app, kind, spec, daily),
        "trigger": {"type": "calendar", "times": _times(kind, spec)},
    }
    if not daily:
        entry["notAlwaysScheduled"] = True
        entry["_notAlwaysScheduledComment"] = NOT_ALWAYS_COMMENT
    entry["evidence"] = {
        "format": "log",
        "path": f"~/Library/Application Support/digest/{app}/runner-{kind}.log",
        "doneMarker": "RUN-SUCCEEDED",
        "failureMarkers": ["RUN-FAILED"],
    }
    return entry


def build_entries(reg):
    """有効な記事公開と見直しの日が決まった月次見直しの条目を、登録表の順に返す。"""
    entries = []
    for app in reg.apps():
        for kind in registry.KINDS:
            try:
                spec = reg.get(app, kind)
            except registry.Unregistered:
                continue
            entries.append(build_entry(app, kind, spec))
    return entries


def _read_declarations(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError as e:
        raise DeclarationsUnusable(f"宣言ファイルがありません: {path}") from e
    except (OSError, ValueError) as e:
        raise DeclarationsUnusable(f"宣言ファイルを JSON として読めません: {path}: {type(e).__name__}") from e
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise DeclarationsUnusable(f"宣言ファイルに jobs の一覧がありません: {path}")
    return data


def merge(data, entries):
    """label が com.example.digest- で始まる条目を取り除き、作った条目を末尾に足した宣言を返す。"""
    kept = [j for j in data["jobs"] if not (isinstance(j, dict) and str(j.get("label", "")).startswith(LABEL_PREFIX))]
    merged = dict(data)
    merged["jobs"] = kept + entries
    return merged


def _backup(path, now):
    base = f"{path}.bak-{now.strftime('%Y%m%d-%H%M%S')}"
    backup, n = base, 0
    while os.path.exists(backup):
        n += 1
        backup = f"{base}-{n}"
    shutil.copy2(path, backup)
    return backup


def _write_json(path, data):
    fd, tmp = tempfile.mkstemp(prefix=".health-check.", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def apply(path, entries, now):
    """控えを残してから宣言ファイルへ反映し、控えのパスを返す。"""
    data = _read_declarations(path)
    backup = _backup(path, now)
    _write_json(path, merge(data, entries))
    return backup


def main(argv=None, registry_path=None, declarations_path=None, now=None):
    parser = argparse.ArgumentParser(prog="make_health_declarations.py", description="アプリ登録表から日次ヘルスチェックの宣言の条目を作る")
    parser.add_argument("--apply", action="store_true", help="宣言ファイルへ反映する")
    parser.add_argument("--declarations", help="宣言ファイルのパス(既定は ~/.claude/config/automation-health-check.json)")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    registry_path = registry_path or os.path.join(LAUNCHD_DIR, "apps.json")
    try:
        entries = build_entries(registry.load(registry_path))
    except registry.RegistryBroken as e:
        print(f"生成できません: {e}", file=sys.stderr)
        return 1
    if not args.apply:
        print(json.dumps(entries, ensure_ascii=False, indent=2))
        return 0
    path = declarations_path or args.declarations or os.path.expanduser(DEFAULT_DECLARATIONS)
    try:
        backup = apply(path, entries, now or dt.datetime.now(JST))
    except (DeclarationsUnusable, OSError) as e:
        print(f"反映できません(宣言ファイルは書き換えていません): {e}", file=sys.stderr)
        return 1
    print(f"控え: {backup}")
    for entry in entries:
        print(f"反映: {entry['label']}")
    if not entries:
        print("有効なアプリ×系統がないため、digest の条目は0件です(登録表の publish.enabled・review.dayOfMonth を確かめてください)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
