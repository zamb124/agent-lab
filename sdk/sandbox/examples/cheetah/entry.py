"""Run Cheetah's LangGraph in an isolated CLI with the Linnex platform transports."""

import json
import sys


def main() -> None:
    sys.path.insert(0, "vendor")
    from agent.graph import app

    state = app.invoke({"question": sys.argv[1], "retry_count": 0})
    if state["validation"]["status"] != "VALID" or not state["raw_articles"]:
        raise RuntimeError("Cheetah could not verify the answer against Wikipedia")
    print(json.dumps({"text": state["answer"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
