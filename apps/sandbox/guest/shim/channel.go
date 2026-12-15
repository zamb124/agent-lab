package main

import (
	"bufio"
	"bytes"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strconv"

	"golang.org/x/sys/unix"
)

// One assignment owns both ends of the containerd stream until its terminal frame.
type taskChannel struct {
	cpuSeconds  uint64
	outputBytes int
	bootstrap   bool
	in          *bufio.Reader
	out         io.Writer
	attempt     string
	seq         int
}

func (c *taskChannel) receive(kind string) ([]byte, error) {
	line, err := c.in.ReadSlice('\n')
	if err != nil {
		return nil, fmt.Errorf("missing or oversized %s frame: %w", kind, err)
	}
	header, body, ok := bytes.Cut(line[:len(line)-1], []byte(" "))
	if !ok || len(body) > maxOutputBytes || bytes.ContainsRune(body, '\r') {
		return nil, errors.New("invalid task frame")
	}
	if c.attempt == "" {
		id, _, _ := bytes.Cut(header, []byte(":"))
		if _, err := hex.DecodeString(string(id)); err != nil || len(id) != 32 {
			return nil, errors.New("invalid attempt identifier")
		}
		c.attempt = string(id)
	}
	if string(header) != c.header(kind) || !json.Valid(body) {
		return nil, errors.New("unexpected task frame")
	}
	return bytes.Clone(body), nil
}

func (c *taskChannel) failure(err error) error {
	if c.attempt == "" {
		return err
	}
	detail := err.Error()
	if len(detail) > 4096 {
		detail = detail[:4096]
	}
	return c.send("error", detail)
}

func (c *taskChannel) header(kind string) string {
	return c.attempt + ":" + strconv.Itoa(c.seq) + ":" + kind
}

func (c *taskChannel) send(kind string, data any) error {
	c.seq++
	if _, err := io.WriteString(c.out, c.header(kind)+" "); err != nil {
		return err
	}
	enc := json.NewEncoder(c.out)
	enc.SetEscapeHTML(false)
	return enc.Encode(data)
}

// The application owns stdin, stdout and stderr. Only descriptors 3 and 4 carry tool RPC.
func (c *taskChannel) serve(requests io.Reader, replies io.Writer) error {
	reader := bufio.NewReaderSize(requests, maxOutputBytes+1)
	for {
		line, err := reader.ReadSlice('\n')
		if len(line) == 0 && (err == io.EOF || errors.Is(err, os.ErrClosed)) {
			return nil
		}
		if err != nil || !json.Valid(line) || bytes.ContainsRune(line, '\r') {
			return errors.New("invalid capability request")
		}
		c.seq++
		frame := append([]byte(c.header("call")+" "), line...)
		if _, err := c.out.Write(frame); err != nil {
			return err
		}
		reply, err := c.receive("reply")
		if err != nil {
			return err
		}
		if _, err := replies.Write(append(reply, '\n')); err != nil {
			return err
		}
	}
}

// Only a platform SDK launcher can signal readiness before the assignment.
// The launcher cannot read the invocation or load the user module before this handshake.
func (c *taskChannel) startSDK(requests io.Reader, input io.WriteCloser, pid int) error {
	defer input.Close()
	var signal [6]byte
	if _, err := io.ReadFull(requests, signal[:]); err != nil || string(signal[:]) != "ready\n" {
		return errors.New("missing SDK readiness")
	}
	body, err := c.begin("program")
	if err != nil {
		return err
	}
	if c.cpuSeconds > 0 {
		// Linux process CPU clock (CPUCLOCK_SCHED). Exclude trusted SDK startup.
		const cpuClockSched = 2
		clock := ^int32(pid)<<3 | cpuClockSched
		var spent unix.Timespec
		if err := unix.ClockGettime(clock, &spent); err != nil {
			return fmt.Errorf("read SDK CPU time: %w", err)
		}
		limit := uint64(spent.Sec) + min(c.cpuSeconds, 120)
		if err := unix.Prlimit(pid, unix.RLIMIT_CPU, &unix.Rlimit{Cur: limit, Max: limit + 1}, nil); err != nil {
			return fmt.Errorf("set SDK CPU limit: %w", err)
		}
	}
	_, err = input.Write(append(body, '\n'))
	return err
}

func (c *taskChannel) run(proc *exec.Cmd, cancel func()) error {
	requests, send, err := os.Pipe()
	if err != nil {
		return err
	}
	defer requests.Close()
	defer send.Close()
	receive, replies, err := os.Pipe()
	if err != nil {
		return err
	}
	defer receive.Close()
	defer replies.Close()
	proc.ExtraFiles = []*os.File{send, receive}
	proc.Env = append(proc.Env, "LINNEX_CALL_FD=3", "LINNEX_REPLY_FD=4")
	var input io.WriteCloser
	if c.bootstrap {
		input, err = proc.StdinPipe()
		if err != nil {
			return err
		}
	}
	if err := proc.Start(); err != nil {
		return err
	}
	send.Close()
	receive.Close()
	if c.bootstrap {
		if err := c.startSDK(requests, input, proc.Process.Pid); err != nil {
			cancel()
			_ = proc.Wait()
			return err
		}
	}
	done := make(chan error, 1)
	go func() {
		err := c.serve(requests, replies)
		if err != nil && !errors.Is(err, os.ErrClosed) {
			cancel()
		}
		done <- err
	}()
	runErr := proc.Wait()
	requests.Close()
	replies.Close()
	if err := <-done; err != nil && !errors.Is(err, os.ErrClosed) {
		return err
	}
	return runErr
}
