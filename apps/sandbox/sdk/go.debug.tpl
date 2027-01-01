var debugDepth = 64
var debugPoints = map[int]bool{}
var debugLock stdsync.Mutex

func debugValue(v reflect.Value, depth int, remaining *int) []any {
    if !v.IsValid() { return []any{"nil", nil} }
    name := v.Type().String()
    *remaining--
    switch v.Kind() {
    case reflect.Interface, reflect.Pointer, reflect.Map, reflect.Slice:
        if v.IsNil() { return []any{name, nil} }
    }
    switch v.Kind() {
    case reflect.Interface:
        return debugValue(v.Elem(), depth, remaining)
    case reflect.Pointer:
        if depth >= FLOW_DEBUG_DEPTH { return []any{name, nil, "partial"} }
        return debugValue(v.Elem(), depth+1, remaining)
    case reflect.String:
        text := v.String()
        if len(text) > FLOW_DEBUG_TEXT {
            count := 0
            for offset := range text {
                if count == FLOW_DEBUG_TEXT { return []any{name, text[:offset], "partial", len(text)} }
                count++
            }
        }
        return []any{name, text}
    case reflect.Bool:
        return []any{name, v.Bool()}
    case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64:
        n := v.Int()
        if n > 9007199254740991 || n < -9007199254740991 { return []any{name, strconv.FormatInt(n,10), "numeric"} }
        return []any{name, n}
    case reflect.Uint, reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
        n := v.Uint()
        if n > 9007199254740991 { return []any{name, strconv.FormatUint(n,10), "numeric"} }
        return []any{name, n}
    case reflect.Float32, reflect.Float64:
        n := v.Float()
        if n != n || n > 1.7976931348623157e308 || n < -1.7976931348623157e308 {
            return []any{name, strconv.FormatFloat(n,'g',-1,64), "numeric"}
        }
        return []any{name, n}
    }
    var data any
    var total, saved int
    switch v.Kind() {
    case reflect.Array, reflect.Slice:
        items := []any{}
        total = v.Len()
        for i := 0; depth < FLOW_DEBUG_DEPTH && *remaining > 0 && i < total && i < FLOW_DEBUG_WIDTH; i++ {
            items = append(items,debugValue(v.Index(i),depth+1,remaining))
        }
        data, saved = items, len(items)
    case reflect.Map:
        fields := map[string]any{}
        total = v.Len()
        it := v.MapRange()
        for i := 0; depth < FLOW_DEBUG_DEPTH && *remaining > 0 && i < FLOW_DEBUG_WIDTH && it.Next(); i++ {
            k := it.Key()
            if k.Kind() == reflect.String && k.Len() <= FLOW_DEBUG_KEY {
                fields[k.String()] = debugValue(it.Value(),depth+1,remaining)
            }
        }
        data, saved = fields, len(fields)
    case reflect.Struct:
        fields := map[string]any{}
        total = v.NumField()
        for i := 0; depth < FLOW_DEBUG_DEPTH && *remaining > 0 && i < total && i < FLOW_DEBUG_WIDTH; i++ {
            field := v.Type().Field(i)
            if field.IsExported() { fields[field.Name] = debugValue(v.Field(i),depth+1,remaining) }
        }
        data, saved = fields, len(fields)
    default:
        return []any{name,nil,"unavailable"}
    }
    status := "value"
    if saved < total {status = "partial"}
    return []any{name,data,status,total}
}

func linnexDebugLine(line int, values map[string]any, pending ...string) {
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
    remaining := FLOW_DEBUG_NODES
    for name, value := range values { values[name] = debugValue(reflect.ValueOf(value), 0, &remaining) }
    for _, name := range pending { values[name] = []any{"",nil,"unassigned"} }
    result, err := Capability("debug.line", map[string]any{"line":line, "stack":stack, "variables":values})
    if err != nil {
        panic(err)
    }
    plan := result.(map[string]any)
    debugDepth = int(plan["depth"].(float64))
    for _, point := range plan["breakpoints"].([]any) { debugPoints[int(point.(float64))] = true }
}
