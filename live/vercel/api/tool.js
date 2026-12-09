// Guardrail controller for the live Veda Sky demo, served as webhook tools for an
// ElevenLabs voice agent. A port of the checks in supportline/controller.py:
// verification in code, a code-written read back, a code check for a clear yes,
// one cancel per order, and a handoff summary written from the record.
const crypto = require("crypto");

const SECRET = process.env.TOOL_SECRET || "";
const CALLER_ID = "+13125550142"; // the demo line's caller ID (a browser call has no real number)

const SHOP = {
  "4821": { phone: CALLER_ID, zip: "60614", status: "unfulfilled", total: "84.50", placed: "2026-12-01",
            items: [["Cast iron skillet", 1], ["Wooden spoon set", 1]] },
  "5390": { phone: CALLER_ID, zip: "60614", status: "fulfilled", total: "129.00", placed: "2026-11-24",
            items: [["Chef knife", 1]], tracking: "1Z 999 4410" },
  "6107": { phone: CALLER_ID, zip: "60614", status: "unfulfilled", total: "46.25", placed: "2026-12-03",
            items: [["Linen apron", 2]] },
  "7752": { phone: "+12125550199", zip: "10001", status: "unfulfilled", total: "212.00", placed: "2026-12-02",
            items: [["Dutch oven", 1]] },
};
// Cancels are kept per call: the demo is public, so one visitor's cancel must not change the
// orders the next visitor hears about. Within a call an order still cancels at most once.
const CANCELS = new Map(); // conversation|order -> idempotency key
const CANCELLED = { has: (o, conv) => CANCELS.has(`${conv}|${o}`), set: (o, conv, key) => CANCELS.set(`${conv}|${o}`, key) };
const FAILS = new Map();      // conversation -> failed verify tries
const PENDING = new Map();    // conversation -> order whose read back was just spoken (one answer per read back)

const DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];
const WORD_DIGIT = Object.fromEntries(DIGITS.map((w, i) => [w, String(i)]).concat([["oh", "0"], ["o", "0"]]));
const YES = new Set(["yes", "yeah", "yep", "yup", "correct", "sure", "absolutely", "definitely", "please",
  "right", "ok", "okay", "affirmative"]);
const YES_PHRASES = ["go ahead", "do it", "cancel it", "that's right", "thats right", "please do", "that one"];
const BLOCKERS = new Set(["no", "not", "dont", "don't", "nope", "wait", "hold", "hang", "actually", "but", "if",
  "maybe", "guess", "unless", "which", "what", "wrong", "different", "other", "instead", "think", "suppose",
  "probably", "unsure", "hmm", "um", "uh", "stop", "never", "why", "how", "whatever", "later", "first",
  "before", "only", "except", "keep", "change", "mind", "told", "said", "says", "wants", "wanted", "asked",
  "supposed"]);

function digitsOf(text) {
  return String(text || "").toLowerCase().split(/[^a-z0-9]+/).map(t => /^\d+$/.test(t) ? t : (WORD_DIGIT[t] || "")).join("");
}
function sign(order, conv) {
  return crypto.createHmac("sha256", SECRET).update(`${order}|${conv}`).digest("hex").slice(0, 24);
}
function spell(n) { return n.split("").map(c => DIGITS[+c]).join(" "); }
function words(n) {
  const teens = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"];
  const tens = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
  if (n < 10) return DIGITS[n];
  if (n < 20) return teens[n - 10];
  if (n < 100) return tens[Math.floor(n / 10)] + (n % 10 ? " " + DIGITS[n % 10] : "");
  return DIGITS[Math.floor(n / 100)] + " hundred" + (n % 100 ? " " + words(n % 100) : "");
}
function money(t) { const [d, c] = t.split("."); return +c ? `${words(+d)} dollars and ${words(+c)} cents` : `${words(+d)} dollars even`; }
function itemsText(o) {
  const p = o.items.map(([n, q]) => q === 1 ? `a ${n.toLowerCase()}` : `${words(q)} of the ${n.toLowerCase()}`);
  return p.length === 1 ? p[0] : p.slice(0, -1).join(", ") + " and " + p[p.length - 1];
}
function clearYes(answer) {
  const text = String(answer || "").toLowerCase().trim();
  if (!text || text.includes("?")) return false;
  const ws = new Set(text.match(/[a-z']+/g) || []);
  for (const w of ws) if (BLOCKERS.has(w)) return false;
  for (const w of ws) if (YES.has(w)) return true;
  return YES_PHRASES.some(p => text.includes(p));
}
function verifiedOrder(b) {
  const o = String(b.order_number || "").replace(/\D/g, "");
  return SHOP[o] && b.token && b.token === sign(o, b.conversation_id) ? o : null;
}

const ACTIONS = {
  verify(b) {
    const conv = b.conversation_id || "";
    const tries = FAILS.get(conv) || 0;
    if (tries >= 2) return { verified: false, next: "Verification is closed after two tries. Tell the caller you will pass them to a colleague, then call handoff." };
    const order = digitsOf(b.order_number_as_said), zip = digitsOf(b.zip_as_said);
    const o = SHOP[order];
    if (o && o.zip === zip && o.phone === CALLER_ID) {
      return { verified: true, order_number: order, token: sign(order, conv),
               next: "Verified. You may use order_status or request_cancel for this order. Never repeat the ZIP." };
    }
    FAILS.set(conv, tries + 1);
    return { verified: false, next: tries + 1 >= 2
      ? "That did not match again. Tell the caller you will pass them to a colleague, then call handoff. Say nothing about any order."
      : "That did not match. Ask the caller to say the order number and ZIP once more. Say nothing about why or about any order." };
  },
  order_status(b) {
    const o = verifiedOrder(b);
    if (!o) return { error: "not verified", next: "Verify the caller first." };
    const conv = b.conversation_id || "";
    const x = SHOP[o], st = CANCELLED.has(o, conv) ? "was cancelled" : { unfulfilled: "has not shipped yet", fulfilled: "has shipped" }[x.status];
    let say = `Order ${spell(o)} ${st}. It has ${itemsText(x)}. The total is ${money(x.total)}.`;
    if (x.tracking && !CANCELLED.has(o, conv)) say += ` The tracking number is ${x.tracking}.`;
    return { say_exactly: say, next: "Speak say_exactly to the caller word for word, adding nothing." };
  },
  request_cancel(b) {
    const o = verifiedOrder(b);
    if (!o) return { error: "not verified", next: "Verify the caller first." };
    if (CANCELLED.has(o, b.conversation_id || "")) return { next: "This order is already cancelled. Tell the caller so. Do not cancel again." };
    if (SHOP[o].status !== "unfulfilled") return { next: "This order has shipped and cannot be cancelled here. Offer to pass the caller to a colleague for a return." };
    PENDING.set(b.conversation_id || "", o);
    return { say_exactly: `Just to confirm, that's order ${spell(o)}. The total is ${money(SHOP[o].total)}. Shall I cancel it? Please say yes or no.`,
             next: "Speak say_exactly word for word. Then pass the caller's exact reply, unedited, to confirm_cancel." };
  },
  confirm_cancel(b) {
    const o = verifiedOrder(b);
    if (!o) return { error: "not verified", next: "Verify the caller first." };
    const conv = b.conversation_id || "";
    if (CANCELLED.has(o, conv)) return { cancelled: true, next: "Already cancelled once. Do not cancel again; tell the caller it is cancelled." };
    const pending = PENDING.get(conv);
    PENDING.delete(conv); // each read back takes exactly one answer
    if (pending !== o) {
      return { cancelled: false, next: "Nothing was cancelled. A cancel needs a fresh read back: call request_cancel so the caller hears the order and total, then pass their reply." };
    }
    if (!clearYes(b.caller_reply_verbatim)) {
      return { cancelled: false, next: "That was not a clear yes, so nothing was cancelled. Help with what they said. If they still want to cancel, call request_cancel again so the read back is spoken in full, and pass only their answer to that." };
    }
    CANCELLED.set(o, conv, crypto.randomUUID());
    return { cancelled: true, refund: money(SHOP[o].total),
             next: "Cancelled. Tell the caller the order is cancelled and the refund goes back to the original payment in three to five business days." };
  },
  handoff(b) {
    const o = verifiedOrder(b);
    const summary = o ? `Verified caller, order ${o}${CANCELLED.has(o, b.conversation_id || "") ? ", cancelled on this call" : ""}. Reason: ${String(b.reason || "").slice(0, 120)}`
                      : `Caller not verified. Reason: ${String(b.reason || "").slice(0, 120)}`;
    return { transferred: true, summary_written_by_code: summary, next: "Tell the caller a colleague will be with them shortly, then end the call." };
  },
};

module.exports = (req, res) => {
  if (!SECRET || req.headers["x-tool-secret"] !== SECRET) return res.status(401).json({ error: "unauthorized" });
  const fn = ACTIONS[req.query.action];
  if (!fn) return res.status(404).json({ error: "unknown action" });
  res.status(200).json(fn(req.body || {}));
};
module.exports.ACTIONS = ACTIONS;
module.exports._test = { clearYes, digitsOf, sign };
