import { noChange } from 'lit';
import { Directive, directive, type ElementPart } from 'lit/directive.js';

export interface FieldFeedback {
    readonly error: string;
    readonly hint: string;
}

/** ID оболочки не разрешается внутри другого shadow root. Описание ставится на сам контрол. */
class FieldFeedbackDirective extends Directive {
    override render(_feedback: FieldFeedback | undefined, _localError?: string): typeof noChange {
        return noChange;
    }

    override update({ element }: ElementPart, [feedback, localError]: Parameters<this['render']>): typeof noChange {
        const error = localError || feedback?.error;
        const description = error || feedback?.hint || null;
        const invalid = error ? 'true' : null;
        if (element.ariaDescription !== description) element.ariaDescription = description;
        if (element.ariaInvalid !== invalid) element.ariaInvalid = invalid;
        return noChange;
    }
}

export const fieldFeedback = directive(FieldFeedbackDirective);
