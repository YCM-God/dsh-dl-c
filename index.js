/**
 * Host half of the dsh-dl-c bundle: registers the packaged C-language tutor
 * skill with the Harness skill registry.
 *
 * @module dsh-dl-c
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

/** Skill provider name; the same id names the plugin row in cordis.patch.yml. */
const PROVIDER_NAME = 'dsh-dl-c';
/** Skill body and its adjacent resources, shipped inside this package. */
const SKILL_DIRECTORY = new URL('./assets/', import.meta.url);
const SKILL_FILE = new URL('./assets/SKILL.md', import.meta.url);
/**
 * Precedence rank of a package-supplied skill. It mirrors the documented
 * `BUNDLED_SKILL_RANK` (600) of `@deepseek-ai/dsh-skill` so a user's own copy
 * under `~/.dsh/skills/dsh-dl-c` keeps winning when both are installed. The
 * number is inlined because a bundle must not need a peer package to activate.
 */
const SKILL_RANK = 600;

/**
 * Read the `name` and `description` a SKILL.md frontmatter declares.
 * @param {string} text - complete SKILL.md source.
 * @returns {Record<string, string>} parsed single-line frontmatter fields.
 */
function parseFrontmatter(text) {
  const match = /^---\r?\n([\s\S]*?)\r?\n---\s*(?:\r?\n|$)/.exec(text);
  if (match === null) {
    throw new Error('dsh-dl-c: assets/SKILL.md does not start with YAML frontmatter');
  }
  /** @type {Record<string, string>} */
  const fields = {};
  for (const line of match[1].split(/\r?\n/)) {
    const pair = /^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$/.exec(line);
    if (pair === null) continue;
    let value = pair[2].trim();
    const quoted = value.length >= 2
      && ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'")));
    if (quoted) value = value.slice(1, -1);
    fields[pair[1]] = value;
  }
  return fields;
}

const content = readFileSync(SKILL_FILE, 'utf8');
const frontmatter = parseFrontmatter(content);
const name = frontmatter.name === undefined || frontmatter.name === '' ? PROVIDER_NAME : frontmatter.name;
const description = frontmatter.description ?? '';
if (description === '') {
  throw new Error('dsh-dl-c: assets/SKILL.md frontmatter is missing a description');
}

const invocation = { modelInvocable: true, userInvocable: true };
const resourceBase = { kind: 'directory', path: fileURLToPath(SKILL_DIRECTORY) };
const candidate = {
  name,
  description,
  invocation,
  provider: PROVIDER_NAME,
  source: 'bundled',
  resourceBase,
  rank: SKILL_RANK,
  locator: SKILL_FILE,
};
const skill = {
  name,
  description,
  invocation,
  provider: PROVIDER_NAME,
  source: 'bundled',
  resourceBase,
  path: fileURLToPath(SKILL_FILE),
  content,
};

const provider = {
  name: PROVIDER_NAME,
  list: async () => [candidate],
  get: async () => skill,
};

/** Service required to publish the skill catalog. */
export const inject = ['skills'];

/**
 * Register the packaged skill provider on the Harness skill registry.
 * @param {import('@deepseek-ai/cordis').Context} ctx - activating plugin context.
 */
export function apply(ctx) {
  ctx.skills.registerProvider(() => provider);
}
