class FlowInterrupt extends Error {
  constructor(questionOrOptions, maybeOptions) {
    let body;
    if (typeof questionOrOptions === 'string') {
      if (!questionOrOptions.trim()) {
        throw new Error('FlowInterrupt.question must be a non-empty string');
      }
      body = { kind: 'user_message', question: questionOrOptions.trim() };
    } else if (questionOrOptions && typeof questionOrOptions === 'object') {
      if (questionOrOptions.body && typeof questionOrOptions.body === 'object') {
        body = { ...questionOrOptions.body };
      } else if (typeof questionOrOptions.question === 'string' && questionOrOptions.question.trim()) {
        body = { kind: 'user_message', question: questionOrOptions.question.trim() };
      } else {
        body = { ...questionOrOptions };
      }
    } else if (maybeOptions && typeof maybeOptions === 'object' && maybeOptions.body) {
      body = { ...maybeOptions.body };
    } else {
      throw new Error('FlowInterrupt: question or body is required');
    }
    super(String(body.question ?? 'Flow interrupted'));
    this.name = 'FlowInterrupt';
    this.body = body;
  }
}
