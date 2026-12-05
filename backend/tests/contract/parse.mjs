// Runs main's frontend parsers (frontend/src/api/*.ts) on backend responses, so tests prove
// that main's UI accepts exactly what this backend returns. Input: JSON file of calls.
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';

const calls = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const api = resolve(import.meta.dirname, '../../../frontend/src/api');
const out = [];
for (const {module, fn, args} of calls) {
  try {
    const mod = await import(pathToFileURL(resolve(api, module + '.ts')).href);
    out.push({ok: true, value: await mod[fn](...args)});
  } catch (error) {
    out.push({ok: false, error: `${error?.code ?? ''} ${error?.message ?? error}`.trim()});
  }
}
process.stdout.write(JSON.stringify(out));
