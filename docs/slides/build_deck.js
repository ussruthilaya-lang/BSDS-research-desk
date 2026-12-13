// Builds docs/slides/research-desk.pptx (task T11, the final presentation).
//   cd /tmp/deckbuild && npm install pptxgenjs     # once, outside the repo
//   NODE_PATH=/tmp/deckbuild/node_modules node docs/slides/build_deck.js
// Every number on a slide comes from a result file or a report section in this repository; the speaker notes
// name the file. Edit the text here and rebuild; do not edit the .pptx by hand.
const path = require("path");
const pptxgen = require("pptxgenjs");
const { applyTheme } = require(process.env.PPTX_SKILL_DIR + "/scripts/apply_theme.js");

const OUT = path.join(__dirname, "research-desk.pptx");

const THEME = {
  name: "Research Desk",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "14213D", lt1: "FFFFFF", dk2: "0B2545", lt2: "EEF2F7",
    accent1: "1F6F8B", accent2: "F2A541", accent3: "7A8FA6", accent4: "2E9C7F", accent5: "C4452D", accent6: "5B6C8F",
    hlink: "1F6F8B", folHlink: "5B6C8F",
  },
};

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9"; // 10 x 5.625 in
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.title = "Research Desk: many agents, one search budget";
pres.author = "Research Desk team";
const C = pres.SchemeColor;

pres.defineSlideMaster({
  title: "LIGHT",
  background: { color: "FFFFFF" },
  objects: [],
  slideNumber: { x: 9.2, y: 5.25, w: 0.5, h: 0.25, fontSize: 10, color: "7A8FA6", fontFace: "Calibri" },
});
pres.defineSlideMaster({ title: "DARK", background: { color: "0B2545" }, objects: [] });

const F = { head: "Cambria", body: "Calibri" };
const NAVY = "0B2545", TEAL = "1F6F8B", AMBER = "F2A541", RED = "C4452D", GREEN = "2E9C7F", GREY = "5B6C8F", PALE = "EEF2F7";

function title(slide, text) {
  slide.addText(text, { x: 0.5, y: 0.3, w: 9.0, h: 0.9, fontFace: F.head, fontSize: 28, bold: true, color: NAVY, valign: "top", margin: 0, isTextBox: true, objectName: "Title" });
}

function stat(slide, x, y, w, big, label, color) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h: 1.7, fill: { color: PALE }, rectRadius: 0.1, line: { color: PALE }, objectName: "Stat card" });
  slide.addText(big, { x, y: y + 0.12, w, h: 0.9, fontFace: F.head, fontSize: 40, bold: true, color: color || TEAL, align: "center", valign: "middle", margin: 0, isTextBox: true });
  slide.addText(label, { x: x + 0.15, y: y + 1.0, w: w - 0.3, h: 0.6, fontFace: F.body, fontSize: 14, color: NAVY, align: "center", valign: "top", margin: 0, isTextBox: true });
}

function box(slide, x, y, w, h, text, fill, textColor, size) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: fill }, rectRadius: 0.08, line: { color: fill } });
  slide.addText(text, { x, y, w, h, fontFace: F.body, fontSize: size || 14, bold: true, color: textColor, align: "center", valign: "middle", margin: 0.05, isTextBox: true });
}

function arrow(slide, x1, y1, x2, y2) {
  slide.addShape(pres.shapes.LINE, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1), line: { color: GREY, width: 2, endArrowType: "triangle" }, flipH: x2 < x1, flipV: y2 < y1 });
}

function bullets(slide, items, x, y, w, h, size) {
  const runs = items.map((t, i) => ({ text: t, options: { bullet: true, breakLine: i < items.length - 1, paraSpaceAfter: 8 } }));
  slide.addText(runs, { x, y, w, h, fontFace: F.body, fontSize: size || 16, color: NAVY, valign: "top", margin: 0, isTextBox: true });
}

const chartBase = {
  catAxisLabelColor: NAVY, valAxisLabelColor: NAVY, catAxisLabelFontSize: 12, valAxisLabelFontSize: 12,
  catAxisLabelFontFace: "Calibri", valAxisLabelFontFace: "Calibri",
  valGridLine: { color: "D5DCE6", size: 0.5 }, catGridLine: { style: "none" },
  dataLabelFontSize: 12, dataLabelFontFace: "Calibri", dataLabelColor: NAVY, showValue: true,
  legendFontSize: 12, legendFontFace: "Calibri", legendColor: NAVY,
};

// 1. Title ---------------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "DARK" });
  s.addText("Research Desk", { x: 0.7, y: 1.4, w: 8.6, h: 1.0, fontFace: F.head, fontSize: 48, bold: true, color: "FFFFFF", margin: 0, isTextBox: true });
  s.addText("Many AI agents, one rate-limited search budget", { x: 0.7, y: 2.45, w: 8.6, h: 0.6, fontFace: F.body, fontSize: 24, color: AMBER, margin: 0, isTextBox: true });
  s.addText([
    { text: "Sruthilaya Umasankari Soma Shanmuga Sundaram, Satyaa Sudarshan Guruswamy Sethuraman, Muskan Jain", options: { breakLine: true } },
    { text: "CS6650 final project  |  12/14" },
  ], { x: 0.7, y: 4.2, w: 8.6, h: 0.8, fontFace: F.body, fontSize: 14, color: "CADCFC", margin: 0, valign: "top", isTextBox: true });
  s.addNotes("Suggested presenter: Satyaa (leads the presentation). One sentence: we built the backend that lets many agents share one provider that allows a single call every 3 seconds, and we measured what keeps it useful under load. Final deliverables are due Mon 12/14 12:00pm; presentations 4-6pm (EST).");
}

// 2. The problem ---------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "The provider allows one call every 3 seconds");
  stat(s, 0.5, 1.5, 2.8, "20", "provider calls a minute, for the whole system", TEAL);
  stat(s, 3.6, 1.5, 2.8, "9", "calls in one job: 3 subagents, 3 searches each", TEAL);
  stat(s, 6.7, 1.5, 2.8, "2.2", "jobs a minute is the ceiling (20 / 9)", AMBER);
  s.addText("Offer more than that and a first-come queue keeps spending calls on jobs that expire. Our job is to keep the provider's limit exact and the answers useful.", { x: 0.5, y: 3.55, w: 9.0, h: 1.0, fontFace: F.body, fontSize: 18, color: NAVY, margin: 0, valign: "top", isTextBox: true });
  s.addNotes("Source: experiments/e1/README.md and prototype/exp1_admission.py (ceiling 20 / 9 = 2.2 jobs a minute). The provider is a simulator that behaves like arXiv's one call every 3 s. Its corpus is synthetic ('Synthetic paper 17'): we measure how calls are shared, not paper quality. Say so.");
}

// 3. Architecture --------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "One door to the provider: the gateway");
  box(s, 0.4, 1.6, 1.5, 0.8, "Claude\n(MCP client)", GREY, "FFFFFF", 13);
  box(s, 2.2, 1.6, 1.5, 0.8, "MCP server\n+ Job API", TEAL, "FFFFFF", 13);
  box(s, 4.0, 1.6, 1.5, 0.8, "Workers\n(lead + subagents)", TEAL, "FFFFFF", 13);
  box(s, 5.8, 1.6, 1.5, 0.8, "Gateway", AMBER, NAVY, 15);
  box(s, 7.6, 1.6, 1.9, 0.8, "Provider\n1 call / 3 s", NAVY, "FFFFFF", 13);
  arrow(s, 1.9, 2.0, 2.2, 2.0); arrow(s, 3.7, 2.0, 4.0, 2.0); arrow(s, 5.5, 2.0, 5.8, 2.0); arrow(s, 7.3, 2.0, 7.6, 2.0);
  box(s, 2.2, 3.2, 5.1, 0.7, "Redis: task stream, cache, merge claims, checkpoints, heartbeats", PALE, NAVY, 14);
  arrow(s, 4.75, 2.4, 4.75, 3.2);
  s.addText([
    { text: "Admission ", options: { bold: true, color: TEAL } }, { text: "at the door   ", options: { color: NAVY } },
    { text: "Cache + merge ", options: { bold: true, color: TEAL } }, { text: "share results   ", options: { color: NAVY } },
    { text: "Leases ", options: { bold: true, color: TEAL } }, { text: "recover dead workers", options: { color: NAVY } },
  ], { x: 0.5, y: 4.3, w: 9.0, h: 0.5, fontFace: F.body, fontSize: 16, margin: 0, isTextBox: true });
  s.addNotes("Contract: docs/contracts.md section 1 (services) and section 8 (Redis keys). Nothing but the gateway calls the provider; that is how the 3 s limit stays exact. Services run on Docker Compose and on two EC2 instances (provider on its own instance).");
}

// 4. Gateway -------------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "The gateway paces every call and refuses early");
  bullets(s, [
    "One dispatcher, one call in flight, calls at least 3 s apart",
    "A request that cannot finish before its deadline is dropped before it takes a slot",
    "Retries with backoff, still paced; a new request id for every attempt",
    "Per-user quotas drop only the user who is over the limit",
    "Admission control rejects jobs the system cannot finish",
  ], 0.5, 1.4, 5.6, 3.4, 16);
  stat(s, 6.5, 1.5, 3.0, "0", "pacing violations in 87 deployed runs", GREEN);
  s.addText("E1, E2 and E4; Compose and AWS", { x: 6.5, y: 3.35, w: 3.0, h: 0.4, fontFace: F.body, fontSize: 12, color: GREY, align: "center", margin: 0, isTextBox: true });
  s.addNotes("Suggested presenter: Satyaa. Source: docs/report/gateway.md; the 87 runs = E1 36 (18 + 9 + 9) + E2 27 + E4 24, all with violations 0 (tests/test_report_numbers_t11.py checks the E1 and E4 files; the E2 file is results/deployed/e2_compose_2026-12-12.csv). Pacing is measured from the provider's reported start, because a slow first request once made 1 call in 20 start under the gap (LOG 2026-12-09).");
}

// 5. Admission (E1) ------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "Counting the calls admitted jobs still owe stops the collapse");
  s.addChart(pres.charts.BAR, [{ name: "Correct on-time briefs a minute", labels: ["No admission", "Queue-depth rule", "Calls-still-owed rule"], values: [0.47, 0.43, 1.97] }], {
    x: 0.5, y: 1.4, w: 5.6, h: 3.6, barDir: "col", chartColors: [GREY, GREY, TEAL], ...chartBase, showLegend: false,
    showTitle: true, title: "At 6 jobs a minute (4 workers, Compose)", titleFontSize: 14, titleColor: NAVY, titleFontFace: "Calibri",
    dataLabelPosition: "outEnd", valAxisMaxVal: 2.5, valAxisMinVal: 0, valAxisLabelFormatCode: "0.0",
  });
  stat(s, 6.5, 1.5, 3.0, "126", "jobs rejected at the door", TEAL);
  s.addText("Expired jobs: 12, against 183 with no admission. The queue-depth rule rejected 0 jobs: at most W searches are ever at the gateway.", { x: 6.5, y: 3.35, w: 3.0, h: 1.6, fontFace: F.body, fontSize: 14, color: NAVY, margin: 0, valign: "top", isTextBox: true });
  s.addNotes("Source: results/e1/e1_compose_2026-12-09.csv (no admission, queue depth) and results/e1/e1_compose_backlog_2026-12-09.csv (calls still owed); medians of 3 seeds. The simulator predicted 2.07 briefs a minute, within 5%. Contract section 5 changed in PR #79. Not run on AWS with this rule yet; the AWS +31% point at 6 jobs a minute (queue-depth rule) is unexplained.");
}

// 6. Reuse (E2) ----------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "Sharing results lets the system serve the load");
  s.addChart(pres.charts.BAR, [
    { name: "No reuse", labels: ["Cluster 3", "Cluster 9", "Cluster 30"], values: [0.12, 0.13, 0.10] },
    { name: "Cache", labels: ["Cluster 3", "Cluster 9", "Cluster 30"], values: [0.79, 0.42, 0.14] },
    { name: "Cache + merge", labels: ["Cluster 3", "Cluster 9", "Cluster 30"], values: [0.95, 0.68, 0.19] },
  ], {
    x: 0.5, y: 1.4, w: 6.0, h: 3.6, barDir: "col", barGrouping: "clustered", chartColors: [GREY, TEAL, AMBER], ...chartBase, showLegend: true, legendPos: "b",
    showTitle: true, title: "Share of offered jobs finished complete and on time (3 subagents, mostly unique searches)", titleFontSize: 12, titleColor: NAVY, titleFontFace: "Calibri",
    dataLabelPosition: "outEnd", dataLabelFormatCode: "0.00", valAxisMaxVal: 1.2, valAxisMinVal: 0, valAxisLabelFormatCode: "0.0",
  });
  stat(s, 6.8, 1.5, 2.7, "7 of 9", "deployed points within 15% of the simulator", TEAL);
  s.addText("Cluster size: how many subagents of one job repeat each other's searches (small = more repeats).", { x: 6.8, y: 3.35, w: 2.7, h: 1.5, fontFace: F.body, fontSize: 13, color: NAVY, margin: 0, valign: "top", isTextBox: true });
  s.addNotes("Source: docs/report/e2-reuse.md (simulator, 216 runs; the table values are checked against results/prototype/exp2_sweep_2026-11-28.csv by tests/test_report_numbers.py). Deployed: results/deployed/e2_compose_2026-12-12.csv: 27 runs, violations 0; two 'no reuse' points with 3 subagents are 26% and 30% below the simulator, cause not found. Suggested presenter: Sruthilaya. Staleness of cached results is not measured.");
}

// 7. Gather (E3) ---------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "Stop at the deadline: a partial brief on time");
  stat(s, 0.5, 1.5, 2.8, "18 of 18", "paired runs: deadline_partial finished at least as many briefs on time", TEAL);
  stat(s, 3.6, 1.5, 2.8, "117", "late briefs written by wait_all over the same runs", RED);
  stat(s, 6.7, 1.5, 2.8, "0.61", "completeness of the extra briefs at the worst setting", AMBER);
  s.addText("The gain is small (0 to 10 briefs in 30 minutes) and its extra briefs are incomplete. Whether that is worth it depends on how a reader values a partial brief; a simulator cannot say.", { x: 0.5, y: 3.55, w: 9.0, h: 1.2, fontFace: F.body, fontSize: 18, color: NAVY, margin: 0, valign: "top", isTextBox: true });
  s.addNotes("Source: docs/report/e3-gather.md, simulator only (results/prototype/exp3_gather_2026-11-28.csv). Suggested presenter: Sruthilaya.");
}

// 8. Leases (E4) ---------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "Leases bring a killed worker's subagent back");
  s.addChart(pres.charts.BAR, [
    { name: "Noticed after (s)", labels: ["5 s lease", "10 s lease", "20 s lease"], values: [3.09, 8.22, 18.2] },
    { name: "Done after (s)", labels: ["5 s lease", "10 s lease", "20 s lease"], values: [30.95, 38.15, 47.3] },
  ], {
    x: 0.5, y: 1.4, w: 5.6, h: 3.6, barDir: "col", barGrouping: "clustered", chartColors: [AMBER, TEAL], ...chartBase, showLegend: true, legendPos: "b",
    showTitle: true, title: "Seconds after the kill (real speed, median of 3)", titleFontSize: 14, titleColor: NAVY, titleFontFace: "Calibri",
    dataLabelPosition: "outEnd", dataLabelFormatCode: "0.0", valAxisMaxVal: 60, valAxisMinVal: 0,
  });
  stat(s, 6.5, 1.5, 3.0, "9 of 9", "recovered with leases at each speed; 0 of 3 without", GREEN);
  s.addText("0 false takeovers, 0 duplicate provider calls. Measured on Docker Compose only.", { x: 6.5, y: 3.35, w: 3.0, h: 1.2, fontFace: F.body, fontSize: 14, color: NAVY, margin: 0, valign: "top", isTextBox: true });
  s.addNotes("Source: results/e4/e4_realspeed_2026-12-09.csv and e4_compose_2026-12-09.csv, checked by tests/test_report_numbers_t11.py. One job of 3 subagents x 6 steps, 4 workers, the worker running subagent 0 is killed after 2 steps. Duplicate calls are 0 because the crash window is a few ms, not because the in-flight step is safe. AWS point: if docs/report/e4-leases.md still says 'measured on Docker Compose only', say so here; replace this note with the AWS row if the run happened. Suggested presenter: Satyaa.");
}

// 9. Simulator vs deployed -----------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "Where the simulator and the real system agree, and where not");
  const hdr = (t) => ({ text: t, options: { bold: true, color: "FFFFFF", fill: { color: NAVY }, fontSize: 13 } });
  const cell = (t, color) => ({ text: t, options: { fontSize: 13, color: color || NAVY } });
  s.addTable([
    [hdr("Check"), hdr("Result"), hdr("Cause")],
    [cell("E1 briefs a minute, Compose"), cell("within 5% at 3 rates", GREEN), cell("-")],
    [cell("E2 briefs a minute, Compose"), cell("7 of 9 points within 15%", GREEN), cell("-")],
    [cell("E2 no reuse, 3 subagents"), cell("26% and 30% below", RED), cell("not found")],
    [cell("E1 on AWS, 6 jobs a minute"), cell("+31% over the simulator", RED), cell("not measured")],
    [cell("Wasted calls under the new rule"), cell("51% and 61% below", RED), cell("most from a different 'used' definition")],
  ], { x: 0.5, y: 1.4, w: 9.0, colW: [3.3, 2.7, 3.0], rowH: 0.5, border: { type: "solid", color: "D5DCE6", pt: 0.5 }, fontFace: F.body, valign: "middle", margin: 0.08 });
  s.addText("We report each gap with its cause, or say that the cause is not measured.", { x: 0.5, y: 4.55, w: 9.0, h: 0.4, fontFace: F.body, fontSize: 16, italic: true, color: GREY, margin: 0, isTextBox: true });
  s.addNotes("Sources: results/e1/e1_sim_vs_deployed_2026-12-09.md, results/deployed/e2_compare_2026-12-12.md, experiments/e1/README.md 'Wasted calls under the calls-still-owed rule'. The wasted-call finding: the simulator counts a call as used when it is in the brief; the harness counts any step of an on-time correct job. Counted the harness's way, the simulator gives 28, 123, 482 against deployed 29, 149, 487 with no admission. The AWS +31% rerun with the new rule and the E2 N=3 cause are open; update this slide if they land.");
}

// 10. Demo ---------------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "Live demo: three scenes, one control room");
  const cards = [
    ["1", "Three users at once", "Three handles ask the same question in Claude Desktop; one brief each, calls merged"],
    ["2", "Four subagents, one tool", "Claude Code subagents limited to search_papers share the 3 s pacing"],
    ["3", "One handle floods", "user_quota drops only the flooding handle; the others keep their share"],
  ];
  cards.forEach(([n, head, body], i) => {
    const x = 0.5 + i * 3.1;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: 1.5, w: 2.9, h: 2.6, fill: { color: PALE }, rectRadius: 0.1, line: { color: PALE }, objectName: "Scene card" });
    s.addShape(pres.shapes.OVAL, { x: x + 0.2, y: 1.7, w: 0.6, h: 0.6, fill: { color: TEAL }, line: { color: TEAL } });
    s.addText(n, { x: x + 0.2, y: 1.7, w: 0.6, h: 0.6, fontFace: F.head, fontSize: 20, bold: true, color: "FFFFFF", align: "center", valign: "middle", margin: 0, isTextBox: true });
    s.addText(head, { x: x + 0.2, y: 2.4, w: 2.5, h: 0.5, fontFace: F.head, fontSize: 16, bold: true, color: NAVY, margin: 0, valign: "top", isTextBox: true });
    s.addText(body, { x: x + 0.2, y: 2.95, w: 2.5, h: 1.1, fontFace: F.body, fontSize: 14, color: NAVY, margin: 0, valign: "top", isTextBox: true });
  });
  s.addText("Watch for: a finished brief, a merged call, a user_quota drop, violations at 0.", { x: 0.5, y: 4.45, w: 9.0, h: 0.4, fontFace: F.body, fontSize: 16, color: NAVY, margin: 0, isTextBox: true });
  s.addNotes("Script and pass criteria: docs/demo.md. The service is public through a Cloudflare tunnel; there is no login, so a handle is not proof of identity. The corpus is synthetic. If the tunnel fails, play the backup video. The address changes at every bring-up.");
}

// 11. Limits and future work ---------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "LIGHT" });
  title(s, "What we did not do");
  s.addText("Not measured", { x: 0.5, y: 1.4, w: 4.3, h: 0.4, fontFace: F.head, fontSize: 20, bold: true, color: TEAL, margin: 0, isTextBox: true });
  bullets(s, ["Staleness on the real system (only a small simulator sweep)", "How short a lease can be before a healthy worker is taken", "The new admission rule on AWS"], 0.5, 1.9, 4.3, 3.0, 15);
  s.addText("Not built", { x: 5.2, y: 1.4, w: 4.3, h: 0.4, fontFace: F.head, fontSize: 20, bold: true, color: RED, margin: 0, isTextBox: true });
  bullets(s, ["A standby gateway with a fencing token (E6); the gateway is a single point of failure", "client_gone: dropping a queued request whose caller died", "Login: a handle is not an identity (OAuth is future work)"], 5.2, 1.9, 4.3, 3.0, 15);
  s.addNotes("Sources: docs/report/failure-handling.md and docs/report/gateway.md limitations. client_gone is in contract v1.2 but no gateway code implements it (searched src/researchdesk/gateway on 2026-12-13). Staleness: measured only in the simulator sweep in docs/report/e2-reuse.md (prototype/exp2_staleness.py, results/prototype/exp2_staleness_2026-12-13.csv); at one corpus version every 300 s the stale share of cache hits goes from 0.02 (30 s lifetime) to 0.59 (600 s).");
}

// 12. Takeaways ----------------------------------------------------------------------------------------------
{
  const s = pres.addSlide({ masterName: "DARK" });
  s.addText("What we learned", { x: 0.7, y: 0.8, w: 8.6, h: 0.8, fontFace: F.head, fontSize: 36, bold: true, color: "FFFFFF", margin: 0, isTextBox: true });
  s.addText([
    { text: "A single gateway keeps the provider's limit exact.", options: { breakLine: true, bullet: true, paraSpaceAfter: 12 } },
    { text: "Refusing early beats spending calls on jobs that expire.", options: { breakLine: true, bullet: true, paraSpaceAfter: 12 } },
    { text: "Reuse pays when searches overlap; leases recover dead workers.", options: { bullet: true } },
  ], { x: 0.7, y: 1.9, w: 8.6, h: 2.2, fontFace: F.body, fontSize: 22, color: "FFFFFF", margin: 0, valign: "top", isTextBox: true });
  s.addText("Questions", { x: 0.7, y: 4.4, w: 8.6, h: 0.5, fontFace: F.head, fontSize: 24, color: AMBER, margin: 0, isTextBox: true });
  s.addNotes("Close on the three claims, each with its number: 0 violations in 87 runs; 1.97 against 0.47 briefs a minute at 6 jobs a minute; 9 of 9 recovered with leases.");
}

(async () => {
  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT);
})();
