import ast
import os
import re
import unittest

from tests.failure_notification import LAUNCHD_DIR

PACKAGE_DIR = os.path.join(LAUNCHD_DIR, "failure_notification")
FORBIDDEN_MODULES = ("subprocess", "urllib", "http", "socket")
# コマンドとしての claude(単独・空白区切りの先頭・パスの末尾)。設定フォルダ名の .claude には当たらない
CLAUDE_COMMAND = re.compile(r"^(?:.*/)?claude(?:\s.*)?$")


def sources():
    names = sorted(name for name in os.listdir(PACKAGE_DIR) if name.endswith(".py"))
    for name in names:
        with open(os.path.join(PACKAGE_DIR, name), encoding="utf-8") as f:
            yield name, ast.parse(f.read(), filename=name)


def imported_modules(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module


def string_arguments(call):
    for arg in list(call.args) + [keyword.value for keyword in call.keywords]:
        for node in ast.walk(arg):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node.value


class 失敗通知はClaudeと外部通信を呼ばない(unittest.TestCase):
    """通知の判定と本文の組み立ては決まった書式で足り、Claude を呼ぶとトークンを使ううえ失敗の経路が増える。
    あとの変更で外部通信や claude の起動が紛れ込んだら、ソースの構造で気づけるようにする。"""

    def test_パッケージに検査するソースがある(self):
        """検査対象が空のまま通ってしまわないための前提の確認。"""
        self.assertIn("__init__.py", [name for name, _ in sources()])

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#非機能要件-2
    def test_外部通信とプロセス起動のモジュールをimportしない(self):
        """否定確認: message.py に import subprocess を足すと落ちる。import の取り出しを0件にしても落ちる。"""
        found = []
        for name, tree in sources():
            for module in imported_modules(tree):
                found.append(module)
                with self.subTest(file=name, module=module):
                    self.assertNotIn(module.split(".")[0], FORBIDDEN_MODULES)
        # 取り出しが壊れて0件のまま緑にならないよう、実際に使っている import が見つかることを確かめる
        self.assertIn("json", found)

    # 仕様: apps/digest-platform/specs/failure-notification/requirements.md#非機能要件-2
    def test_claudeを引数に渡す呼び出しが無い(self):
        """設定ファイルのフォルダ名 .claude は対象外。否定確認: writer.py に os.execvp("claude", ["claude", "-p"]) を足すと落ちる。
        引数の文字列の取り出しを0件にしても落ちる。"""
        found = []
        for name, tree in sources():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                for value in string_arguments(node):
                    found.append(value)
                    with self.subTest(file=name, line=node.lineno, value=value):
                        self.assertIsNone(CLAUDE_COMMAND.match(value))
        # 取り出しが壊れて0件のまま緑にならないことと、設定フォルダ名 .claude を対象外にしていることを固定する
        self.assertIn(".claude", found)


if __name__ == "__main__":
    unittest.main()
