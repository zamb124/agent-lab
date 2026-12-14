package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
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

}

func cliContext(argv []string) map[string]any {
	items := make([]any, 0, len(argv))
	for _, item := range argv {
		items = append(items, item)
	}
	return map[string]any{
		"invoke_kind": "cli",
		"input":       "argv_text", "output": "text",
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
	if status != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", status)
	}
	if !strings.Contains(fmt.Sprint(body["error"]), "context") {
		t.Fatalf("expected context error, got %v", body)
	}
}

func TestCliJsonOutput(t *testing.T) {
	resetState()
	port := startShimServer(t)
	ctx := cliContext([]string{"sh", "-c", "printf '{\"answer\": 42}'"})
	ctx["output"] = "json"
	status, body := postJSON(t, port, "/invoke", map[string]any{"context": ctx, "text": "ignored"})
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
	status, body := postJSON(t, port, "/invoke", map[string]any{"context": ctx, "text": "x"})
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
	status, body := postJSON(t, port, "/invoke", map[string]any{"context": ctx, "text": "payload-abc"})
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
	status, body := postJSON(t, port, "/invoke", map[string]any{"context": ctx, "text": "x"})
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
	status, body := postJSON(t, port, "/invoke", map[string]any{"context": ctx,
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
		"invoke_kind":        "a2a",
		"invoke_argv":        []any{testBinary, "-test.run", "TestHelperProcess"},
		"invoke_listen_port": float64(childPort),
		"env": map[string]any{
			"SHIM_TEST_HELPER":      "1",
			"SHIM_TEST_HELPER_PORT": strconv.Itoa(childPort),
		},
	}
	t.Cleanup(stopListen)
	status, body := postJSON(t, port, "/invoke", map[string]any{"context": ctx, "text": "ping"})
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
	ctx["invoke_listen_port"] = float64(8080)
	status, body := postJSON(t, port, "/invoke", map[string]any{"context": ctx, "text": "test"})
	if status != http.StatusInternalServerError {
		t.Fatalf("expected 500 for empty argv, got %d", status)
	}
	if !strings.Contains(fmt.Sprint(body["error"]), "invoke_argv") {
		t.Fatalf("unexpected error: %v", body)
	}
}

func TestConcurrentCLIInvocationContext(t *testing.T) {
	port := startShimServer(t)
	var wg sync.WaitGroup
	for n := range 16 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			id := strconv.Itoa(n)
			ctx := cliContext([]string{"sh", "-c", `printf '%s/%s' "$INVOCATION" "$1"`, "sh"})
			ctx["env"] = map[string]any{"INVOCATION": id}
			status, body := postJSON(t, port, "/invoke", map[string]any{"text": id, "context": ctx})
			if status != 200 || body["text"] != id+"/"+id {
				t.Errorf("crossed invocation %s: %v", id, body)
			}
		}()
	}
	wg.Wait()
}

func TestStructuredCLI(t *testing.T) {
	ctx := cliContext([]string{"cat"})
	ctx["input"] = "stdin_json"
	ctx["output"] = "json"
	text := "привет\n世界"
	result, err := invokeCli(context.Background(), ctx, text, map[string]any{"key": "value"})
	if err != nil || result["args"].(map[string]any)["text"] != text || result["metadata"].(map[string]any)["key"] != "value" {
		t.Fatalf("stdin: %v %v", result, err)
	}
}

func TestExplicitOutputFormat(t *testing.T) {
	for _, text := range []string{"{broken", "null", "{} {}", "[]", "plain"} {
		ctx := cliContext([]string{"printf", "%s"})
		ctx["output"] = "json"
		if _, err := invokeCli(context.Background(), ctx, text, nil); err == nil {
			t.Errorf("accepted bad document %q", text)
		}
	}
	ctx := cliContext([]string{"printf", "%s"})
	result, err := invokeCli(context.Background(), ctx, `{"text":"literal"}`, nil)
	if err != nil || result["text"] != `{"text":"literal"}` {
		t.Fatalf("incorrect format: %v %v", result, err)
	}
}

func TestBoundedOutputAndCancellation(t *testing.T) {
	for _, command := range []string{"yes", "yes >&2"} {
		ctx := cliContext([]string{"sh", "-c", command})
		if _, err := invokeCli(context.Background(), ctx, "", nil); err == nil || !strings.Contains(err.Error(), "output limit") {
			t.Fatalf("limit: %v", err)
		}
	}
	ctx := cliContext([]string{"sh", "-c", "sleep 10"})
	deadline, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	start := time.Now()
	if _, err := invokeCli(deadline, ctx, "", nil); err != context.DeadlineExceeded || time.Since(start) > 2*time.Second {
		t.Fatalf("timeout: %v", err)
	}
}
