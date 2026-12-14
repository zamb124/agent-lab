package main

import (
	"encoding/json"
	"os"
	"strings"
	"syscall"
)

func read(path string) string {
	raw, err := os.ReadFile(path)
	if err != nil {
		panic(err)
	}
	return strings.TrimSpace(string(raw))
}

func main() {
	var input struct {
		Args  struct{ Version string }
		State json.RawMessage
	}
	if err := json.NewDecoder(os.Stdin).Decode(&input); err != nil {
		panic(err)
	}
	major, _, _ := strings.Cut(input.Args.Version, ".")
	_, source := os.Stat("main.go")
	if err := json.NewEncoder(os.Stdout).Encode(map[string]any{
		"ok":       major == "2",
		"state":    input.State,
		"boot":     read("/proc/sys/kernel/random/boot_id"),
		"routes":   strings.Count(read("/proc/net/route"), "\n"),
		"source":   !os.IsNotExist(source),
		"writable": syscall.Access("program", 2) == nil,
	}); err != nil {
		panic(err)
	}
}
