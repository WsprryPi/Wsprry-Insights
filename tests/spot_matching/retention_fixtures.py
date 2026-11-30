"""Construct current test envelopes from the original immutable software captures."""
import json
from pathlib import Path


def captures():
    data = json.loads(Path(__file__).with_name("captures.json").read_bytes())
    for page in [*data["native"], data["scheduled"], data["native_selector"]]:
        stream = page["stream"]
        boot = stream.pop("producer_boot")
        executor = page["records"][0]["context"]["executor_id"]
        stream.update(policy=2, incarnation=boot, executor_id=executor)
        for record in page["records"]:
            record["process_boot"] = boot
        for name, cursor in page["window"].items():
            page["window"][name] = cursor.replace("01.00000001.", "01.00000002.", 1)
        page["next"] = page["next"].replace("01.00000001.", "01.00000002.", 1)
    return data
