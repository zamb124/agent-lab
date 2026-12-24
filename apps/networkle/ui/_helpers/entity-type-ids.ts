export const NOTE_ROOT_ENTITY_TYPE_ID = 'note';
export const TASK_ROOT_ENTITY_TYPE_ID = 'task';

/** Open a note in its editor even when it came from outside the journal. */
export function recordRoute(entityType: unknown): 'note' | 'entity' {
    return entityType === NOTE_ROOT_ENTITY_TYPE_ID ? 'note' : 'entity';
}
