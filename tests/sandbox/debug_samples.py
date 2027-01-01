"""Common step, breakpoint and live variable scenarios for all code editors."""

from tests.timing.measure import append_jsonl, timing_directory, timing_enabled

FIRST_START_SECONDS = 60
REPEAT_START_SECONDS = 15


def fresh_source(language: str, source: str, marker: str) -> str:
    """Force a new artifact without shifting the lines under test."""
    comment = "#" if language == "python" else "//"
    return f"{source}\n{comment} {marker}\n"


def record_latency(language: str, **seconds: float) -> None:
    if timing_enabled():
        milliseconds = {name: round(value * 1000, 3) for name, value in seconds.items()}
        append_jsonl(timing_directory() / "editor" / f"{language}.jsonl", milliseconds)


PAGED_SOURCE = (
    "def run(args, state):\n"
    "    rows = ['x' * 230 + str(i) for i in range(210)]\n"
    "    rows[155] = {'secret': 'never-transmit', 'active': False}\n"
    "    return len(rows)\n"
)

DEBUG_SOURCES = {
    "python": (
        "async def run(args, state):\n    total = 20\n    total += 1\n"
        "    for index in range(300):\n        total += 0\n    return total * 2"
    ),
    "javascript": "async function run(args,state){\nlet total=20;\ntotal++;\nreturn total * 2;\n}",
    "typescript": "async function run(args:any,state:any){\nlet total:number=20;\ntotal++;\nreturn total * 2;\n}",
    "go": "func run(args, state map[string]any) (any,error) {\ntotal:=20\ntotal++\nreturn total * 2,nil\n}",
    "csharp": (
        "using System.Collections.Generic;\nusing System.Threading.Tasks;\n"
        "Task<object?> run(Dictionary<string,object?> args, Dictionary<string,object?> state){\n"
        "var total=20;\ntotal++;\nreturn Task.FromResult<object?>(total * 2);\n}"
    ),
}


# Exact positions in the submitted text. Include a leading blank line and a non-BMP character.
EXCEPTION_SOURCES = {
    "python": (
        "\nasync def run(args, state):\n    return inner()\n\ndef inner():\n    label = '😀'; return 12 / 0\n",
        [6, 3],
    ),
    "javascript": (
        "\nasync function run(args, state) {\n    return inner();\n}\nfunction inner() {\n"
        "    const label = '😀'; throw new Error('division');\n}\n", [6, 3],
    ),
    "typescript": (
        "\nasync function run(args:any, state:any) {\n    return inner();\n}\nfunction inner():never {\n"
        "    const label:string = '😀'; throw new Error('division');\n}\n", [6, 3],
    ),
    "go": (
        "\nfunc run(args, state map[string]any) (any,error) {\n    return inner(),nil\n}\n"
        "func inner() int {\n    panic(\"division\")\n}\n", [6, 3],
    ),
    "csharp": (
        "\nusing System;\nusing System.Collections.Generic;\nusing System.Threading.Tasks;\n"
        "async Task<object?> run(Dictionary<string,object?> args, Dictionary<string,object?> state){\n"
        "    await Task.Yield();\n    return inner();\n}\nint inner(){\n"
        "    throw new Exception(\"division\");\n}\n", [10, 7],
    ),
}
