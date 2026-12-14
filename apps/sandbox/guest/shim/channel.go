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
)

// One assignment owns both ends of the containerd stream until its terminal frame.
type taskChannel struct {
	in      *bufio.Reader
	out     io.Writer
	attempt string
	seq     int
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
	if string(header) != fmt.Sprintf("%s:%d:%s", c.attempt, c.seq, kind) || !json.Valid(body) {
		return nil, errors.New("unexpected task frame")
	}
	return bytes.Clone(body), nil
}

func (c *taskChannel) send(kind string, data any) error {
	c.seq++
	if _, err := fmt.Fprintf(c.out, "%s:%d:%s ", c.attempt, c.seq, kind); err != nil {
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
		if err == io.EOF && len(line) == 0 {
			return nil
		}
		if err != nil || !json.Valid(line) || bytes.ContainsRune(line, '\r') {
			return errors.New("invalid capability request")
		}
		if err := c.send("call", json.RawMessage(line)); err != nil {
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
	if err := proc.Start(); err != nil {
		return err
	}
	send.Close()
	receive.Close()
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
