package main

import (
    "encoding/json"
    "fmt"
    "os"
    "reflect"
    "runtime"
    "strconv"
    stdsync "sync"
)

func descriptor(name string) *os.File {
    fd, err := strconv.Atoi(os.Getenv(name))
    if err != nil { panic(err) }
    return os.NewFile(uintptr(fd), name)
}

var (
    request struct { Args, State map[string]any }
    variables map[string]any
    calls = descriptor("LINNEX_CALL_FD")
    send = json.NewEncoder(calls)
    receive = json.NewDecoder(descriptor("LINNEX_REPLY_FD"))
    rpcLock stdsync.Mutex
)

FLOW_INTERRUPT_DECLARATION

type capabilityInterrupt struct { envelope any }
func (capabilityInterrupt) Error() string { return "capability interrupt" }

func UndeclaredCapabilityMethod(namespace string, method string) error {
    return fmt.Errorf("capability method is not declared in manifest: %s.%s", namespace, method)
}

func Capability(name string, kwargs map[string]any) (any, error) {
    rpcLock.Lock()
    defer rpcLock.Unlock()
    var reply struct {
        Status, Detail string
        Result, Interrupt any
        State map[string]any
    }
    if kwargs == nil { kwargs = map[string]any{} }
    state := request.State
    if name == "debug.line" { state = map[string]any{} }
    if err := send.Encode(map[string]any{"name": name, "kwargs": kwargs, "state": state}); err != nil {
        return nil, err
    }
    if err := receive.Decode(&reply); err != nil { return nil, err }
    if reply.Status == "invalid_arguments" { return nil, fmt.Errorf("%s", reply.Detail) }
    if reply.State != nil {
        clear(request.State)
        for k, v := range reply.State { request.State[k] = v }
    }
    if reply.Status == "interrupt" { return nil, capabilityInterrupt{reply.Interrupt} }
    return reply.Result, nil
}

func finishSDK(body any) {
    frame, err := json.Marshal(body)
    if err != nil { panic(err) }
    rpcLock.Lock()
    defer rpcLock.Unlock()
    if _, err := fmt.Fprintf(calls, "result %s\n", frame); err != nil { panic(err) }
}

type userFrame struct {
    Function string `json:"function"`
    Line int `json:"line"`
}

func userFrames() []userFrame {
    var pcs [72]uintptr
    count := runtime.Callers(2, pcs[:])
    frames := runtime.CallersFrames(pcs[:count])
    stack := []userFrame{}
    for {
        frame, more := frames.Next()
        if frame.File == "user.go" || len(frame.File) >= 8 && frame.File[len(frame.File)-8:] == "/user.go" {
            name := frame.Function
            if len(name)>5 && name[:5]=="main." { name=name[5:] }
            stack = append(stack,userFrame{name,frame.Line})
        }
        if !more { break }
    }
    return stack
}

func failSDK(kind string, cause any, frames []userFrame) {
    failure := map[string]any{"kind":kind,"message":fmt.Sprintf("%.4096v",cause),"exception_type":fmt.Sprintf("%T",cause),"frames":frames}
    finishSDK(map[string]any{"failure":failure})
}

func main() {
    if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil { panic(err) }
    os.Stdout = os.Stderr
    defer func() {
        if cause := recover(); cause != nil {
            failSDK("panic", cause, userFrames())
        }
    }()
    variables, _ = request.State["variables"].(map[string]any)
    if variables == nil { variables = map[string]any{} }
    result, err := ENTRYPOINT(request.Args, request.State)
    body := map[string]any{"state": request.State}
    if interrupt, ok := err.(FlowInterrupt); ok {
        body["status"] = "interrupted"
        body["interrupt"] = map[string]any{"kind": interrupt.Body["kind"], "body": interrupt.Body}
    } else if interrupt, ok := err.(capabilityInterrupt); ok {
        body["status"] = "interrupted"
        body["interrupt"] = interrupt.envelope
    } else if err != nil {
        failSDK("returned_error", err, []userFrame{})
        return
    } else {
        body["status"] = "completed"
        value, ok := result.(map[string]any)
        same := ok && reflect.ValueOf(value).Pointer() == reflect.ValueOf(request.State).Pointer()
        body["state_returned"] = same
        if !same { body["result"] = result }
    }
    finishSDK(body)
}
