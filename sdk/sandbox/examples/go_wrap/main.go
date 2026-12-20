package main

import (
	"encoding/json"
	"fmt"
	"os"

	"github.com/mitchellh/go-wordwrap"
)

func check(err error) {
	if err != nil {
		panic(err)
	}
}

func main() {
	text := wordwrap.WrapString(os.Args[1], 8)
	calls := json.NewEncoder(os.NewFile(3, "calls"))
	replies := json.NewDecoder(os.NewFile(4, "replies"))
	check(calls.Encode(map[string]any{
		"name":   "tools.wiki_parse_markdown",
		"kwargs": map[string]string{"markdown": text},
	}))
	var reply struct {
		Status string
		Result struct {
			Count *int `json:"notice_count"`
		}
	}
	check(replies.Decode(&reply))
	if reply.Status != "ok" || reply.Result.Count == nil {
		panic("Wiki check failed")
	}
	report := fmt.Sprintf("%s\nWiki notices: %d", text, *reply.Result.Count)
	check(json.NewEncoder(os.Stdout).Encode(map[string]string{"text": report}))
}
