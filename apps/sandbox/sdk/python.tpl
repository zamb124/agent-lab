import __future__
import asyncio
import linecache
import traceback
import importlib.util
import inspect
import json
import os
import sys
from collections import deque
from functools import partial
from types import ModuleType


FLOW_INTERRUPT_DECLARATION

class Interrupt(Exception):
    pass


class ExecutionStateView(dict):
    __setattr__ = dict.__setitem__

    def __getattr__(self, name):
        if name not in self:
            raise AttributeError(f"state has no field: {name}")
        return self[name]

    def __delattr__(self, name):
        if name not in self:
            raise AttributeError(f"state has no field: {name}")
        del self[name]


sys.stdout = sys.stderr
calls = os.fdopen(int(os.environ["LINNEX_CALL_FD"]), "w", encoding="utf-8")
replies = os.fdopen(int(os.environ["LINNEX_REPLY_FD"]), encoding="utf-8")
state = ExecutionStateView()


async def capability(name, /, *args, **kwargs):
    return exchange(name, *args, **kwargs)


def exchange(name, /, *args, **kwargs):
    message = {"name": name, "args": args, "kwargs": kwargs, "state": {} if name == "debug.line" else state}
    print(json.dumps(message, ensure_ascii=False, allow_nan=False), file=calls, flush=True)
    reply = json.loads(replies.readline())
    if reply["status"] == "invalid_arguments":
        raise ValueError(reply["detail"])
    if reply["state"] is not None:
        state.clear()
        state.update(reply["state"])
    if reply["status"] == "interrupt":
        raise Interrupt(reply["interrupt"])
    return reply["result"]


async def dispatch(root, methods, method, /, **kwargs):
    return await capability("tools." + method if root == "tools" else methods[method], **kwargs)


def failure(exc, seen, depth=0):
    seen.add(id(exc))
    rows = deque(maxlen=65)
    tb = exc.__traceback__
    while tb:
        module = tb.tb_frame.f_globals
        if module is not globals() and (rows or module.get("__name__") == "user"):
            rows.append(tb)
        tb = tb.tb_next
    frames = []
    for tb in reversed(rows):
        code = tb.tb_frame.f_code
        site = {"function": code.co_name[:128], "line": tb.tb_lineno}
        if tb.tb_frame.f_globals.get("__name__") != "user":
            site["external"] = True
        else:
            location = traceback.extract_tb(tb, limit=1)[0]
            if location.colno is not None and location.end_colno is not None:
                def column(line, offset):
                    prefix = linecache.getline(code.co_filename, line).encode("utf-8")[:offset]
                    return len(prefix.decode("utf-8").encode("utf-16-le")) // 2 + 1
                site["column"] = column(tb.tb_lineno, location.colno)
                site["end"] = [location.end_lineno, column(location.end_lineno, location.end_colno)]
        frames.append(site)
    try:
        message = str(exc)[:4096]
    except Exception:
        message = type(exc).__name__
    report = {"message": message, "exception_type": type(exc).__name__, "kind": "exception", "frames": frames}
    related = exc.__cause__
    if related is None and not exc.__suppress_context__:
        related = exc.__context__
    causes = exc.exceptions if isinstance(exc, BaseExceptionGroup) else ([related] if related is not None else [])
    report["causes"] = []
    for child in causes:
        if depth == 4 or len(seen) >= 9 or id(child) in seen:
            report["truncated"] = True
            break
        report["causes"].append(failure(child, seen, depth + 1))
    return report


async def main():
    spec = importlib.util.spec_from_file_location("user", "user.py")
    user = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = user
    user.FlowInterrupt = FlowInterrupt
    user.capability = capability
    for name, methods in SDK.items():
        module = ModuleType(name)
        for method, target in methods.items():
            setattr(module, method, partial(capability, target))
        module.call = partial(dispatch, name, methods)
        setattr(user, name, module)
        if name not in sys.stdlib_module_names:
            sys.modules[name] = module
    code = compile(spec.loader.get_source(spec.name), spec.origin, "exec", flags=__future__.annotations.compiler_flag)
    print("ready", file=calls, flush=True)
    request = json.loads(sys.stdin.readline())
    state.update(request["state"])
    user.variables = state.get("variables", {})
    exec(code, user.__dict__)
FLOW_DEBUG
    result = getattr(user, ENTRYPOINT)(request["args"], state)
    if inspect.isawaitable(result):
        result = await result
    return {"status": "completed", "state_returned": result is state, "result": None if result is state else result}


try:
    response = asyncio.run(main())
except FlowInterrupt as exc:
    response = {"status": "interrupted", "interrupt": {"kind": exc.body.get("kind", "user_message"), "body": exc.body}}
except Interrupt as exc:
    response = {"status": "interrupted", "interrupt": exc.args[0]}
except Exception as exc:
    response = {"failure": failure(exc, set())}
print("result", json.dumps({**response, "state": state}, ensure_ascii=False, allow_nan=False), file=calls, flush=True)
