// Read-only installer preflight. Load no package code (including dependency code).
import { createHash } from "node:crypto";
import { accessSync, closeSync, constants, fstatSync, lstatSync, openSync, readFileSync,
  readdirSync, realpathSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const PIN = "npm:@tintinweb/pi-subagents@0.26.3";
// From the approved npm release. Digest sorted POSIX paths as
// path + NUL + hex(SHA-256 of bytes) + LF, including package.json and all of src/.
const APPROVED_RUNTIMES = [
  "3b674dd780b75d45ff4601a027d720aaeb0b1510fe0ac3e1d3e6d49d88a33c20",  // npm, shasum a47d3013…
  "2b25fe2978955fff3897d91e4365378690c70de80934426060117090d1405709",  // the owner's build: npm + panel-visibility events
];
const ENTRY = "src/index.ts";

function sourceFiles(root, path) {
  const info = lstatSync(join(root, path));
  if (info.isFile()) return [path];
  if (!info.isDirectory()) throw new Error("Unsafe factory payload leaf");
  return readdirSync(join(root, path)).flatMap(name => sourceFiles(root, `${path}/${name}`));
}

function fileHash(path) {
  const fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const info = fstatSync(fd);
    if (!info.isFile() || info.size > 2 * 1024 * 1024) throw new Error("Invalid factory payload file");
    return createHash("sha256").update(readFileSync(fd)).digest("hex");
  } finally {
    closeSync(fd);
  }
}

function approvedPackage(path, pin) {
  if (pin !== PIN) return false;
  const root = realpathSync(path);
  const payload = createHash("sha256");
  for (const leaf of ["package.json", ...sourceFiles(root, "src").sort()]) {
    payload.update(`${leaf}\0${fileHash(join(root, leaf))}\n`);
  }
  if (!APPROVED_RUNTIMES.includes(payload.digest("hex"))) return false;

  // Check that the direct non-SDK runtime imports at least resolve from the
  // genuine entry. SDK aliases, compatibility and activation belong to Pi.
  const resolve = createRequire(join(root, ENTRY)).resolve;
  return ["ajv", "croner", "nanoid", "typebox"].every(name => {
    const entry = resolve(name);
    const info = statSync(entry);
    accessSync(entry, constants.R_OK);
    return info.isFile() && info.size > 0;
  });
}

try {
  if (!approvedPackage(process.argv[2], process.argv[3])) process.exitCode = 1;
} catch {
  process.exitCode = 1;
}
