"""監視スレッドに載せる本文(件名と4要素)の組み立て。書式の正は specs/failure-notification/appendix.md「本文」。"""


def build_message(failure):
    return failure["app"]
