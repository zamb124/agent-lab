public sealed class FlowInterrupt : Exception
{
    public FlowInterrupt(string question) : base(question)
    {
        if (string.IsNullOrWhiteSpace(question))
        {
            throw new ArgumentException("FlowInterrupt.question must be a non-empty string");
        }
        Body = new Dictionary<string, object?>
        {
            ["kind"] = "user_message",
            ["question"] = question.Trim(),
        };
    }

    public Dictionary<string, object?> Body { get; }
}
