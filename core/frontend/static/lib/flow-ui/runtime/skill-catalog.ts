import { isPlainRecord } from '../../events/payload.js';

export function readSkillCatalog(raw: unknown, revision: string | undefined) {
    if (!isPlainRecord(raw) || typeof raw.desktop_online !== 'boolean' || typeof raw.missing !== 'number'
        || !Array.isArray(raw.skills)) throw new Error('flow-ui: missing skill catalog');
    const skills = raw.skills.map((skill: unknown) => {
        if (!isPlainRecord(skill) || typeof skill.name !== 'string' || !Array.isArray(skill.actions)
            || typeof skill.restricted !== 'number' || typeof skill.unresolved !== 'number') {
            throw new Error('flow-ui: invalid skill');
        }
        const actions = skill.actions.map((name: unknown) => {
            if (typeof name !== 'string') throw new Error('flow-ui: invalid action');
            return name;
        });
        return { name: skill.name, actions, restricted: skill.restricted, unresolved: skill.unresolved };
    });
    const local = revision ? (revision === 'unbound' ? 'folder' : 'bound')
        : raw.desktop_online ? 'online' : 'offline';
    return { skills, local, missing: raw.missing };
}
