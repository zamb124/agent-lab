import json
import sys

from linnex import capability


def main() -> None:
    extra = " ".join(sys.argv[1:])
    if extra.strip() == "":
        raise RuntimeError("render markdown is required")
    _ = capability(
        "ui.render",
        slot_id="conversation",
        blocks=[
            {
                "type": "text",
                "block_id": "guest-note",
                "markdown": extra,
            }
        ],
    )
    sys.stdout.write(json.dumps({"text": extra}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
