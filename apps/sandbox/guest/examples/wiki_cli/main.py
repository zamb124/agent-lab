import json
import sys
import urllib.parse

from linnex import capability, complete


def _wikipedia_snippet(query: str) -> str:
    encoded = urllib.parse.quote(query)
    wiki_url = (
        "https://en.wikipedia.org/w/api.php"
        f"?action=opensearch&search={encoded}&limit=3&namespace=0&format=json"
    )
    http_result = capability(
        "http.request",
        method="GET",
        url=wiki_url,
        headers={"User-Agent": "LinnexCodeAgent/1.0 (code_agent)"},
        timeout_seconds=30,
    )
    if not isinstance(http_result, dict):
        raise RuntimeError("http.request result must be an object")
    status_code = http_result.get("status_code")
    if status_code != 200:
        raise RuntimeError(f"wikipedia HTTP {status_code}")
    body_text = http_result.get("body_text")
    if not isinstance(body_text, str) or body_text.strip() == "":
        raise RuntimeError("wikipedia body_text required")
    return body_text


def main() -> None:
    question = " ".join(sys.argv[1:])
    if question.strip() == "":
        raise RuntimeError("question text is required")
    search_query = complete(
        "Return a short Wikipedia search query for this question. "
        f"Query only, no quotes.\n{question}"
    )
    wiki = _wikipedia_snippet(search_query.strip())
    answer = complete(
        "Answer the user using the Wikipedia opensearch JSON. "
        f"Question: {question}\nWikipedia: {wiki[:4000]}"
    )
    summary_payload = capability("text.summarize", text=answer)
    if not isinstance(summary_payload, dict):
        raise RuntimeError("text.summarize result must be an object")
    summary = summary_payload.get("summary")
    if not isinstance(summary, str) or summary.strip() == "":
        raise RuntimeError("text.summarize summary required")
    sys.stdout.write(
        json.dumps(
            {
                "text": answer,
                "search_query": search_query,
                "summary": summary,
            },
            ensure_ascii=False,
        )
    )
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
