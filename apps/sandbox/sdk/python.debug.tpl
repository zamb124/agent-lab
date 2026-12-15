def _snapshot(value, depth=0):
    if type(value) in (int, float, bool, type(None)):
        return value
    if type(value) is str:
        return value[:256]
    if depth < 3:
        if type(value) in (dict, ExecutionStateView):
            from itertools import islice
            return {k: _snapshot(v, depth + 1) for k, v in islice(value.items(), 12) if type(k) is str}
        if type(value) in (list, tuple):
            return [_snapshot(v, depth + 1) for v in value[:8]]
    return "<" + type(value).__name__ + ">"


plan = {"depth": 64, "breakpoints": []}


def _trace(frame, event, arg):
    nonlocal plan
    if frame.f_globals is not user.__dict__:
        return None
    if event == "line" and (plan["depth"] or frame.f_lineno in plan["breakpoints"]):
        stack = []
        cursor = frame
        while cursor and len(stack) < 64:
            if cursor.f_globals is user.__dict__:
                stack.append(cursor.f_code.co_name)
            cursor = cursor.f_back
        if len(stack) <= plan["depth"] or frame.f_lineno in plan["breakpoints"]:
            plan = exchange("debug.line", line=frame.f_lineno, stack=stack, variables=_snapshot(frame.f_locals))
    return _trace


sys.settrace(_trace)
