/**
 * Canonical IP spelling, matching Python's ipaddress `.compressed` form.
 *
 * Topology node IDs come from Elasticsearch ip-typed fields and are therefore
 * canonical (compressed, lowercase IPv6). Endpoint `src`/`dest` values keep the
 * producer's stored spelling (for example uncompressed IPv6), so any comparison
 * between the two must canonicalize both sides first.
 */
export function canonicalIp(value: string | null | undefined): string {
  if (!value) return "";
  const text = value.trim();
  if (!text.includes(":")) return text; // IPv4 (or a non-IP label) is already canonical
  if (text.includes(".")) return text.toLowerCase(); // embedded IPv4 forms: compare as-is

  const halves = text.toLowerCase().split("::");
  if (halves.length > 2) return text.toLowerCase();
  const head = halves[0] ? halves[0].split(":") : [];
  const tail = halves.length === 2 && halves[1] ? halves[1].split(":") : [];
  const missing = 8 - head.length - tail.length;
  if (halves.length === 1 ? head.length !== 8 : missing < 1) return text.toLowerCase();

  const groups = [...head, ...Array(halves.length === 2 ? missing : 0).fill("0"), ...tail];
  if (groups.length !== 8 || groups.some((group) => !/^[0-9a-f]{1,4}$/.test(group))) {
    return text.toLowerCase();
  }
  const normalized = groups.map((group) => Number.parseInt(group, 16).toString(16));

  // Longest run of two or more zero groups (first wins on ties) becomes "::".
  let bestStart = -1;
  let bestLength = 0;
  for (let index = 0; index < 8; ) {
    if (normalized[index] !== "0") {
      index += 1;
      continue;
    }
    let end = index;
    while (end < 8 && normalized[end] === "0") end += 1;
    if (end - index > bestLength) {
      bestStart = index;
      bestLength = end - index;
    }
    index = end;
  }
  if (bestLength < 2) return normalized.join(":");
  const left = normalized.slice(0, bestStart).join(":");
  const right = normalized.slice(bestStart + bestLength).join(":");
  return `${left}::${right}`;
}

export function sameIp(a: string | null | undefined, b: string | null | undefined): boolean {
  return Boolean(a) && Boolean(b) && canonicalIp(a) === canonicalIp(b);
}
