package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path"
	"path/filepath"
	"strings"
	"syscall"
)

const taskManifest = ".linnex-task.json"
const maxArtifactBytes = 64 << 20

type taskSpec struct {
	CPUSeconds  uint64     `json:"cpu_seconds"`
	OutputBytes int        `json:"output_bytes"`
	Bootstrap   bool       `json:"bootstrap"`
	ListenPort  int        `json:"listen_port"`
	Kind        string     `json:"kind"`
	Argv        []any      `json:"argv"`
	Input       string     `json:"input"`
	Output      string     `json:"output"`
	Steps       [][]string `json:"steps"`
	Outputs     []string   `json:"outputs"`
}

type artifact struct {
	Files       map[string][]byte `json:"files"`
	Executables []string          `json:"executables"`
}

func readFrame(r io.Reader, value any) ([]byte, error) {
	raw, err := io.ReadAll(io.LimitReader(r, maxOutputBytes+1))
	if err != nil {
		return nil, err
	}
	if len(raw) > maxOutputBytes {
		return nil, errors.New("task input limit exceeded")
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	dec.UseNumber()
	if err := dec.Decode(value); err != nil {
		return nil, err
	}
	if dec.Decode(new(any)) != io.EOF {
		return nil, errors.New("expected one task document")
	}
	return raw, nil
}

type invocation struct {
	Env      map[string]any `json:"env"`
	Args     map[string]any `json:"args"`
	State    map[string]any `json:"state"`
	Metadata map[string]any `json:"metadata"`
}

func (c *taskChannel) begin(stage string) ([]byte, error) {
	if err := json.NewEncoder(c.out).Encode(map[string]string{"ready": stage}); err != nil {
		return nil, err
	}
	return c.receive("invoke")
}

func (c *taskChannel) receiveInvocation(stage string) (*invocation, error) {
	payload, err := c.begin(stage)
	if err != nil {
		return nil, err
	}
	var request invocation
	if _, err = readFrame(bytes.NewReader(payload), &request); err != nil {
		return nil, err
	}
	if stage == "build" {
		if string(bytes.TrimSpace(payload)) != "{}" {
			return nil, errors.New("build requires an empty start frame")
		}
	} else if request.Args == nil || request.State == nil || request.Metadata == nil {
		return nil, errors.New("args, state and metadata are required")
	}
	return &request, nil
}

// Команда и формат принадлежат образу. stdin содержит только данные вызова.
func runTask(parent context.Context, source string, in io.Reader, out io.Writer) error {
	file, err := os.Open(filepath.Join(source, taskManifest))
	if err != nil {
		return err
	}
	defer file.Close()
	var spec taskSpec
	if _, err := readFrame(file, &spec); err != nil {
		return err
	}
	stage := "program"
	switch spec.Kind {
	case "build":
		stage = "build"
	case "cli":
		if !spec.Bootstrap && spec.CPUSeconds > 0 {
			limit := min(spec.CPUSeconds, 120)
			if err := syscall.Setrlimit(syscall.RLIMIT_CPU, &syscall.Rlimit{Cur: limit, Max: limit + 1}); err != nil {
				return err
			}
		}
		if spec.ListenPort != 0 {
			return errors.New("unexpected CLI port")
		}
	case "a2a":
		if spec.ListenPort < 1 || spec.ListenPort > 65535 || spec.Input != "" || spec.Output != "" {
			return errors.New("invalid a2a program")
		}
	default:
		return errors.New("unknown task kind")
	}
	channel := &taskChannel{in: bufio.NewReaderSize(in, maxOutputBytes+128), out: out, bootstrap: spec.Bootstrap, outputBytes: spec.OutputBytes, cpuSeconds: spec.CPUSeconds}
	request := &invocation{Env: map[string]any{}}
	if spec.Bootstrap {
		if spec.Kind != "cli" || spec.Input != "stdin_json" || spec.Output != "json" {
			return errors.New("invalid SDK bootstrap")
		}
	} else {
		if spec.Kind == "cli" && len(spec.Argv) > 0 {
			if err := cacheExecutable(source, spec.Argv[0]); err != nil {
				return err
			}
		}
		request, err = channel.receiveInvocation(stage)
		if err != nil {
			return err
		}
	}
	switch spec.Kind {
	case "build":
		result, err := buildTask(parent, source, spec)
		if err != nil {
			return channel.failure(err)
		}
		return channel.send("result", result)
	case "cli", "a2a":
		text, ok := request.Args["text"].(string)
		if (spec.Kind == "a2a" || spec.Input == "argv_text") && !ok {
			return errors.New("args.text must be a string")
		}
		ctx := map[string]any{"invoke_argv": spec.Argv, "input": spec.Input, "output": spec.Output, "env": request.Env}
		var result map[string]any
		if spec.Kind == "a2a" {
			ctx["invoke_listen_port"] = float64(spec.ListenPort)
			result, err = invokeA2a(parent, ctx, text, request.Metadata, channel)
		} else {
			result, err = invokeProgram(parent, ctx, text, request.Metadata, request.Args, request.State, channel)
		}
		if err != nil {
			return channel.failure(err)
		}
		return channel.send("result", result)
	default:
		return errors.New("unknown task kind")
	}
}

// Read only the local executable. Its initializers run after assignment.
func cacheExecutable(source string, executable any) error {
	name, ok := executable.(string)
	if !ok || !strings.HasPrefix(name, "./") {
		return nil
	}
	root, err := os.OpenRoot(source)
	if err != nil {
		return err
	}
	defer root.Close()
	info, err := root.Lstat(name)
	if err != nil {
		return err
	}
	if !info.Mode().IsRegular() {
		return errors.New("expected a regular executable")
	}
	file, err := root.Open(name)
	if err != nil {
		return err
	}
	defer file.Close()
	_, err = io.Copy(io.Discard, io.LimitReader(file, 8<<20))
	return err
}

func buildTask(parent context.Context, source string, spec taskSpec) (*artifact, error) {
	if len(spec.Steps) == 0 || len(spec.Outputs) == 0 {
		return nil, errors.New("build requires steps and outputs")
	}
	dir, err := os.MkdirTemp("", "linnex-")
	if err != nil {
		return nil, err
	}
	defer os.RemoveAll(dir)
	if err := os.CopyFS(dir, os.DirFS(source)); err != nil {
		return nil, err
	}
	env := append(os.Environ(), "HOME="+dir, "TMPDIR="+os.TempDir())
	for i, argv := range spec.Steps {
		if len(argv) == 0 || strings.TrimSpace(argv[0]) == "" {
			return nil, errors.New("invalid command")
		}
		if _, err := commandOutput(parent, argv, env, dir, nil, nil); err != nil {
			return nil, fmt.Errorf("step %d: %w", i+1, err)
		}
	}
	root, err := os.OpenRoot(dir)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	result := &artifact{Files: make(map[string][]byte), Executables: []string{}}
	remaining := int64(maxArtifactBytes)
	for _, name := range spec.Outputs {
		if !filepath.IsLocal(name) || path.Clean(name) != name || name == taskManifest {
			return nil, errors.New("invalid output path")
		}
		if _, ok := result.Files[name]; ok {
			return nil, errors.New("duplicate build output")
		}
		info, err := root.Lstat(name)
		if err != nil {
			return nil, err
		}
		if !info.Mode().IsRegular() || info.Size() > remaining {
			return nil, fmt.Errorf("invalid build output %s", name)
		}
		f, err := root.Open(name)
		if err != nil {
			return nil, err
		}
		data, err := io.ReadAll(io.LimitReader(f, remaining+1))
		f.Close()
		if err != nil {
			return nil, err
		}
		remaining -= int64(len(data))
		if remaining < 0 {
			return nil, errors.New("build output limit exceeded")
		}
		if info.Mode()&0111 != 0 {
			result.Executables = append(result.Executables, name)
		}
		result.Files[name] = data
	}
	return result, nil
}
