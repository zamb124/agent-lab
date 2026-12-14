type FlowInterrupt struct {
    Body map[string]any
}

func (e FlowInterrupt) Error() string {
    if question, ok := e.Body["question"].(string); ok && question != "" {
        return question
    }
    return "flow interrupt"
}

func Interrupt(question string) error {
    return FlowInterrupt{Body: map[string]any{
        "kind":     "user_message",
        "question": question,
    }}
}
