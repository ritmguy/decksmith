// What a player calls each role (first-look D4). The map is
// `decksmith/role_names.json`, shared with the engine, which builds finding
// sentences with the same names. Read at BUILD time, like the guide: the guide
// shows role names to someone not signed in, and `/api/` is behind the gate.
// The path resolves from `/repo/webapp/src/lib` and from the Dockerfile's
// `/ui/src/lib` alike, because the ui stage copies the file to `/decksmith/`.

const FILES = import.meta.glob('../../../decksmith/role_names.json', {
  import: 'default', eager: true,
}) as Record<string, Record<string, string>>

const NAMES: Record<string, string> = Object.values(FILES)[0] ?? {}

/** `removal_mass` -> `board wipes`. An unknown key reads as itself, spaced. */
export const roleName = (key: string) => NAMES[key] ?? String(key).replaceAll('_', ' ')
