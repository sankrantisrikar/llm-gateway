// The page shows events. They come from a running gateway, or from a recording of one with the same timing.
const $ = (id) => document.getElementById(id);
const speed = Number(new URLSearchParams(location.search).get("speed")) || 1; // only changes how fast a recording plays
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
const PATIENCE = 2, SECONDS = 24, OUTAGE = [5, 12], SLOTS = 8;

const STEPS = [
  { title: "Normal traffic", next: "Next: provider A stops answering", kind: "traffic",
    text: "12 requests a second go to both gateways. Each mark is one request: the higher it is, the longer that user waited. Users give up after 2 seconds." },
  { title: "Provider A accepts requests and never replies", next: "Next: provider A comes back", kind: "traffic",
    text: "Without protection, every user waits 2 seconds for nothing. On the other side, after a few timeouts the breaker cuts A off and B answers." },
  { title: "Provider A works again", next: "Next: too many users", kind: "traffic",
    text: "The breaker does not trust it yet. One request at a time goes to A, and after three good answers the breaker closes. Without protection, A is simply used again." },
  { title: "Twice as many users as A can serve, and no B", next: "Next: someone hangs up", kind: "traffic",
    text: "Protection cannot create capacity. It refuses at once whoever would not get an answer in time, so the others do. Without it, everyone queues, and soon nobody is served in time." },
  { title: "A caller asks for a long story, then leaves", next: "Next: twenty people, one question", kind: "hangup",
    text: "The caller closes the window after one second. The gateway hangs up on the model too, so it stops writing and its slot is free." },
  { title: "Twenty people ask the same thing at once", next: "Next: what it adds up to", kind: "shared",
    text: "Identical questions in flight share one call, but never across companies: Alder and Birch each get their own." },
  { title: "What it adds up to", next: "See longer runs", kind: "end",
    text: "The rule was always the same: who can still answer this in time? If nobody can, say so now." },
];

let playStep, step = 0;
const sides = [];

// --- where events come from ---

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path} gave status ${response.status}`);
  return response.json();
}

async function liveSource() {
  const { session } = await (await fetch("api/session", { method: "POST" })).json();
  return async function* (number) {
    const response = await fetch(`api/session/${session}/step/${number}`, { method: "POST" });
    if (!response.ok) throw new Error(await response.text());
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = "";
    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (done) return;
        const lines = (rest + value).split("\n");
        rest = lines.pop();
        for (const line of lines) yield JSON.parse(line);
      }
    } finally {
      reader.cancel(); // closing the guide stops the run behind it
    }
  };
}

async function recordedSource() {
  const recording = await getJson("recording.json");
  $("notice").innerHTML = `<strong>Recorded replay.</strong> A real run of the gateway from ${recording.recorded}, with simulated models. Nothing is running behind this page.`;
  return async function* (number) {
    const events = recording.steps[number];
    if (!events.length) return;
    const began = performance.now(), first = events[0].t;
    for (const event of events) {
      const wait = (1000 * (event.t - first)) / speed - (performance.now() - began);
      if (wait > 4) await new Promise((resolve) => setTimeout(resolve, wait));
      yield event;
    }
  };
}

// --- one gateway on the page ---

const svg = (name, attributes) => {
  const element = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  return element;
};

class Side {
  constructor(name, guarded) {
    this.root = $("lane").content.firstElementChild.cloneNode(true);
    $("lanes").append(this.root);
    this.guarded = guarded;
    this.find("h2").textContent = name;
    for (const [provider, y] of [[".a", 34], [".b", 106]])
      for (let i = 0; i < SLOTS; i++)
        this.find(`${provider} .slots`).append(svg("rect", { class: "slot", x: 270 + i * 10.4, y, width: 8, height: 13, rx: 1.5 }));
    if (!guarded) this.find(".switch-text").textContent = "no breaker";
    this.reset();
  }

  find(selector) { return this.root.querySelector(selector); }

  reset() {
    this.marks = [];
    this.stepCounts = { in: 0, refused: 0, none: 0 };
    this.gauge({ A: [0, 0], B: [0, 0] });
    if (this.guarded) this.breaker("closed");
    this.find(".a").classList.remove("down");
    this.count();
    this.draw();
  }

  breaker(state) {
    this.find(".switch").setAttribute("class", `switch ${{ open: "open", "half-open": "half" }[state] ?? ""}`);
    this.find(".switch-text").textContent = { closed: "closed", open: "open", "half-open": "testing" }[state];
  }

  gauge(reading) {
    const waiting = reading.A[1] + reading.B[1];
    for (const [name, [busy, inside]] of Object.entries(reading)) {
      const provider = this.find(`.${name.toLowerCase()}`);
      provider.querySelectorAll(".slot").forEach((slot, i) => slot.classList.toggle("busy", i < busy));
      provider.querySelector(".note").textContent = !this.guarded && inside ? `${inside} waiting inside` : "";
    }
    this.find(".waiting").textContent = !this.guarded ? "no queue" : waiting ? `${waiting} waiting` : "0 waiting";
  }

  move(from, to, provider) {
    if (still || document.hidden) return;
    const dot = svg("circle", { r: 3.5 });
    if (provider === "B") dot.style.fill = "var(--by-b)";
    this.find(".moving").append(dot);
    dot.animate([{ transform: `translate(${from.join("px,")}px)` }, { transform: `translate(${to.join("px,")}px)` }], { duration: 320 })
      .finished.then(() => dot.remove(), () => dot.remove());
  }

  ended({ due, outcome, seconds, provider }) {
    const group = { answered: "in", refused: "refused" }[outcome] ?? "none";
    const mark = { due, seconds, look: { in: provider === "B" ? "by-b" : "by-a", refused: "refused", none: "late" }[group], group };
    this.marks.push(mark);
    this.stepCounts[group]++;
    this.count();
    this.plot(mark);
  }

  count() {
    for (const [selector, group] of [[".good", "in"], [".no", "refused"], [".bad", "none"]])
      this.find(selector).textContent = this.marks.filter((mark) => mark.group === group).length;
  }

  // The chart is drawn at its real size in pixels, so text keeps its size on a phone.
  draw() {
    const chart = this.find(".chart");
    this.width = chart.clientWidth || 340;
    this.height = chart.clientHeight || 168;
    chart.setAttribute("viewBox", `0 0 ${this.width} ${this.height}`);
    chart.replaceChildren();
    const [left, right] = [this.x(0), this.x(SECONDS)];
    if (this.marks.some((mark) => mark.due >= OUTAGE[0])) {
      chart.append(svg("rect", { class: "outage", x: this.x(OUTAGE[0]), y: this.y(PATIENCE), width: this.x(OUTAGE[1]) - this.x(OUTAGE[0]), height: this.y(0) - this.y(PATIENCE) }));
      this.label(chart, this.x(OUTAGE[0]) + 4, this.y(0) - 5, "A is down");
    }
    for (const seconds of [0, 1]) {
      chart.append(svg("line", { class: "grid", x1: left, x2: right, y1: this.y(seconds), y2: this.y(seconds) }));
      this.label(chart, 0, this.y(seconds) + 4, `${seconds} s`);
    }
    chart.append(svg("line", { class: "limit", x1: left, x2: right, y1: this.y(PATIENCE), y2: this.y(PATIENCE) }));
    this.label(chart, 0, this.y(PATIENCE) + 4, `${PATIENCE} s`);
    this.marks.forEach((mark) => this.plot(mark));
  }

  label(chart, x, y, text) { chart.append(Object.assign(svg("text", { x, y }), { textContent: text })); }
  x(at) { return 26 + (at / SECONDS) * (this.width - 32); }
  y(seconds) { return this.height - 18 - (Math.min(seconds, PATIENCE) / PATIENCE) * (this.height - 30); }

  plot({ due, seconds, look }) {
    const x = this.x(due), y = look === "refused" ? this.height - 8 : this.y(seconds);
    const shapes = { "by-b": `M${x} ${y - 4}l4 4-4 4-4-4Z`, refused: `M${x - 3} ${y - 3}l6 6m0-6-6 6`, late: `M${x - 4} ${y - 4}h8l-4 7Z` };
    this.find(".chart").append(look === "by-a" ? svg("circle", { class: look, cx: x, cy: y, r: 2.6 }) : svg("path", { class: look, d: shapes[look] }));
  }

  describe() {
    const count = (group) => this.marks.filter((mark) => mark.group === group).length;
    this.find(".chart").setAttribute("aria-label", `${this.marks.length} requests: ${count("in")} answered in time, ${count("refused")} refused at once, ${count("none")} without an answer.`);
  }
}

// --- showing events ---

function show(event) {
  const side = sides[event.side];
  if (event.kind === "gauge") side.gauge({ A: event.A, B: event.B });
  else if (event.kind === "asked") side.move([44, 75], [120, 75]);
  else if (event.kind === "sent") side.move([186, event.provider === "A" ? 62 : 88], [262, event.provider === "A" ? 40 : 112], event.provider);
  else if (event.kind === "breaker") side.breaker(event.state);
  else if (event.kind === "ended") side.ended(event);
  else if (event.kind === "provider_a") sides.forEach((s) => s.find(".a").classList.toggle("down", event.state !== "ok"));
  else if (event.kind === "tokens") showTokens(event);
  else if (event.kind === "shared") showShared(event);
}

function showTokens({ written, caller }) {
  $("written").style.width = `${written / 4}%`;
  $("written-count").textContent = written;
  if (caller === "gone" && $("left").hidden) {
    $("left").hidden = false;
    $("left").style.left = `${written / 4}%`;
    $("caller").textContent = "The caller has left. Provider A wrote nothing more.";
  }
}

function showShared({ answered, calls }) {
  $("calls").textContent = calls;
  $("answers").textContent = Number($("answers").textContent) + answered;
  const next = document.querySelector(".people i:not(.answered)");
  if (answered && next) next.classList.add("answered");
}

function outcome(kind) {
  if (kind === "traffic") {
    const part = ({ stepCounts: c }) => `${c.in} of ${c.in + c.refused + c.none}`;
    return `Answered in time: ${part(sides[0])} without protection, ${part(sides[1])} with it.`;
  }
  if (kind === "hangup") return `The model stopped at ${$("written-count").textContent} of 400 tokens.`;
  if (kind === "shared") return `${$("answers").textContent} answers from ${$("calls").textContent} calls, one per company.`;
  const total = (side) => side.marks.filter((mark) => mark.group === "in").length;
  return `All requests: ${total(sides[0])} of ${sides[0].marks.length} answered in time without protection, ${total(sides[1])} of ${sides[1].marks.length} with it.`;
}

function setScene({ kind }) {
  $("lanes").hidden = $("key").hidden = kind === "hangup" || kind === "shared";
  $("hangup").hidden = kind !== "hangup";
  $("shared").hidden = kind !== "shared";
  sides.forEach((side) => {
    side.stepCounts = { in: 0, refused: 0, none: 0 };
    side.find(".b").classList.toggle("off", step === 4);
    if (!$("lanes").hidden) side.draw();
  });
}

async function runStep(number) {
  step = number;
  const now = STEPS[step - 1];
  $("count").textContent = `Step ${step} of ${STEPS.length}`;
  $("title").textContent = now.title;
  $("text").textContent = now.text;
  $("outcome").textContent = "";
  $("next").disabled = true;
  $("next").textContent = "Watch…";
  document.querySelector("main").setAttribute("aria-busy", "true");
  setScene(now);
  fitGuide();
  $("stage").scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
  try {
    for await (const event of playStep(step)) {
      if (step !== number) return;
      show(event);
      if (event.kind === "ended" && event.due >= OUTAGE[0] && !sides[0].find(".outage")) sides.forEach((side) => side.draw());
    }
  } catch (problem) {
    return fail("The demo stopped.", problem);
  }
  sides.forEach((side) => side.describe());
  $("outcome").textContent = outcome(now.kind);
  $("next").textContent = now.next;
  $("next").disabled = false;
  document.querySelector("main").setAttribute("aria-busy", "false");
  fitGuide();
}

function fitGuide() { document.body.style.setProperty("--guide-height", `${$("guide").offsetHeight + 12}px`); }

function closeGuide() {
  step = 0;
  $("guide").hidden = true;
  document.body.classList.remove("guided");
  setScene({ kind: "traffic" });
  $("start").textContent = "Start the guided demo again";
  $("start").disabled = false;
  document.querySelector("main").setAttribute("aria-busy", "false");
}

function fail(what, problem) {
  $("problem").textContent = `${what} ${problem.message}. Reload the page to try again.`;
  $("problem").hidden = false;
  $("guide").hidden = true;
  $("start").textContent = "Not available";
  $("start").disabled = true;
  document.querySelector("main").setAttribute("aria-busy", "false");
  scrollTo(0, 0);
}

async function begin() {
  $("start").disabled = true;
  sides.forEach((side) => side.reset());
  $("written").style.width = 0;
  $("left").hidden = true;
  $("caller").textContent = "The caller is reading.";
  $("written-count").textContent = $("calls").textContent = $("answers").textContent = "0";
  document.querySelectorAll(".people i").forEach((person) => person.classList.remove("answered"));
  try {
    playStep = await openSource();
  } catch (problem) {
    return fail("The demo could not start.", problem);
  }
  $("guide").hidden = false;
  document.body.classList.add("guided");
  $("next").focus({ preventScroll: true });
  runStep(1);
}

let openSource;
async function load() {
  sides.push(new Side("Only forwards", false), new Side("Decides by deadline", true));
  for (const company of ["alder", "birch"]) $(company).append(...Array.from({ length: 10 }, () => document.createElement("i")));
  addEventListener("resize", () => sides.forEach((side) => side.draw()));
  $("start").addEventListener("click", begin);
  $("close").addEventListener("click", () => { closeGuide(); $("start").focus(); });
  $("next").addEventListener("click", () => {
    if (step < STEPS.length) return runStep(step + 1);
    closeGuide();
    $("results").scrollIntoView({ behavior: still ? "auto" : "smooth" });
  });
  try {
    const { live } = await getJson("mode.json");
    if (live) openSource = liveSource;
    else {
      const source = await recordedSource();
      openSource = async () => source;
      $("notice").hidden = false;
      document.body.classList.add("replay");
    }
  } catch (problem) {
    return fail("The demo could not load.", problem);
  }
  $("start").textContent = "Start the guided demo";
  $("start").disabled = false;
  document.querySelector("main").setAttribute("aria-busy", "false");
}
load();
