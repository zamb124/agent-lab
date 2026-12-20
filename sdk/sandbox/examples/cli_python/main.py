import json
import sys

from linnex import capability, complete


def main() -> None:
    extra = " ".join(sys.argv[1:])
    if extra.strip() == "":
        raise RuntimeError("prompt text is required")
    llm_text = complete(extra)
    summary_payload = capability("text.summarize", text=extra)
    if not isinstance(summary_payload, dict):
        raise RuntimeError("text.summarize result must be an object")
    summary = summary_payload.get("summary")
    if not isinstance(summary, str) or summary.strip() == "":
        raise RuntimeError("text.summarize summary required")
    sys.stdout.write(
        json.dumps(
            {"text": extra, "llm": llm_text, "summary": summary},
            ensure_ascii=False,
        )
    )
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
