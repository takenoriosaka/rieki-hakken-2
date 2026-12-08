"""
「みんなで共有」の同期で、この Mac の検索ワードや新しい編集が消えないことの確認（ネットにはつながない）。
2026-12-01: 古い版のツールが書いた共有（型番だけ・11/27）で、アゴルドの検索ワードと型番6つが消えた不具合の再発防止。
2026-12-08: 型番・除外ワードの欄を無くし、型番は検索ワードに入れる形に。古い版の共有の 型番 は検索ワードの後ろに足し、除外ワードは使わない。

  ./venv/bin/python tests/test_model_share_merge.py      # 成功なら "OK" と出る
"""

import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_match  # noqa: E402
import model_share  # noqa: E402

PHOTO = "56a06e1645_b6117b94.jpg"
EID = "56a06e1645"


class FakeHub:
    def __init__(self, docs: dict):
        self.blobs, self.tree, self.puts = {}, {}, []
        for eid, doc in docs.items():
            self._store(f"models/{eid}.json", (json.dumps(doc, ensure_ascii=False, indent=1) + "\n").encode())
        self._store(f"photos/{PHOTO}", b"x")

    def _store(self, path, data):
        sha = model_share._blob_sha(data)
        self.blobs[sha] = data
        self.tree[path] = sha

    def load_tree(self):
        return self.tree

    def blob(self, sha):
        return self.blobs[sha]

    def put(self, path, data, msg):
        self.puts.append(path)
        self._store(path, data)

    def delete(self, path, msg):
        self.tree.pop(path, None)


def run(local: dict, remote: dict) -> tuple[dict, FakeHub]:
    tmp = tempfile.mkdtemp()
    try:
        model_match.REG_PATH = os.path.join(tmp, "model_registry.json")
        model_match.PHOTO_DIR = os.path.join(tmp, "model_photos")
        os.makedirs(model_match.PHOTO_DIR)
        with open(os.path.join(model_match.PHOTO_DIR, PHOTO), "wb") as f:
            f.write(b"x")
        model_match.save({"version": 1, "entries": [local]})
        conf = {"repo": "test/test", "token": "", "known": [EID], "dirty": [], "trash": [],
                "last_sync": "", "last_error": ""}
        hub = FakeHub({EID: remote})
        model_share._conf = lambda: dict(conf)
        model_share._save_conf = lambda c: conf.update(c)
        model_share._hub = lambda c=None: hub
        model_share.sync()
        return model_match.load()["entries"][0], hub
    finally:
        shutil.rmtree(tmp)


def main() -> int:
    base = {"id": EID, "brand": "タトラス", "name": "アゴルド", "query": "ダウン", "price": 55000}
    local = dict(base, enabled=True, photos=[{"file": PHOTO, "fp": "", "fp_version": ""}],
                 words=["タトラス アゴルド", "MTK19A4148", "MTKE21A4148-D"],
                 created_at="2026-11-27T21:59:31", updated_at="2026-11-30T15:00:00")
    old_remote = dict(base, photos=[PHOTO], numbers=["A4148"],
                      created_at="2026-11-27T21:59:31", updated_at="2026-11-27T21:59:31")

    # 1) 共有のほうが古い → この Mac の内容のまま・共有へ送り直す
    e, hub = run(dict(local), dict(old_remote))
    assert e["words"] == local["words"] and "numbers" not in e, e
    assert e["updated_at"] == local["updated_at"], e
    assert f"models/{EID}.json" in hub.puts, hub.puts

    # 2) 共有のほうが新しく、検索ワードが無い（古い版が型番だけ書いた）→ この Mac の型番以外の検索ワード＋共有の型番
    newer = dict(old_remote, price=60000, updated_at="2026-12-01T10:00:00")
    e, _ = run(dict(local), newer)
    assert e["price"] == 60000 and e["words"] == ["タトラス アゴルド", "A4148"] and "numbers" not in e, e

    # 3) 古い版の共有に 検索ワード・型番・除外ワードが全部ある → 型番は検索ワードの後ろに足し、除外ワードは捨てる
    full = dict(base, photos=[PHOTO], words=["タトラス アゴルド", "TATRAS AGORDO"], numbers=["MTK20A4148", "tatras agordo"],
                exclude=["キッズ"], created_at="2026-11-27T21:59:31", updated_at="2026-12-02T10:00:00")
    e, _ = run(dict(local), full)
    assert e["words"] == ["タトラス アゴルド", "TATRAS AGORDO", "MTK20A4148"], e
    assert "numbers" not in e and "exclude" not in e, e

    # 4) この Mac に古い形（numbers・exclude）で残っていても、読み込むと検索ワードにまとまる
    old_local = dict(base, enabled=True, photos=[{"file": PHOTO, "fp": "", "fp_version": ""}],
                     words=["タトラス アゴルド"], numbers=["MTK19A4148"], exclude=["キッズ"],
                     created_at="2026-11-27T21:59:31", updated_at="2026-12-05T15:00:00")
    e, hub = run(old_local, dict(old_remote))
    assert e["words"] == ["タトラス アゴルド", "MTK19A4148"] and "numbers" not in e and "exclude" not in e, e
    sent = json.loads(hub.blobs[hub.tree[f"models/{EID}.json"]])
    assert sent["words"] == ["タトラス アゴルド", "MTK19A4148"] and "numbers" not in sent and "exclude" not in sent, sent
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
