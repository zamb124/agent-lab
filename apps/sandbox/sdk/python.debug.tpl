from itertools import islice
from math import isfinite
from types import GetSetDescriptorType

def _locals(frame):
    remaining = FLOW_DEBUG_NODES

    def snapshot(value, depth=0):
        nonlocal remaining
        remaining -= 1
        cls = type(value)
        name = type.__getattribute__(cls, "__name__")
        if cls is int and value.bit_length() > 53:
            return [name, str(value), "numeric"] if value.bit_length() < 1500 else [name, None, "unavailable"]
        if cls is float and not isfinite(value):
            return [name, str(value), "numeric"]
        if cls is int or cls is bool or cls is float or value is None:
            return [name, value]
        if cls is str:
            return [name, value[:FLOW_DEBUG_TEXT], "partial" if len(value) > FLOW_DEBUG_TEXT else "value", len(value)]
        if cls is dict or cls is ExecutionStateView:
            fields = value
        elif cls is list or cls is tuple or cls is set or cls is frozenset:
            items = []
            if depth < FLOW_DEBUG_DEPTH:
                for v in islice(value, FLOW_DEBUG_WIDTH):
                    if remaining <= 0:
                        break
                    items.append(snapshot(v, depth + 1))
            return [name, items, "partial" if len(items) < len(value) else "value", len(value)]
        else:
            # Read only actual instance storage. No properties, repr or user hooks.
            descriptor = inspect.getattr_static(cls, "__dict__", None)
            if type(descriptor) is not GetSetDescriptorType or type(cls) is not type:
                return [name, None, "unavailable"]
            fields = descriptor.__get__(value, cls)
            if type(fields) is not dict:
                return [name, None, "unavailable"]
        data = {}
        if depth < FLOW_DEBUG_DEPTH:
            for k, v in islice(fields.items(), FLOW_DEBUG_WIDTH):
                if remaining <= 0:
                    break
                if type(k) is str and len(k) <= FLOW_DEBUG_KEY:
                    data[k] = snapshot(v, depth + 1)
        return [name, data, "partial" if len(data) < len(fields) else "value", len(fields)]

    local = frame.f_locals
    names = dict.fromkeys((*local, *frame.f_code.co_varnames, *frame.f_code.co_cellvars))
    return {key: snapshot(local[key]) if key in local else ["", None, "unassigned"]
            for key in islice(names, FLOW_DEBUG_ROOTS)}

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
            plan = exchange("debug.line", line=frame.f_lineno, stack=stack, variables=_locals(frame))
    return _trace


sys.settrace(_trace)
