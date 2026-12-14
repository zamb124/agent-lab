package main

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func taskTree(t *testing.T, spec taskSpec) string {
	t.Helper()
	source := t.TempDir()
	raw, err := json.Marshal(spec)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(source, taskManifest), raw, 0644); err != nil {
		t.Fatal(err)
	}
	return source
}

const taskID = "00112233445566778899aabbccddeeff"

func assignment(input string) string { return taskID + ":0:invoke " + input + "\n" }

func TestStructuredTask(t *testing.T) {
	source := taskTree(t, taskSpec{Kind: "cli", Argv: []any{"cat"}, Input: "stdin_json", Output: "json"})
	var result bytes.Buffer
	input := `{"args":{"id":9007199254740993},"state":{"a":"Привет"},"metadata":{"key":true}}`
	if err := runTask(t.Context(), source, strings.NewReader(assignment(input)), &result); err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(result.String(), `{"ready":"program"}`+"\n") || !strings.Contains(result.String(), "9007199254740993") || !strings.Contains(result.String(), "Привет") {
		t.Fatal(result.String())
	}
	for _, invalid := range []string{input + input, "null", "{}", `{"args":{},"state":{},"metadata":{},"argv":["cat"]}`, strings.Repeat(" ", maxOutputBytes+1)} {
		if err := runTask(t.Context(), source, strings.NewReader(assignment(invalid)), &result); err == nil {
			t.Error("invalid invocation accepted")
		}
	}
}

func TestTaskBuild(t *testing.T) {
	spec := taskSpec{Kind: "build", Steps: [][]string{{"mkdir", "bin"}, {"cp", "hello", "bin/program"}, {"chmod", "+x", "bin/program"}}, Outputs: []string{"bin/program"}}
	source := taskTree(t, spec)
	if err := os.WriteFile(filepath.Join(source, "hello"), []byte("payload"), 0644); err != nil {
		t.Fatal(err)
	}
	var result bytes.Buffer
	if err := runTask(context.Background(), source, strings.NewReader(assignment("{}")), &result); err != nil {
		t.Fatal(err)
	}
	if line, err := result.ReadString('\n'); err != nil || line != `{"ready":"build"}`+"\n" {
		t.Fatal("missing build readiness")
	}
	var output artifact
	if err := json.Unmarshal(bytes.TrimPrefix(result.Bytes(), []byte(taskID+":1:result ")), &output); err != nil {
		t.Fatal(err)
	}
	if len(output.Files) != 1 || len(output.Executables) != 1 || output.Executables[0] != "bin/program" || string(output.Files["bin/program"]) != "payload" {
		t.Fatal(output)
	}
	if _, err := os.Stat(filepath.Join(source, "bin")); !os.IsNotExist(err) {
		t.Fatal("modified source")
	}
	for _, invalid := range []string{"missing", "../hello", "/hello", "link", "."} {
		spec.Steps = [][]string{{"ln", "-s", "hello", "link"}}
		spec.Outputs = []string{invalid}
		if _, err := buildTask(t.Context(), source, spec); err == nil {
			t.Errorf("invalid output accepted %s", invalid)
		}
	}
}

func TestToolChannel(t *testing.T) {
	const body = `{"args":{},"state":{},"metadata":{}}`
	const script = `echo '{"name":"one"}' >&3; read -r first <&4; echo '{"name":"two"}' >&3; read -r second <&4; echo "{\"call\":[$first,$second]}"`
	source := taskTree(t, taskSpec{Kind: "cli", Argv: []any{"sh", "-c", script}, Input: "stdin_json", Output: "json"})
	var out bytes.Buffer
	input := assignment(body) + taskID + ":1:reply 11\n" + taskID + ":2:reply 22\n"
	if err := runTask(t.Context(), source, strings.NewReader(input), &out); err != nil {
		t.Fatal(err)
	}
	want := `{"ready":"program"}` + "\n" + taskID + `:1:call {"name":"one"}` + "\n" + taskID + `:2:call {"name":"two"}` + "\n" + taskID + `:3:result {"call":[11,22]}` + "\n"
	if out.String() != want {
		t.Fatal(out.String())
	}
	for _, reply := range []string{"", taskID + ":1:reply bad\n", taskID + ":2:reply {}\n", strings.Repeat("1", 32) + ":1:reply {}\n", taskID + ":1:invoke {}\n"} {
		out.Reset()
		if err := runTask(t.Context(), source, strings.NewReader(assignment(body)+reply), &out); err == nil || strings.Contains(out.String(), ":result ") {
			t.Errorf("accepted %q", reply)
		}
	}
}

func TestA2aTask(t *testing.T) {
	t.Setenv("SHIM_TEST_HELPER", "1")
	port := freePort(t)
	source := taskTree(t, taskSpec{Kind: "a2a", ListenPort: port, Argv: []any{os.Args[0], "-test.run", "TestHelperProcess"}})
	input := assignment(`{"args":{"text":"ping"},"state":{},"metadata":{}}`)
	for range 2 {
		var out bytes.Buffer
		if err := runTask(t.Context(), source, strings.NewReader(input), &out); err != nil {
			t.Fatal(err)
		}
		if out.String() != `{"ready":"program"}`+"\n"+taskID+`:1:result {"echo":"ping"}`+"\n" {
			t.Fatal(out.String())
		}
	}
}
