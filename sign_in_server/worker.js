// Patrick's sign-in server: keeps the secrets of the apps Patricks sign in through.
//
// Some services only give a token to an app that proves itself with a secret. A Patrick is open
// source and sits in someone's home, so it cannot keep one. The secret stays here instead:
//   GET  /authorize/<service>  sends the phone to the service's sign-in page
//   GET  /callback             the service sends the phone back here; it goes on to the Patrick with a signed code
//   POST /token/<service>      a Patrick trades that code, or a refresh token, for tokens
//   GET  /bounce               for services that need no secret but an https address: passes the phone on
//   GET  /clients/<name>.json  the public document that is the app for services that take one
// Nothing is stored: tokens pass through and are forgotten.
//
// Set with "wrangler secret put", never in a file: <SERVICE>_CLIENT_ID and <SERVICE>_CLIENT_SECRET per
// service, and SIGN_IN_CODE_SIGNING_KEY, which signs the code the phone carries to the Patrick.

import { CLIENT_DOCUMENTS, SERVICES } from "./services.js";

const SIGNED_CODE_SECONDS = 600;
const PATRICK_PORT = "8065";
const PRIVATE_ADDRESS = /^(10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)$/;

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const [, route, name] = url.pathname.split("/");
    try {
      if (request.method === "GET" && route === "authorize") return await authorize(url, name, env);
      if (request.method === "GET" && route === "callback") return await callback(url, env);
      if (request.method === "GET" && route === "bounce") return bounce(url);
      if (request.method === "GET" && route === "clients") return clientDocument(url, name);
      if (request.method === "POST" && route === "token") return await token(request, url, name, env);
    } catch (error) {
      if (error instanceof Refusal) return text(error.status, error.message);
      throw error;
    }
    return text(404, "Patrick's sign-in server. Nothing to see here.");
  },
};

class Refusal extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// The service, with this app's ID and secret. Refused when either is missing: no fallback.
function resolveService(name, env) {
  const service = SERVICES[name];
  const prefix = String(name).toUpperCase().replaceAll("-", "_");
  const clientId = env[`${prefix}_CLIENT_ID`], clientSecret = env[`${prefix}_CLIENT_SECRET`];
  if (!service || !clientId || !clientSecret) throw new Refusal(404, `${name} is not set up on this sign-in server.`);
  if (!env.SIGN_IN_CODE_SIGNING_KEY) throw new Refusal(500, "SIGN_IN_CODE_SIGNING_KEY is missing on this sign-in server.");
  return { ...service, clientId, clientSecret };
}

// A Patrick's own callback: plain http on a home network, never an address on the internet.
function resolvePatrickCallback(address) {
  let url;
  try {
    url = new URL(address);
  } catch {
    throw new Refusal(400, "The return address is not an address.");
  }
  const allowed = url.protocol === "http:" && PRIVATE_ADDRESS.test(url.hostname) && url.port === PATRICK_PORT
    && url.pathname === "/callback" && !url.search && !url.hash && !url.username;
  if (!allowed) throw new Refusal(400, "The return address is not a Patrick on a home network.");
  return url;
}

async function authorize(url, name, env) {
  const service = resolveService(name, env);
  const patrick = resolvePatrickCallback(url.searchParams.get("return"));
  const state = url.searchParams.get("state"), challenge = url.searchParams.get("code_challenge");
  if (!state || !challenge) throw new Refusal(400, "state and code_challenge are needed.");
  const signIn = new URL(service.authorize_url);
  for (const [key, value] of Object.entries({
    client_id: service.clientId, redirect_uri: `${url.origin}/callback`, response_type: "code", scope: service.scopes,
    state: encode({ service: name, return: patrick.href, state, challenge }), ...service.authorize_parameters,
  })) signIn.searchParams.set(key, value);
  return Response.redirect(signIn.href, 302);
}

// The service's code only works with the secret, so it never leaves in the clear: the Patrick gets it
// signed together with its own challenge, and only the Patrick that started the sign-in can trade it.
async function callback(url, env) {
  const carried = decode(url.searchParams.get("state"));
  const patrick = resolvePatrickCallback(carried.return);
  resolveService(carried.service, env);
  patrick.searchParams.set("state", carried.state);
  const code = url.searchParams.get("code");
  if (code) {
    const expires = Math.floor(Date.now() / 1000) + SIGNED_CODE_SECONDS;
    const payload = encode({ service: carried.service, code, challenge: carried.challenge, expires });
    patrick.searchParams.set("code", `${payload}.${await sign(env.SIGN_IN_CODE_SIGNING_KEY, payload)}`);
  } else {
    patrick.searchParams.set("error", url.searchParams.get("error") || "no code came back");
  }
  return Response.redirect(patrick.href, 302);
}

// For a service that needs no secret: its code is useless without the verifier the Patrick kept.
function bounce(url) {
  const carried = decode(url.searchParams.get("state"));
  const patrick = resolvePatrickCallback(carried.return);
  patrick.searchParams.set("state", carried.state);
  for (const key of ["code", "error"]) {
    if (url.searchParams.get(key)) patrick.searchParams.set(key, url.searchParams.get(key));
  }
  return Response.redirect(patrick.href, 302);
}

function clientDocument(url, file) {
  const document = CLIENT_DOCUMENTS[String(file).replace(/\.json$/, "")];
  if (!document || !String(file).endsWith(".json")) throw new Refusal(404, "No such app.");
  // The document's own address is the app's ID; sign-ins return through the bounce.
  const body = { client_id: `${url.origin}${url.pathname}`, redirect_uris: [`${url.origin}/bounce`], ...document };
  return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
}

async function token(request, url, name, env) {
  const service = resolveService(name, env);
  const asked = new URLSearchParams(await request.text());
  const form = new URLSearchParams(service.token_parameters);
  if (asked.get("grant_type") === "authorization_code") {
    const [payload, signature] = String(asked.get("code")).split(".");
    if (!payload || !signature || !(await verify(env.SIGN_IN_CODE_SIGNING_KEY, payload, signature))) throw new Refusal(400, "This code did not come from this sign-in server.");
    const signed = decode(payload);
    if (signed.service !== name || signed.expires < Date.now() / 1000) throw new Refusal(400, "This code is for another service or too old.");
    if ((await challengeOf(asked.get("code_verifier") || "")) !== signed.challenge) throw new Refusal(400, "This code belongs to another Patrick.");
    form.set("grant_type", "authorization_code");
    form.set("code", signed.code);
    form.set("redirect_uri", `${url.origin}/callback`);
  } else if (asked.get("grant_type") === "refresh_token" && asked.get("refresh_token")) {
    form.set("grant_type", "refresh_token");
    form.set("refresh_token", asked.get("refresh_token"));
  } else {
    throw new Refusal(400, "grant_type must be authorization_code or refresh_token.");
  }
  const headers = { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" };
  if (service.client_authentication === "basic") {
    headers.Authorization = `Basic ${btoa(`${service.clientId}:${service.clientSecret}`)}`;
  } else {
    form.set("client_id", service.clientId);
    form.set("client_secret", service.clientSecret);
  }
  const answer = await fetch(service.token_url, { method: "POST", headers, body: form });
  let tokens = await answer.json().catch(() => ({}));
  // Some services wrap the tokens: {"status": 0, "body": {...}}.
  if (service.answer_field) tokens = tokens[service.answer_field] || {};
  const status = tokens.access_token ? 200 : answer.ok ? 502 : answer.status;
  return new Response(JSON.stringify(tokens.access_token ? tokens : { error: "the service gave no token" }), { status, headers: { "Content-Type": "application/json" } });
}

function text(status, message) {
  return new Response(message, { status, headers: { "Content-Type": "text/plain; charset=utf-8" } });
}

function encode(value) {
  return base64url(new TextEncoder().encode(JSON.stringify(value)));
}

function decode(encoded) {
  try {
    const bytes = Uint8Array.from(atob(String(encoded).replaceAll("-", "+").replaceAll("_", "/")), (character) => character.charCodeAt(0));
    return JSON.parse(new TextDecoder().decode(bytes));
  } catch {
    throw new Refusal(400, "This sign-in did not start at a Patrick.");
  }
}

function base64url(bytes) {
  return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}

async function signingKey(key) {
  return crypto.subtle.importKey("raw", new TextEncoder().encode(key), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
}

async function sign(key, payload) {
  return base64url(new Uint8Array(await crypto.subtle.sign("HMAC", await signingKey(key), new TextEncoder().encode(payload))));
}

async function verify(key, payload, signature) {
  let bytes;
  try {
    bytes = Uint8Array.from(atob(signature.replaceAll("-", "+").replaceAll("_", "/")), (character) => character.charCodeAt(0));
  } catch {
    return false;
  }
  return crypto.subtle.verify("HMAC", await signingKey(key), bytes, new TextEncoder().encode(payload));
}

// The PKCE challenge of a verifier (RFC 7636, S256).
async function challengeOf(verifier) {
  return base64url(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier))));
}
