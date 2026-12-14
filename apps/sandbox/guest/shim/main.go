// PID1 shim для guest code_agent. Статический бинарь без зависимостей.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

var (
	a2aInvocation     sync.Mutex
	listenMu          sync.Mutex
	listenProc        *exec.Cmd
	listenDone        chan struct{}
	listenFingerprint string
)

func logEvent(payload map[string]any) {
	raw, err := json.Marshal(payload)
	if err != nil {
		return
	}
	os.Stdout.Write(raw)
	os.Stdout.Write([]byte("\n"))
}

func argvFromContext(ctx map[string]any) ([]string, error) {
	raw, ok := ctx["invoke_argv"]
	if !ok {
		return nil, errors.New("invoke_argv is required")
	}
	items, ok := raw.([]any)
	if !ok || len(items) == 0 {
		return nil, errors.New("invoke_argv is required")
	}
	argv := make([]string, 0, len(items)+1)
	for _, item := range items {
		text, ok := item.(string)
		if !ok || strings.TrimSpace(text) == "" {
			return nil, errors.New("invoke_argv items must be non-empty strings")
		}
		argv = append(argv, text)
	}
	return argv, nil
}

func envFromContext(ctx map[string]any) ([]string, error) {
	overlayRaw, ok := ctx["env"]
	if !ok {
		return nil, errors.New("context.env is required")
	}
	overlay, ok := overlayRaw.(map[string]any)
	if !ok {
		return nil, errors.New("context.env is required")
	}
	merged := map[string]string{}
	for _, entry := range os.Environ() {
		key, value, found := strings.Cut(entry, "=")
		if found {
			merged[key] = value
		}
	}
	for key, valueRaw := range overlay {
		if strings.TrimSpace(key) == "" {
			return nil, errors.New("context.env keys must be non-empty strings")
		}
		value, ok := valueRaw.(string)
		if !ok {
			return nil, fmt.Errorf("context.env[%s] must be a string", key)
		}
		merged[key] = value
	}
	if port, ok := listenPortOf(ctx); ok {
		merged["GUEST_LISTEN_PORT"] = strconv.Itoa(port)
	}
	env := make([]string, 0, len(merged))
	for key, value := range merged {
		env = append(env, key+"="+value)
	}
	return env, nil
}

func listenPortOf(ctx map[string]any) (int, bool) {
	raw, ok := ctx["invoke_listen_port"]
	if !ok || raw == nil {
		return 0, false
	}
	value, ok := raw.(float64)
	if !ok {
		return 0, false
	}
	port := int(value)
	if port < 1 || port > 65535 || float64(port) != value {
		return 0, false
	}
	return port, true
}

func fingerprintForListen(ctx map[string]any) (string, error) {
	argv, err := argvFromContext(ctx)
	if err != nil {
		return "", err
	}
	var port any
	if value, ok := ctx["invoke_listen_port"]; ok {
		port = value
	}
	overlayRaw, ok := ctx["env"]
	if !ok {
		return "", errors.New("context.env is required")
	}
	overlay, ok := overlayRaw.(map[string]any)
	if !ok {
		return "", errors.New("context.env is required")
	}
	pairs := make([][2]string, 0, len(overlay))
	for key, valueRaw := range overlay {
		pairs = append(pairs, [2]string{key, fmt.Sprintf("%v", valueRaw)})
	}
	sort.Slice(pairs, func(i, j int) bool {
		if pairs[i][0] != pairs[j][0] {
			return pairs[i][0] < pairs[j][0]
		}
		return pairs[i][1] < pairs[j][1]
	})
	envItems := make([]any, 0, len(pairs))
	for _, pair := range pairs {
		envItems = append(envItems, []string{pair[0], pair[1]})
	}
	argvItems := make([]any, 0, len(argv))
	for _, item := range argv {
		argvItems = append(argvItems, item)
	}
	raw, err := json.Marshal(map[string]any{"argv": argvItems, "port": port, "env": envItems})
	if err != nil {
		return "", err
	}
	return string(raw), nil
}

func waitListenPort(port int, done chan struct{}, exitCode *int) error {
	deadline := time.Now().Add(30 * time.Second)
	for time.Now().Before(deadline) {
		select {
		case <-done:
			return fmt.Errorf("a2a listen process exited %d", *exitCode)
		default:
		}
		conn, err := net.DialTimeout("tcp", net.JoinHostPort("127.0.0.1", strconv.Itoa(port)), 200*time.Millisecond)
		if err == nil {
			_ = conn.Close()
			return nil
		}
		time.Sleep(100 * time.Millisecond)
	}
	return fmt.Errorf("a2a listen port %d did not open", port)
}

func channelClosed(done chan struct{}) bool {
	if done == nil {
		return true
	}
	select {
	case <-done:
		return true
	default:
		return false
	}
}

func stopListen() {
	listenMu.Lock()
	proc := listenProc
	done := listenDone
	listenProc = nil
	listenDone = nil
	listenFingerprint = ""
	listenMu.Unlock()
	if proc == nil || proc.Process == nil || channelClosed(done) {
		return
	}
	_ = proc.Process.Signal(syscall.SIGTERM)
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		_ = proc.Process.Kill()
		<-done
	}
}

func listenAlive() bool {
	listenMu.Lock()
	proc := listenProc
	done := listenDone
	listenMu.Unlock()
	return proc != nil && !channelClosed(done)
}

func startA2aListen(ctx map[string]any) error {
	port, ok := listenPortOf(ctx)
	if !ok {
		return errors.New("invoke_listen_port is required for a2a invoke")
	}
	argv, err := argvFromContext(ctx)
	if err != nil {
		return err
	}
	childEnv, err := envFromContext(ctx)
	if err != nil {
		return err
	}
	fingerprint, err := fingerprintForListen(ctx)
	if err != nil {
		return err
	}
	stopListen()
	proc := exec.Command(argv[0], argv[1:]...)
	proc.Env = childEnv
	proc.Stdout = os.Stdout
	proc.Stderr = os.Stdout
	if err := proc.Start(); err != nil {
		return fmt.Errorf("a2a listen process failed to start: %v", err)
	}
	done := make(chan struct{})
	exitCode := new(int)
	*exitCode = 0
	go func() {
		waitErr := proc.Wait()
		*exitCode = 0
		var exitErr *exec.ExitError
		if errors.As(waitErr, &exitErr) {
			*exitCode = exitErr.ExitCode()
		}
		close(done)
	}()
	listenMu.Lock()
	listenProc = proc
	listenDone = done
	listenFingerprint = fingerprint
	listenMu.Unlock()
	return waitListenPort(port, done, exitCode)
}

func maybeRefreshA2aListen(ctx map[string]any) error {
	fingerprint, err := fingerprintForListen(ctx)
	if err != nil {
		return err
	}
	listenMu.Lock()
	current := listenFingerprint
	listenMu.Unlock()
	if listenAlive() && current == fingerprint {
		return nil
	}
	return startA2aListen(ctx)
}

const maxOutputBytes = 1 << 20

type boundedOutput struct {
	buf      bytes.Buffer
	exceeded bool
	cancel   context.CancelFunc
}

func (b *boundedOutput) Write(p []byte) (int, error) {
	if len(p) > maxOutputBytes-b.buf.Len() {
		b.exceeded = true
		b.cancel()
		return 0, errors.New("guest output limit exceeded")
	}
	return b.buf.Write(p)
}

func invokeCli(parent context.Context, ctx map[string]any, text string, metadata map[string]any) (map[string]any, error) {
	return invokeProgram(parent, ctx, text, metadata, nil, nil)
}

func invokeProgram(parent context.Context, ctx map[string]any, text string, metadata map[string]any, structured []byte, channel *taskChannel) (map[string]any, error) {
	argv, err := argvFromContext(ctx)
	if err != nil {
		return nil, err
	}
	childEnv, err := envFromContext(ctx)
	if err != nil {
		return nil, err
	}
	var input io.Reader
	switch ctx["input"] {
	case "argv_text":
		argv = append(argv, text)
		if metadata != nil {
			raw, err := json.Marshal(metadata)
			if err != nil {
				return nil, err
			}
			childEnv = append(childEnv, "PLATFORM_A2A_METADATA="+string(raw))
		}
	case "stdin_json":
		raw := structured
		if raw == nil {
			raw, err = json.Marshal(map[string]any{"args": map[string]string{"text": text}, "state": map[string]any{}, "metadata": metadata})
		}
		if err != nil {
			return nil, err
		}
		input = bytes.NewReader(raw)
	default:
		return nil, errors.New("CLI input must be argv_text or stdin_json")
	}
	if ctx["output"] != "text" && ctx["output"] != "json" {
		return nil, errors.New("CLI output must be text or json")
	}
	raw, err := commandOutput(parent, argv, childEnv, "", input, channel)
	if err != nil {
		return nil, err
	}
	if ctx["output"] == "text" {
		return map[string]any{"text": string(raw)}, nil
	}
	var parsed map[string]any
	if _, err := readFrame(bytes.NewReader(raw), &parsed); err != nil || parsed == nil {
		return nil, errors.New("guest CLI must return one JSON object")
	}
	return parsed, nil
}

func commandOutput(parent context.Context, argv, childEnv []string, dir string, input io.Reader, channel *taskChannel) ([]byte, error) {
	deadline, cancel := context.WithTimeout(parent, 120*time.Second)
	defer cancel()
	proc := exec.CommandContext(deadline, argv[0], argv[1:]...)
	proc.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	proc.Cancel = func() error {
		err := syscall.Kill(-proc.Process.Pid, syscall.SIGKILL)
		if errors.Is(err, syscall.ESRCH) {
			return os.ErrProcessDone
		}
		return err
	}
	proc.WaitDelay = time.Second
	proc.Env = childEnv
	proc.Dir = dir
	proc.Stdin = input
	stdoutBuf, stderrBuf := boundedOutput{cancel: cancel}, boundedOutput{cancel: cancel}
	proc.Stdout = &stdoutBuf
	proc.Stderr = &stderrBuf
	var runErr error
	if channel != nil {
		runErr = channel.run(proc, cancel)
	} else {
		runErr = proc.Run()
	}
	if stdoutBuf.exceeded || stderrBuf.exceeded {
		return nil, errors.New("guest output limit exceeded")
	}
	if deadline.Err() != nil {
		return nil, deadline.Err()
	}
	stdout, stderr := stdoutBuf.buf.String(), stderrBuf.buf.String()
	if runErr != nil {
		exitCode := 1
		var exitErr *exec.ExitError
		if errors.As(runErr, &exitErr) {
			exitCode = exitErr.ExitCode()
		} else {
			return nil, fmt.Errorf("guest cli failed to start: %v", runErr)
		}
		detail := strings.TrimSpace(stderr)
		if detail == "" {
			detail = strings.TrimSpace(stdout)
		}
		return nil, fmt.Errorf("guest cli exited %d: %s", exitCode, detail)
	}
	return stdoutBuf.buf.Bytes(), nil
}

func invokeA2a(parent context.Context, ctx map[string]any, text string, metadata map[string]any) (map[string]any, error) {
	port, ok := listenPortOf(ctx)
	if !ok {
		return nil, errors.New("invoke_listen_port is required for a2a invoke")
	}
	if !a2aInvocation.TryLock() {
		return nil, errors.New("a2a session is busy")
	}
	defer a2aInvocation.Unlock()
	if err := maybeRefreshA2aListen(ctx); err != nil {
		return nil, err
	}
	body := map[string]any{"text": text}
	if metadata != nil {
		body["metadata"] = metadata
	}
	payload, err := json.Marshal(body)
	if err != nil {
		return nil, err
	}
	url := fmt.Sprintf("http://127.0.0.1:%d/invoke", port)
	client := &http.Client{Timeout: 120 * time.Second}
	request, err := http.NewRequestWithContext(parent, http.MethodPost, url, bytes.NewReader(payload))
	if err != nil {
		return nil, err
	}
	request.Header.Set("Content-Type", "application/json")
	response, err := client.Do(request)
	if err != nil {
		return nil, fmt.Errorf("a2a listen unreachable: %v", err)
	}
	defer response.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(response.Body, maxOutputBytes+1))
	if len(raw) > maxOutputBytes {
		return nil, errors.New("guest output limit exceeded")
	}
	if err != nil {
		return nil, fmt.Errorf("a2a listen unreachable: %v", err)
	}
	if response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("a2a listen HTTP %d", response.StatusCode)
	}
	var parsed map[string]any
	if _, err := readFrame(bytes.NewReader(raw), &parsed); err != nil || parsed == nil {
		return nil, errors.New("a2a listen must return a JSON object")
	}
	return parsed, nil
}

func writeJSON(w http.ResponseWriter, status int, payload map[string]any) {
	raw, err := json.Marshal(payload)
	if err != nil {
		raw = []byte(`{"error":"marshal"}`)
		status = http.StatusInternalServerError
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Content-Length", strconv.Itoa(len(raw)))
	w.WriteHeader(status)
	_, _ = w.Write(raw)
}

func readJSONBody(r *http.Request) (map[string]any, error) {
	if r.ContentLength < 0 {
		return nil, errors.New("Content-Length required")
	}
	if r.ContentLength > 64<<20 {
		return nil, errors.New("request body limit exceeded")
	}
	raw, err := io.ReadAll(io.LimitReader(r.Body, 64<<20))
	if err != nil {
		return nil, err
	}
	var parsed map[string]any
	if err := json.Unmarshal(raw, &parsed); err != nil {
		return nil, errors.New("JSON object required")
	}
	if parsed == nil {
		return nil, errors.New("JSON object required")
	}
	return parsed, nil
}

func logBase(ctx map[string]any) map[string]any {
	return map[string]any{
		"request_id":       ctx["request_id"],
		"trace_id":         ctx["trace_id"],
		"session_agent":    ctx["session_id"],
		"session_id":       ctx["session_id"],
		"task.id":          ctx["task_id"],
		"task_id":          ctx["task_id"],
		"context_id":       ctx["context_id"],
		"flow.id":          ctx["flow_id"],
		"sandbox_guest.id": ctx["sandbox_guest_id"],
		"guest_lease.id":   ctx["guest_lease_id"],
	}
}

func handleInvoke(w http.ResponseWriter, r *http.Request) {
	body, err := readJSONBody(r)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]any{"error": err.Error()})
		return
	}
	ctx, ok := body["context"].(map[string]any)
	if !ok {
		writeJSON(w, http.StatusBadRequest, map[string]any{"error": "invoke context is required"})
		return
	}
	textRaw, ok := body["text"]
	if !ok {
		writeJSON(w, http.StatusInternalServerError, map[string]any{"error": "invoke body.text required"})
		return
	}
	text, ok := textRaw.(string)
	if !ok {
		writeJSON(w, http.StatusInternalServerError, map[string]any{"error": "invoke body.text required"})
		return
	}
	var metadata map[string]any
	if metadataRaw, present := body["metadata"]; present && metadataRaw != nil {
		cast, ok := metadataRaw.(map[string]any)
		if !ok {
			writeJSON(w, http.StatusInternalServerError, map[string]any{"error": "invoke body.metadata must be an object"})
			return
		}
		metadata = cast
	}
	base := logBase(ctx)
	startPayload := map[string]any{"event": "guest.invoke.start"}
	for key, value := range base {
		startPayload[key] = value
	}
	logEvent(startPayload)
	var result map[string]any
	var invokeErr error
	switch ctx["invoke_kind"] {
	case "cli":
		result, invokeErr = invokeCli(r.Context(), ctx, text, metadata)
	case "a2a":
		result, invokeErr = invokeA2a(r.Context(), ctx, text, metadata)
	default:
		invokeErr = errors.New("invoke_kind must be cli or a2a")
	}
	if invokeErr != nil {
		failPayload := map[string]any{"event": "guest.invoke.failed", "error": invokeErr.Error()}
		for key, value := range base {
			failPayload[key] = value
		}
		logEvent(failPayload)
		writeJSON(w, http.StatusInternalServerError, map[string]any{"error": invokeErr.Error()})
		return
	}
	donePayload := map[string]any{"event": "guest.invoke.done"}
	for key, value := range base {
		donePayload[key] = value
	}
	logEvent(donePayload)
	writeJSON(w, http.StatusOK, result)
}

func handler(w http.ResponseWriter, r *http.Request) {
	switch {
	case r.Method == http.MethodGet && r.URL.Path == "/health":
		writeJSON(w, http.StatusOK, map[string]any{"ok": true})
	case r.Method == http.MethodPost && r.URL.Path == "/invoke":
		handleInvoke(w, r)
	default:
		writeJSON(w, http.StatusNotFound, map[string]any{"error": "not found"})
	}
}

func main() {
	task := flag.Bool("task", false, "execute the immutable program on standard streams")
	port := flag.Int("port", 0, "listen port")
	flag.Parse()
	if *task {
		if *port != 0 || flag.NArg() != 0 {
			os.Exit(2)
		}
		if err := runTask(context.Background(), "/src", os.Stdin, os.Stdout); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		return
	}
	if *port < 1 {
		fmt.Fprintln(os.Stderr, "--port is required")
		os.Exit(2)
	}
	server := &http.Server{
		Addr:              fmt.Sprintf("0.0.0.0:%d", *port),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       30 * time.Second,
		IdleTimeout:       60 * time.Second,
		Handler:           http.HandlerFunc(handler),
	}
	logEvent(map[string]any{"event": "guest.shim.listen", "port": *port})
	if err := server.ListenAndServe(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
