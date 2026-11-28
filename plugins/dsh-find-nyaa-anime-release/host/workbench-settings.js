import { readFile, mkdir, writeFile, rename } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import path from 'node:path';
export const defaults = { syncMode: 'checkin', subtitle: 'prefer', tier: 'browse', allowUpward: true, allowDowngrade: false };
const target = file => file.replace(/\.json$/u, '.workbench.json');
export async function preferences(file) {
  try { return { ...defaults, ...JSON.parse(await readFile(target(file), 'utf8')) }; }
  catch (e) { if (e.code === 'ENOENT') return {...defaults}; throw e; }
}
export async function savePreferences(file, values) {
  const choices = {autoSubmit:[true,false],syncMode:['checkin','delivery','read'],subtitle:['required','prefer','any'],tier:['browse','watch','premium'],allowUpward:[true,false],allowDowngrade:[true,false]};
  if (!values || !Object.entries(values).every(([k,v]) => choices[k]?.includes(v))) throw Object.assign(new Error('invalid_request'),{code:'invalid_request'});
  const next={...await preferences(file),...values}, tmp=target(file)+'.'+randomUUID();
  await mkdir(path.dirname(file),{recursive:true}); await writeFile(tmp,JSON.stringify(next)); await rename(tmp,target(file)); return next;
}
