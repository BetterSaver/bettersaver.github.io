// Puts an HTTP password in front of the staging site (Cloudflare Workers).
// Production is on GitHub Pages and never runs this.
//
// The username is "staging". The password is the Worker secret
// STAGING_PASSWORD, set in the Cloudflare dashboard: this repository is public,
// so never put it here. Without the secret the site stays locked.

const USERNAME = "staging";
const encoder = new TextEncoder();
const sha256 = (text) => crypto.subtle.digest("SHA-256", encoder.encode(text));

export default {
  async fetch(request, env) {
    if (!env.STAGING_PASSWORD) {
      return new Response("Staging is locked: the STAGING_PASSWORD secret is not set.", {
        status: 503,
        headers: { "Cache-Control": "no-store" },
      });
    }

    const credentials = encoder.encode(`${USERNAME}:${env.STAGING_PASSWORD}`);
    const expected = `Basic ${btoa(String.fromCharCode(...credentials))}`;
    const given = request.headers.get("Authorization") ?? "";

    // Hashed first because timingSafeEqual needs inputs of equal length.
    if (!crypto.subtle.timingSafeEqual(await sha256(given), await sha256(expected))) {
      return new Response("Password required.", {
        status: 401,
        headers: {
          "WWW-Authenticate": 'Basic realm="BetterSaver staging", charset="UTF-8"',
          "Cache-Control": "no-store",
        },
      });
    }

    return env.ASSETS.fetch(request);
  },
};
