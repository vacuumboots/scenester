/**
 * The JSON API call: one fetch, one status check, the parsed body.
 *
 * Every endpoint answers JSON, and the callers that await a response all want
 * the same three lines (`fetch`, `if (!resp.ok) throw`, `resp.json()`). Those
 * lines live here so the error message is one string. Endpoints that answer a
 * typed failure differently (the clips gallery returns early, deleteClip names
 * the HTTP status in the UI, the PIN poll reads the body on every status) keep
 * their own fetch: this is the shared path, not a wrapper everything must use.
 */
export async function apiJson(url, options) {
  const resp = await fetch(url, options);
  if (!resp.ok) throw new Error("HTTP " + resp.status);
  return resp.json();
}
