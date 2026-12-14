import json
import sys

from linnex import capability, complete


def main() -> None:
    prompt = " ".join(sys.argv[1:])
    if prompt.strip() == "":
        raise RuntimeError("prompt text is required")
    content = complete(prompt)
    summary_payload = capability("text.summarize", text=content)
    if not isinstance(summary_payload, dict):
        raise RuntimeError("text.summarize result must be an object")
    summary = summary_payload.get("summary")
    if not isinstance(summary, str) or summary.strip() == "":
        raise RuntimeError("text.summarize summary required")
    sys.stdout.write(
        json.dumps({"text": content, "summary": summary}, ensure_ascii=False)
    )
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
