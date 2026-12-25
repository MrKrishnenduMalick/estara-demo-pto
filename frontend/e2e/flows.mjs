// The journeys a customer pays for, in a real browser against the real server.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium } from "playwright";

const URL_ = process.env.E2E_URL ?? "http://localhost:3000", SHOTS = process.env.E2E_SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });
const problems = [];
async function person(viewport = { width: 1360, height: 860 }) {
  const ctx = await browser.newContext({ viewport, timezoneId: "America/New_York" }); // not the workspace's zone, on purpose
  const p = await ctx.newPage();
  p.setDefaultTimeout(9000);
  p.on("console", (m) => { if (m.type() === "error" && !/40[1349]|422/.test(m.text())) problems.push(`${p.url()}: ${m.text()}`); });
  p.on("pageerror", (e) => problems.push(`${p.url()}: ${e.message}`));
  p.on("response", (r) => { if (r.status() >= 500) problems.push(`${r.status()} ${r.url()}`); });
  return p;
}
let failed = 0;
async function step(name, fn) { try { await fn(); console.log(`ok    ${name}`); } catch (e) { failed++; console.log(`FAIL  ${name}\n      ${String(e.message).split("\n").slice(0, 6).join("\n      ")}`); if (SHOTS) await o.screenshot({ path: `${SHOTS}/FAIL-${name.replace(/\W+/g, "-")}.png` }).catch(() => {}); } }
const signup = async (p, email, name) => { await p.getByLabel("Full name").fill(name); await p.getByLabel("Email").fill(email); await p.getByLabel(/^Password/).fill("a long safe password"); await p.getByRole("button", { name: "Create account" }).click(); };
const dlg = (p) => p.getByRole("dialog");
const f = (p, label) => dlg(p).getByLabel(label, { exact: false }).first();

const o = await person();
await step("sign up and create a workspace", async () => {
  await o.goto(`${URL_}/leads`); await o.waitForURL(/login\?next/);
  await o.getByRole("link", { name: "Create an account" }).click(); await signup(o, "boss@example.com", "Asha Roy");
  await o.getByLabel("Business name").fill("Lake Homes"); await o.getByRole("button", { name: "Create workspace" }).click();
  await o.getByRole("heading", { name: "Hello, Asha" }).waitFor();
  const c = await o.context().cookies(); assert(c.filter((x) => /estara_(at|rt)/.test(x.name)).every((x) => x.httpOnly), "tokens must not be readable by scripts");
  assert(!(await o.evaluate(() => JSON.stringify(localStorage) + document.cookie)).includes("eyJ"));
});
await step("add an AI key and test it", async () => {
  await o.goto(`${URL_}/models`); await o.getByRole("button", { name: "Add key" }).first().click();
  await f(o, "Provider").selectOption("groq"); await f(o, "Name").fill("Groq main"); await f(o, "API key").fill("gsk_browser_test_1234"); await f(o, "Models, best first").fill("openai/gpt-oss-120b"); await dlg(o).getByRole("button", { name: "Save key" }).click();
  await o.getByText("key …1234").waitFor(); assert(!(await o.content()).includes("gsk_browser")); await o.getByRole("button", { name: "Test", exact: true }).click(); await o.getByText(/openai\/gpt-oss-120b: answered/).waitFor();
});
await step("add a home to the inventory", async () => {
  await o.goto(`${URL_}/inventory`); await o.getByRole("button", { name: "Add home" }).first().click();
  await f(o, "Your code").fill("LV-1"); await dlg(o).getByLabel("Name *").fill("Lake View 1"); await f(o, "Type").selectOption("apartment"); await f(o, "City").fill("Kolkata"); await f(o, "Area").fill("New Town"); await f(o, "Price").fill("8500000"); await f(o, "Bedrooms").fill("3");
  await dlg(o).getByRole("button", { name: "Add home" }).click(); await o.getByText("₹85 lakh").waitFor();
});
await step("create an agent and talk to it; a made-up discount is never shown", async () => {
  await o.goto(`${URL_}/agents`); await o.getByRole("button", { name: "Add voice agent" }).first().click();
  await f(o, "Name").fill("Riya"); await f(o, "First words").fill("Hello, this is Riya, the digital assistant at Lake Homes."); await dlg(o).getByRole("button", { name: "Add voice agent" }).click();
  await o.getByRole("button", { name: "Riya" }).click(); await o.getByRole("button", { name: "Start a chat" }).click(); await o.getByText(/I'm an AI assistant.*Hello, this is Riya/).waitFor();
  const say = async (t) => { await o.getByLabel("Message").fill(t); await o.getByRole("button", { name: "Send" }).click(); };
  await say("I want a flat in Kolkata under 90 lakh"); await o.getByText("Lake View 1 is 85 lakh rupees with 3 BHK.").waitFor();
  await say("Can I get a discount?"); await o.getByText("I can ask a colleague").waitFor(); assert(!(await o.content()).includes("special discount of 10%"));
  await o.getByRole("link", { name: "Details" }).click(); await o.getByText("₹").first().waitFor().catch(() => {}); await o.getByRole("tab", { name: "Stopped (1)" }).click(); await o.getByText("special discount of 10%").waitFor(); await o.getByRole("tab", { name: /Actions \(3\)/ }).click();
});
await step("add a contact, match a property, ask for a visit, confirm it and assign a salesperson", async () => {
  await o.goto(`${URL_}/contacts`); await o.getByRole("button", { name: "Add contact" }).first().click();
  await f(o, "Name").fill("Rahul Sen"); await f(o, "Phone").fill("9830012345"); await f(o, "Create a lead from").selectOption("manual"); await dlg(o).getByRole("button", { name: "Add contact" }).click();
  await o.getByRole("heading", { name: "Rahul Sen" }).waitFor(); await o.getByText("+919830012345").waitFor(); await o.getByRole("link", { name: /Enquiry from Rahul/ }).click();
  await o.getByRole("button", { name: "Change" }).click(); await f(o, "Bedrooms").fill("3"); await f(o, "Cities").fill("Kolkata"); await f(o, "Budget (INR)").fill("9000000"); await dlg(o).getByRole("button", { name: "Save and match" }).click();
  await o.getByText("Fits: within budget, 3 BHK").waitFor(); await o.getByRole("button", { name: "Ask for visit" }).click(); await dlg(o).getByRole("listitem").first().getByRole("button").click();
  await o.goto(`${URL_}/site-visits`); await o.getByRole("button", { name: "Lake View 1" }).click(); await dlg(o).getByRole("button", { name: "Confirm" }).click(); await dlg(o).getByText("Confirmed").first().waitFor(); await dlg(o).getByLabel("Salesperson").selectOption({ label: "Asha Roy" }); await o.getByText("Salesperson saved").waitFor();
  const shown = await dlg(o).locator("dd").nth(1).innerText(); assert.match(shown, /(1[1-2]|[1-5]):00\s?(am|pm)/i, `visit shown in the workspace's time zone, got ${shown}`);
});
await step("knowledge is used only after approval", async () => {
  await o.goto(`${URL_}/knowledge`); await o.getByRole("button", { name: "Add knowledge" }).click(); await f(o, "From").selectOption("text"); await f(o, "Title").fill("Fees"); await dlg(o).locator("textarea").fill("# Booking\nThe booking amount is 2 lakh and it is refundable within 15 days."); await dlg(o).getByRole("button", { name: "Add", exact: true }).click();
  await dlg(o).getByRole("button", { name: "Approve" }).waitFor(); const q = await person(); await q.context().addCookies(await o.context().cookies()); await q.goto(`${URL_}/knowledge/test`);
  const ask = async () => { await q.getByLabel("Question").fill("Is the booking amount refundable?"); await q.getByRole("button", { name: "Search" }).click(); };
  await ask(); await q.getByText("Nothing approved covers this").waitFor(); await dlg(o).getByRole("button", { name: "Approve" }).click(); await dlg(o).getByText("Live").waitFor(); await ask(); await q.getByText("refundable within 15 days").waitFor(); await q.close();
});
await step("add a deal and move it; losing one needs a reason", async () => {
  await o.goto(`${URL_}/contacts`); await o.getByRole("button", { name: "Rahul Sen" }).click(); await o.getByRole("button", { name: "Add deal" }).click(); await f(o, "Value").fill("8500000"); await dlg(o).getByRole("button", { name: "Add deal" }).click(); await o.getByText("New enquiry, ₹85 lakh").waitFor();
  await o.goto(`${URL_}/pipeline`); const s = o.getByLabel("Move Rahul Sen"); await s.selectOption({ label: "Lost" }); await dlg(o).getByLabel("Why?").fill("Bought elsewhere"); await dlg(o).getByRole("button", { name: "Move to Lost" }).click(); await o.getByRole("region", { name: "Lost" }).getByText("Bought elsewhere").waitFor(); await s.selectOption({ label: "Won" }); await o.getByRole("region", { name: "Won" }).getByText("Rahul Sen").first().waitFor();
});
await step("an invited agent sees only their own customers", async () => {
  await o.goto(`${URL_}/team`); await o.getByRole("button", { name: "Invite" }).click(); await f(o, "Email").fill("agent@example.com"); await dlg(o).getByRole("button", { name: "Create invitation" }).click(); const link = await dlg(o).locator("code").innerText();
  const a = await person(); await a.goto(link.replace("http://localhost:3000", URL_)); await a.getByRole("link", { name: "Create an account" }).click(); await signup(a, "agent@example.com", "Bina Agent"); await a.getByRole("button", { name: "Accept invitation" }).click(); await a.getByRole("heading", { name: "Hello, Bina" }).waitFor();
  assert.equal(await a.getByRole("link", { name: "Settings" }).count(), 1); assert.equal(await a.getByRole("link", { name: "Integrations" }).count(), 0); assert.equal(await a.getByRole("link", { name: "AI models" }).count(), 0);
  await a.goto(`${URL_}/contacts`); await a.getByRole("button", { name: "Add contact" }).first().click(); await f(a, "Name").fill("Bina's customer"); await f(a, "Phone").fill("9830077777"); await dlg(a).getByRole("button", { name: "Add contact" }).click(); await a.getByRole("heading", { name: "Bina's customer" }).waitFor(); await a.goto(`${URL_}/integrations`); await a.getByText("You don't have access to this").first().waitFor(); await a.close();
});
await step("connect a provider; its secret never comes back", async () => {
  await o.goto(`${URL_}/integrations`); await o.getByLabel("Connect telephony").selectOption("vobiz"); await f(o, "Auth id").fill("MA_12345678"); await f(o, "Auth token").fill("very-secret-token"); await dlg(o).getByRole("button", { name: "Connect" }).click(); await o.getByText("Answer address (POST)").waitFor(); assert(!(await o.content()).includes("very-secret-token"));
  await o.goto(`${URL_}/numbers`); await o.getByRole("button", { name: "Add number" }).first().click(); await f(o, "Number with country").fill("+91 33 4500 1234"); await f(o, "Telephony connection").selectOption({ label: "Vobiz, default" }); await f(o, "Agent that answers").selectOption({ label: "Riya" }); await dlg(o).getByRole("button", { name: "Add number" }).click(); await o.getByText("+913345001234").waitFor();
});
await step("an incoming call is answered, and its caller, lead and missed-call task appear", async () => {
  await o.goto(`${URL_}/integrations`); const url = (await o.locator("code", { hasText: "/answer" }).innerText()).trim();
  const ring = async (u, d) => (await fetch(u, { method: "POST", body: new URLSearchParams(d) })).text();
  assert.match(await ring(url, { CallUUID: "e2e-1", From: "+919840012345", To: "913345001234", Event: "StartApp", Direction: "inbound" }), /<Stream/);
  await o.goto(`${URL_}/`); await o.getByText("1 of 1 voice line in use").waitFor();
  assert.match(await ring(url, { CallUUID: "e2e-2", From: "+919840054321", To: "913345001234", Event: "StartApp", Direction: "inbound" }), /Please hold/);
  for (const id of ["e2e-1", "e2e-2"]) await ring(url.replace("/answer", "/status"), { CallUUID: id, Event: "Hangup", Status: "completed", Duration: "5", timestamp: id });
  await o.goto(`${URL_}/calls`); await o.getByRole("button", { name: "+919840012345" }).waitFor(); await o.goto(`${URL_}/leads`); await o.getByRole("cell", { name: "Inbound call" }).first().waitFor(); await o.goto(`${URL_}/tasks`); await o.getByText("Call back: missed or dropped call").first().waitFor();
  await o.goto(`${URL_}/follow-up`); await o.getByRole("cell", { name: "Missed call" }).first().waitFor();
});
await step("a message template is used only after approval", async () => {
  await o.goto(`${URL_}/follow-up`); await o.getByRole("tab", { name: "Message templates" }).click(); await o.getByRole("button", { name: "Add template" }).first().click();
  await f(o, "Name").fill("After a call"); await f(o, "By").selectOption("email"); await f(o, "Sent after").selectOption("after_call"); await f(o, "Subject").fill("Your home search"); await f(o, "Text").fill("Hello {{name}}"); await dlg(o).getByRole("button", { name: "Add template" }).click();
  await o.getByText("Not approved").waitFor(); await o.getByRole("button", { name: "Approve" }).click(); await o.getByRole("cell", { name: "Asha Roy" }).waitFor();
});
await step("what callers are told can be changed, but not that it is an AI", async () => {
  await o.goto(`${URL_}/settings`); await o.getByRole("tab", { name: "Calls and consent" }).click(); await o.getByText("that cannot be switched off").waitFor(); await o.getByLabel("Reviewed by").fill("A. Lawyer"); await o.getByRole("button", { name: "Save" }).click(); await o.waitForLoadState("load"); await o.waitForTimeout(1200);
  await o.goto(`${URL_}/settings?tab=c`); assert.equal(await o.getByLabel("Reviewed by").inputValue(), "A. Lawyer");
});
await step("pages of features outside V1 do not exist", async () => {
  const nav = await o.getByRole("navigation", { name: "Main" }).innerText(); assert(!/campaign|marketing|billing|usage|workflow|outbound|advert/i.test(nav), nav);
  for (const x of ["campaigns", "performance", "tracking", "pages", "workflows", "usage", "billing", "outbound", "p/any", "f/any"]) assert.equal((await o.goto(`${URL_}/${x}`)).status(), 404, x);
});
const PAGES = ["", "leads", "contacts", "contacts/duplicates", "requirements", "site-visits", "pipeline", "tasks", "meetings", "follow-up", "activity", "projects", "inventory", "imports", "calls", "handovers", "agents", "numbers", "quality", "knowledge", "knowledge/test", "models", "integrations", "team", "settings", "audit", "platform", "account"];
await step(`all ${PAGES.length} screens load on a computer and a phone without errors or sideways scrolling`, async () => {
  const bad = [];
  for (const [w, h, n] of [[1360, 860, "wide"], [390, 800, "phone"]]) { await o.setViewportSize({ width: w, height: h }); for (const x of PAGES) {
    await o.goto(`${URL_}/${x}`); await o.locator("main h1").first().waitFor(); await o.waitForLoadState("networkidle"); assert(!o.url().includes("/login"), `${x} sent us to sign in`); if (await o.getByText("This could not be loaded").count()) bad.push(`${x}: failed to load`); const over = await o.evaluate(() => document.documentElement.scrollWidth - innerWidth); if (over > 1) bad.push(`${n} ${x || "overview"}: ${over}px too wide`); const un = await o.evaluate(() => [...document.querySelectorAll("button,a,input,select,textarea")].filter((e) => e.offsetParent && !(e.innerText || "").trim() && !e.getAttribute("aria-label") && !e.labels?.length && !e.title).map((e) => e.outerHTML.slice(0, 90))); if (un.length) bad.push(`${x}: unnamed control ${un[0]}`); if (SHOTS) await o.screenshot({ path: `${SHOTS}/${n}-${x.replace("/", "-") || "overview"}.png`, fullPage: n === "phone" ? false : true });
  } } assert.deepEqual(bad, []); await o.setViewportSize({ width: 1360, height: 860 });
});
await step("signing out ends the session", async () => { await o.goto(URL_); await o.getByLabel("Account").click(); await o.getByRole("button", { name: "Sign out everywhere" }).click(); await o.waitForURL(/login/); await o.goto(`${URL_}/contacts`); await o.waitForURL(/login/); });
await step("no script errors or server errors along the way", async () => assert.deepEqual([...new Set(problems)], []));
await browser.close();
console.log(failed ? `\n${failed} failed` : "\nall passed");
process.exit(failed ? 1 : 0);
