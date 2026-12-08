package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"testing"
	"time"
)

func freePort(t *testing.T) int {
	t.Helper()
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("bind free port: %v", err)
	}
	port := listener.Addr().(*net.TCPAddr).Port
	_ = listener.Close()
	return port
}

func startShimServer(t *testing.T) int {
	t.Helper()
	port := freePort(t)
	server := &http.Server{
		Addr:    fmt.Sprintf("127.0.0.1:%d", port),
		Handler: http.HandlerFunc(handler),
	}
	go func() { _ = server.ListenAndServe() }()
	t.Cleanup(func() { _ = server.Close() })
	deadline := time.Now().Add(3 * time.Second)
	for time.Now().Before(deadline) {
		conn, err := net.DialTimeout("tcp", fmt.Sprintf("127.0.0.1:%d", port), 100*time.Millisecond)
		if err == nil {
			_ = conn.Close()
			return port
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatalf("shim test server did not open port %d", port)
	return port
}

func postJSON(t *testing.T, port int, path string, payload map[string]any) (int, map[string]any) {
	t.Helper()
	raw, err := json.Marshal(payload)
	if err != nil {
		t.Fatalf("marshal payload: %v", err)
	}
	url := fmt.Sprintf("http://127.0.0.1:%d%s", port, path)
	response, err := http.Post(url, "application/json", bytes.NewReader(raw))
	if err != nil {
		t.Fatalf("post %s: %v", path, err)
	}
	defer response.Body.Close()
	body, err := io.ReadAll(response.Body)
	if err != nil {
		t.Fatalf("read %s body: %v", path, err)
	}
	parsed := map[string]any{}
	if len(body) > 0 {
		if err := json.Unmarshal(body, &parsed); err != nil {
			t.Fatalf("response is not json: %s", string(body))
		}
	}
	return response.StatusCode, parsed
}

func resetState() {
	stopListen()
	contextMu.Lock()
	contextData = nil
	contextMu.Unlock()
}

func cliContext(argv []string) map[string]any {
	items := make([]any, 0, len(argv))
	for _, item := range argv {
		items = append(items, item)
	}
	return map[string]any{
		"invoke_kind": "cli",
		"invoke_argv": items,
		"env":         map[string]any{},
	}
}

func TestHealth(t *testing.T) {
	resetState()
	port := startShimServer(t)
	response, err := http.Get(fmt.Sprintf("http://127.0.0.1:%d/health", port))
	if err != nil {
		t.Fatalf("health get: %v", err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("health status %d", response.StatusCode)
	}
}

func TestInvokeRequiresContext(t *testing.T) {
	resetState()
	port := startShimServer(t)
	status, body := postJSON(t, port, "/invoke", map[string]any{"text": "hi"})
	if status != http.StatusInternalServerError {
		t.Fatalf("expected 500, got %d", status)
	}
	if !strings.Contains(fmt.Sprint(body["error"]), "context") {
		t.Fatalf("expected context error, got %v", body)
	}
}

func TestCliJsonOutput(t *testing.T) {
	resetState()
	port := startShimServer(t)
	ctx := cliContext([]string{"sh", "-c", "printf '{\"answer\": 42}'"})
	status, _ := postJSON(t, port, "/context", ctx)
	if status != http.StatusOK {
		t.Fatalf("context status %d", status)
	}
	status, body := postJSON(t, port, "/invoke", map[string]any{"text": "ignored"})
	if status != http.StatusOK {
		t.Fatalf("invoke status %d: %v", status, body)
	}
	if body["answer"] != float64(42) {
		t.Fatalf("expected answer 42, got %v", body)
	}
}

func TestCliPlainTextOutput(t *testing.T) {
	resetState()
	port := startShimServer(t)
	ctx := cliContext([]string{"sh", "-c", "printf 'hello world'"})
	if status, _ := postJSON(t, port, "/context", ctx); status != http.StatusOK {
		t.Fatalf("context status %d", status)
	}
	status, body := postJSON(t, port, "/invoke", map[string]any{"text": "x"})
	if status != http.StatusOK {
		t.Fatalf("invoke status %d: %v", status, body)
	}
	if body["text"] != "hello world" {
		t.Fatalf("expected text passthrough, got %v", body)
	}
}

func TestCliTextAppendedAsLastArgv(t *testing.T) {
	resetState()
	port := startShimServer(t)
	ctx := cliContext([]string{"sh", "-c", "printf '%s' \"${1}\"", "sh"})
	if status, _ := postJSON(t, port, "/context", ctx); status != http.StatusOK {
		t.Fatalf("context status %d", status)
	}
	status, body := postJSON(t, port, "/invoke", map[string]any{"text": "payload-abc"})
	if status != http.StatusOK {
		t.Fatalf("invoke status %d: %v", status, body)
	}
	if body["text"] != "payload-abc" {
		t.Fatalf("expected last argv passthrough, got %v", body)
	}
}

func TestCliExitError(t *testing.T) {
	resetState()
	port := startShimServer(t)
	ctx := cliContext([]string{"sh", "-c", "echo boom >&2; exit 3"})
	if status, _ := postJSON(t, port, "/context", ctx); status != http.StatusOK {
		t.Fatalf("context status %d", status)
	}
	status, body := postJSON(t, port, "/invoke", map[string]any{"text": "x"})
	if status != http.StatusInternalServerError {
		t.Fatalf("expected 500, got %d", status)
	}
	errorText := fmt.Sprint(body["error"])
	if !strings.Contains(errorText, "exited 3") || !strings.Contains(errorText, "boom") {
		t.Fatalf("unexpected error payload: %v", body)
	}
}

func TestCliMetadataEnv(t *testing.T) {
	resetState()
	port := startShimServer(t)
	ctx := cliContext([]string{"sh", "-c", "printf 'meta:%s' \"$PLATFORM_A2A_METADATA\""})
	if status, _ := postJSON(t, port, "/context", ctx); status != http.StatusOK {
		t.Fatalf("context status %d", status)
	}
	status, body := postJSON(t, port, "/invoke", map[string]any{
		"text":     "x",
		"metadata": map[string]any{"key": "value"},
	})
	if status != http.StatusOK {
		t.Fatalf("invoke status %d: %v", status, body)
	}
	text, ok := body["text"].(string)
	if !ok {
		t.Fatalf("expected text result, got %v", body)
	}
	text = strings.TrimPrefix(text, "meta:")
	var metadata map[string]any
	if err := json.Unmarshal([]byte(text), &metadata); err != nil {
		t.Fatalf("metadata env not json: %q", text)
	}
	if metadata["key"] != "value" {
		t.Fatalf("unexpected metadata: %v", metadata)
	}
}

// TestHelperProcess — мини a2a-сервер, который shim запускает как дочерний процесс.
func TestHelperProcess(t *testing.T) {
	if os.Getenv("SHIM_TEST_HELPER") != "1" {
		return
	}
	port, _ := strconv.Atoi(os.Getenv("SHIM_TEST_HELPER_PORT"))
	mux := http.NewServeMux()
	mux.HandleFunc("/invoke", func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		var body map[string]any
		_ = json.Unmarshal(raw, &body)
		out, _ := json.Marshal(map[string]any{"echo": body["text"]})
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(out)
	})
	_ = http.ListenAndServe(fmt.Sprintf("127.0.0.1:%d", port), mux)
	os.Exit(0)
}

func TestA2aInvoke(t *testing.T) {
	resetState()
	port := startShimServer(t)
	childPort := freePort(t)
	testBinary := os.Args[0]
	ctx := map[string]any{
		"invoke_kind": "a2a",
		"invoke_argv": []any{testBinary, "-test.run", "TestHelperProcess"},
		"invoke_listen_port": float64(childPort),
		"env": map[string]any{
			"SHIM_TEST_HELPER":      "1",
			"SHIM_TEST_HELPER_PORT": strconv.Itoa(childPort),
		},
	}
	status, body := postJSON(t, port, "/context", ctx)
	if status != http.StatusOK {
		t.Fatalf("context status %d: %v", status, body)
	}
	status, body = postJSON(t, port, "/invoke", map[string]any{"text": "ping"})
	if status != http.StatusOK {
		t.Fatalf("invoke status %d: %v", status, body)
	}
	if body["echo"] != "ping" {
		t.Fatalf("expected echo ping, got %v", body)
	}
}

func TestContextValidation(t *testing.T) {
	resetState()
	port := startShimServer(t)
	ctx := map[string]any{
		"invoke_kind": "a2a",
		"invoke_argv": []any{},
		"env":         map[string]any{},
	}
	status, body := postJSON(t, port, "/context", ctx)
	if status != http.StatusInternalServerError {
		t.Fatalf("expected 500 for empty argv, got %d", status)
	}
	if !strings.Contains(fmt.Sprint(body["error"]), "invoke_argv") {
		t.Fatalf("unexpected error: %v", body)
	}
}
