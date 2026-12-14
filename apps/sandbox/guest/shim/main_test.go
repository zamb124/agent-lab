package main

import (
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

func invokeCli(parent context.Context, ctx map[string]any, text string, metadata map[string]any) (map[string]any, error) {
	return invokeProgram(parent, ctx, text, metadata, map[string]any{"text": text}, map[string]any{}, nil)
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

func TestCliJsonOutput(t *testing.T) {
	ctx := cliContext([]string{"sh", "-c", "printf '{\"answer\": 42}'"})
	ctx["output"] = "json"
	body, err := invokeCli(context.Background(), ctx, "ignored", nil)
	if err != nil {
		t.Fatal(err)
	}
	if body["answer"] != json.Number("42") {
		t.Fatalf("expected answer 42, got %v", body)
	}
}

func TestCliPlainTextOutput(t *testing.T) {
	ctx := cliContext([]string{"sh", "-c", "printf 'hello world'"})
	body, err := invokeCli(context.Background(), ctx, "x", nil)
	if err != nil {
		t.Fatal(err)
	}
	if body["text"] != "hello world" {
		t.Fatalf("expected text passthrough, got %v", body)
	}
}

func TestCliTextAppendedAsLastArgv(t *testing.T) {
	ctx := cliContext([]string{"sh", "-c", "printf '%s' \"${1}\"", "sh"})
	body, err := invokeCli(context.Background(), ctx, "payload-abc", nil)
	if err != nil {
		t.Fatal(err)
	}
	if body["text"] != "payload-abc" {
		t.Fatalf("expected last argv passthrough, got %v", body)
	}
}

func TestCliExitError(t *testing.T) {
	ctx := cliContext([]string{"sh", "-c", "echo boom >&2; exit 3"})
	_, err := invokeCli(context.Background(), ctx, "x", nil)
	if err == nil {
		t.Fatal("expected failure")
	}
	errorText := err.Error()
	if !strings.Contains(errorText, "exited 3") || !strings.Contains(errorText, "boom") {
		t.Fatalf("unexpected error payload: %v", err)
	}
}

func TestCliMetadataEnv(t *testing.T) {
	ctx := cliContext([]string{"sh", "-c", "printf 'meta:%s' \"$PLATFORM_A2A_METADATA\""})
	body, err := invokeCli(context.Background(), ctx, "x", map[string]any{"key": "value"})
	if err != nil {
		t.Fatal(err)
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
	port, _ := strconv.Atoi(os.Getenv("GUEST_LISTEN_PORT"))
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
	childPort := freePort(t)
	testBinary := os.Args[0]
	ctx := map[string]any{
		"invoke_kind":        "a2a",
		"invoke_argv":        []any{testBinary, "-test.run", "TestHelperProcess"},
		"invoke_listen_port": float64(childPort),
		"env": map[string]any{
			"SHIM_TEST_HELPER": "1",
		},
	}
	body, err := invokeA2a(context.Background(), ctx, "ping", nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	if body["echo"] != "ping" {
		t.Fatalf("expected echo ping, got %v", body)
	}
}

func TestContextValidation(t *testing.T) {
	ctx := map[string]any{
		"invoke_kind": "a2a",
		"invoke_argv": []any{},
		"env":         map[string]any{},
	}
	ctx["invoke_listen_port"] = float64(8080)
	_, err := invokeA2a(context.Background(), ctx, "test", nil, nil)
	if err == nil {
		t.Fatal("expected failure")
	}
	if !strings.Contains(err.Error(), "invoke_argv") {
		t.Fatalf("unexpected error: %v", err)
	}
}

func TestConcurrentCLIInvocationContext(t *testing.T) {
	var wg sync.WaitGroup
	for n := range 16 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			id := strconv.Itoa(n)
			ctx := cliContext([]string{"sh", "-c", `printf '%s/%s' "$INVOCATION" "$1"`, "sh"})
			ctx["env"] = map[string]any{"INVOCATION": id}
			body, err := invokeCli(context.Background(), ctx, id, nil)
			if err != nil || body["text"] != id+"/"+id {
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
