var debugDepth = 64
var debugPoints = map[int]bool{}
var debugLock stdsync.Mutex

func linnexDebugLine(line int, values map[string]any) {
    debugLock.Lock()
    defer debugLock.Unlock()
    if debugDepth == 0 && !debugPoints[line] { return }
    var pcs [64]uintptr
    count := runtime.Callers(2, pcs[:])
    frames := runtime.CallersFrames(pcs[:count])
    stack := []string{}
    for {
        frame, more := frames.Next()
        if len(frame.File) >= 7 && frame.File[len(frame.File)-7:] == "user.go" {
            stack = append(stack, frame.Function)
        }
        if !more { break }
    }
    if len(stack) > debugDepth && !debugPoints[line] { return }
    for name, value := range values {
        switch value.(type) {
        case nil, string, bool, int, int32, int64, uint, uint32, uint64, float32, float64, map[string]any, []any:
        default: values[name] = fmt.Sprintf("<%T>", value)
        }
    }
    result, err := Capability("debug.line", map[string]any{"line":line, "stack":stack, "variables":values})
    if err != nil {
        panic(err)
    }
    plan := result.(map[string]any)
    debugDepth = int(plan["depth"].(float64))
    for _, point := range plan["breakpoints"].([]any) { debugPoints[int(point.(float64))] = true }
}
