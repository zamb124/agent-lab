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
	"strconv"
	"strings"
	"syscall"
	"time"
)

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

const maxOutputBytes = 1 << 20

type boundedOutput struct {
	limit    int
	buf      bytes.Buffer
	exceeded bool
	cancel   context.CancelFunc
}

func (b *boundedOutput) Write(p []byte) (int, error) {
	if len(p) > b.limit-b.buf.Len() {
		b.exceeded = true
		b.cancel()
		return 0, errors.New("guest output limit exceeded")
	}
	return b.buf.Write(p)
}

func invokeProgram(parent context.Context, ctx map[string]any, text string, metadata, args, state map[string]any, channel *taskChannel) (map[string]any, error) {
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
		if channel != nil && channel.bootstrap {
			break
		}
		raw, err := json.Marshal(map[string]any{"args": args, "state": state, "metadata": metadata})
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
	limit := maxOutputBytes
	if channel != nil && channel.outputBytes > 0 {
		limit = min(limit, channel.outputBytes)
	}
	stdoutBuf, stderrBuf := boundedOutput{cancel: cancel, limit: limit}, boundedOutput{cancel: cancel, limit: limit}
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
			if status, ok := exitErr.Sys().(syscall.WaitStatus); ok && status.Signal() == syscall.SIGXCPU {
				return nil, errors.New("CPU time limit exceeded")
			}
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

func invokeA2a(parent context.Context, ctx map[string]any, text string, metadata map[string]any, channel *taskChannel) (map[string]any, error) {
	port, ok := listenPortOf(ctx)
	if !ok {
		return nil, errors.New("invoke_listen_port is required for a2a invoke")
	}
	argv, err := argvFromContext(ctx)
	if err != nil {
		return nil, err
	}
	env, err := envFromContext(ctx)
	if err != nil {
		return nil, err
	}
	session, cancel := context.WithCancel(parent)
	done := make(chan struct{})
	var runErr error
	go func() {
		defer close(done)
		_, runErr = commandOutput(session, argv, env, "", nil, channel)
	}()
	defer func() { cancel(); <-done }()
	address := net.JoinHostPort("127.0.0.1", strconv.Itoa(port))
	startup, stop := context.WithTimeout(session, 30*time.Second)
	defer stop()
	dialer := net.Dialer{Timeout: 200 * time.Millisecond}
	for {
		conn, err := dialer.DialContext(startup, "tcp", address)
		if err == nil {
			_ = conn.Close()
			break
		}
		select {
		case <-done:
			if runErr != nil {
				return nil, runErr
			}
			return nil, errors.New("a2a process exited before readiness")
		case <-startup.Done():
			return nil, fmt.Errorf("a2a startup: %w", startup.Err())
		case <-time.After(50 * time.Millisecond):
		}
	}
	body := map[string]any{"text": text}
	if metadata != nil {
		body["metadata"] = metadata
	}
	payload, err := json.Marshal(body)
	if err != nil {
		return nil, err
	}
	url := "http://" + address + "/invoke"
	client := &http.Client{
		Timeout:       120 * time.Second,
		Transport:     &http.Transport{DisableKeepAlives: true},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	request, err := http.NewRequestWithContext(session, http.MethodPost, url, bytes.NewReader(payload))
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

func main() {
	task := flag.Bool("task", false, "execute the published program")
	flag.Parse()
	if !*task || flag.NArg() != 0 {
		os.Exit(2)
	}
	if err := runTask(context.Background(), "/src", os.Stdin, os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
