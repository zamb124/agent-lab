class FlowInterrupt(Exception):
    def __init__(self, question=None, *, body=None, **kwargs):
        if body is not None:
            if question is not None:
                raise ValueError("FlowInterrupt: pass question or body, not both")
            if not isinstance(body, dict):
                raise TypeError("FlowInterrupt.body must be a dict")
            self.body = dict(body)
        elif question is not None:
            if not isinstance(question, str) or not question.strip():
                raise ValueError("FlowInterrupt.question must be a non-empty string")
            self.body = {"kind": "user_message", "question": question.strip()}
        else:
            raise ValueError("FlowInterrupt: question or body is required")
        self.extra = dict(kwargs)
        super().__init__(self.body.get("question", "Flow interrupted"))
