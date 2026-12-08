// PID1 shim для guest code_agent. Статический бинарь без зависимостей.
// Wire-контракт бит-в-бит с историческим pid1.py:
// GET /health, POST /context, POST /invoke (cli | a2a).
package main

import (
	"bytes"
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
	contextMu   sync.Mutex
	contextData map[string]any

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

func requireContext() (map[string]any, error) {
	contextMu.Lock()
	defer contextMu.Unlock()
	if contextData == nil {
		return nil, errors.New("POST /context is required before invoke")
	}
	out := make(map[string]any, len(contextData))
	for key, value := range contextData {
		out[key] = value
	}
	return out, nil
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
	if port < 1 {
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

func invokeCli(ctx map[string]any, text string, metadata map[string]any) (map[string]any, error) {
	argv, err := argvFromContext(ctx)
	if err != nil {
		return nil, err
	}
	argv = append(argv, text)
	childEnv, err := envFromContext(ctx)
	if err != nil {
		return nil, err
	}
	if metadata != nil {
		raw, err := json.Marshal(metadata)
		if err != nil {
			return nil, err
		}
		childEnv = append(childEnv, "PLATFORM_A2A_METADATA="+string(raw))
	}
	proc := exec.Command(argv[0], argv[1:]...)
	proc.Env = childEnv
	var stdoutBuf, stderrBuf bytes.Buffer
	proc.Stdout = &stdoutBuf
	proc.Stderr = &stderrBuf
	runErr := proc.Run()
	stdout := stdoutBuf.String()
	stderr := stderrBuf.String()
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
	stripped := strings.TrimSpace(stdout)
	if strings.HasPrefix(stripped, "{") {
		var parsed map[string]any
		if err := json.Unmarshal([]byte(stripped), &parsed); err == nil && parsed != nil {
			return parsed, nil
		}
	}
	return map[string]any{"text": stdout}, nil
}

func invokeA2a(ctx map[string]any, text string, metadata map[string]any) (map[string]any, error) {
	port, ok := listenPortOf(ctx)
	if !ok {
		return nil, errors.New("invoke_listen_port is required for a2a invoke")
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
	response, err := client.Post(url, "application/json", bytes.NewReader(payload))
	if err != nil {
		return nil, fmt.Errorf("a2a listen unreachable: %v", err)
	}
	defer response.Body.Close()
	raw, err := io.ReadAll(response.Body)
	if err != nil {
		return nil, fmt.Errorf("a2a listen unreachable: %v", err)
	}
	if response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("a2a listen HTTP %d", response.StatusCode)
	}
	var parsed map[string]any
	if err := json.Unmarshal(raw, &parsed); err != nil || parsed == nil {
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

func handleContext(w http.ResponseWriter, r *http.Request) {
	payload, err := readJSONBody(r)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]any{"error": err.Error()})
		return
	}
	contextMu.Lock()
	contextData = payload
	contextMu.Unlock()
	if payload["invoke_kind"] == "a2a" {
		if err := maybeRefreshA2aListen(payload); err != nil {
			writeJSON(w, http.StatusInternalServerError, map[string]any{"error": err.Error()})
			return
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}

func handleInvoke(w http.ResponseWriter, r *http.Request) {
	ctx, err := requireContext()
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]any{"error": err.Error()})
		return
	}
	body, err := readJSONBody(r)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]any{"error": err.Error()})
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
		result, invokeErr = invokeCli(ctx, text, metadata)
	case "a2a":
		result, invokeErr = invokeA2a(ctx, text, metadata)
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
	case r.Method == http.MethodPost && r.URL.Path == "/context":
		handleContext(w, r)
	case r.Method == http.MethodPost && r.URL.Path == "/invoke":
		handleInvoke(w, r)
	default:
		writeJSON(w, http.StatusNotFound, map[string]any{"error": "not found"})
	}
}

func main() {
	port := flag.Int("port", 0, "listen port")
	flag.Parse()
	if *port < 1 {
		fmt.Fprintln(os.Stderr, "--port is required")
		os.Exit(2)
	}
	server := &http.Server{
		Addr:    fmt.Sprintf("0.0.0.0:%d", *port),
		Handler: http.HandlerFunc(handler),
	}
	logEvent(map[string]any{"event": "guest.shim.listen", "port": *port})
	if err := server.ListenAndServe(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
