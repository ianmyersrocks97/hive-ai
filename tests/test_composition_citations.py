"""Regression from a real model citing a styles procedure for a page action."""
import jsonschema
import pytest

from hive import compositions as C


def test_schema_rejects_cross_action_memory_citation():
    payload = {"allowed_actions": ["page", "styles"], "step_index": 0,
               "retrieved_procedures": [{"ref": "verified-styles", "actions": ["styles", "package"]}],
               "research_sources": ["index.html"]}
    schema = C.reply_schema("proposer", payload)
    jsonschema.Draft202012Validator.check_schema(schema)
    invalid = {"action": "page", "reason": "Audit page", "procedure_ref": "verified-styles"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(invalid, schema)
    with pytest.raises(ValueError):
        C.validate_reply("proposer", payload, invalid)
    for good in [dict(invalid, procedure_ref=None), dict(invalid, action="styles"),
                 {"research": "index.html", "question": "Which local files are referenced?"}]:
        jsonschema.validate(good, schema)
        C.validate_reply("proposer", payload, good)
