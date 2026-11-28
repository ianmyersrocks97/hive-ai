"""Operator-authored route for a derived-environment contract (image.asset-match 2.0.0): needs an existing staged-image record, builds nothing."""
import pytest

from hive import discovery as D
from hive.operator_runtime import Refused
from hive.storage import Store

from test_discovery import env  # noqa: F401

BODY = "import json\ndef run(env):\n    return json.dumps({})\n"
ENV = {"base": {"digest": "sha256:07d4824036af339fa1b6ef769cc99d9c10a141769538b52b3b597c84f7a7b535", "reference": "python:3.11-slim"},
       "id": "sha256:" + "a" * 64, "image_tar_sha256": "b" * 64, "lock_sha256": "c" * 64, "packages": ["PIL"], "tar_name": "x.tar",
       "vendored_tree_sha256": "d" * 64, "wheelhouse_manifest_sha256": "e" * 64}


@pytest.fixture(autouse=True)
def private(env, monkeypatch):
    monkeypatch.setattr(D, "PRIVATE", env[2])


def test_derived_contract_needs_environment_and_freezes_it(env):
    s = Store(env[0])
    try:
        with pytest.raises(Refused, match="staged environment"):
            D.open_authored(s, "image.asset-match", "ian", BODY)
        rec = D.open_authored(s, "image.asset-match", "ian", BODY, ENV)
        assert rec["frozen"]["environment"] == ENV and rec["frozen"]["proposer"]["model"] == "operator-authored"
        assert rec["frozen"]["budget"]["calls"] == 0
    finally:
        s.close()


def test_pinned_contract_still_refuses_an_environment(env):
    s = Store(env[0])
    try:
        with pytest.raises(Refused, match="staged environment"):
            D.open_authored(s, "inventory-diff", "ian", BODY, ENV)
    finally:
        s.close()
