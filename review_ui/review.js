"use strict";

const $ = (selector) => document.querySelector(selector);
const READING_STYLES = [["standard", "标准黑体"], ["large", "大字黑体"], ["serif", "宋体阅读"]];
const READING_KEY = "kaoyan-reading-style";
const state = {
  subject: "",
  tab: "mistakes",
  filter: "all",
  query: "",
  selected: null,
  revealed: false,
  readingStyle: loadReadingStyle(),
  data: null,
};

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function button(text, className, action) {
  const node = element("button", className, text);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function normalized(value) {
  return String(value ?? "").normalize("NFKC").toLocaleLowerCase();
}

function matches(record, fields) {
  const terms = normalized(state.query).trim().split(/\s+/).filter(Boolean);
  const text = fields.map((field) => normalized(record[field])).join("\n");
  return terms.every((term) => text.includes(term));
}

function scoped(records) {
  return state.subject ? records.filter((record) => record.subject === state.subject) : records;
}

function due(record) {
  return !record.done && record.review_day <= state.data.today;
}

function statusOf(record) {
  if (record.done) return "已复做";
  return due(record) ? "待复做" : "待复习";
}

function recordKey(record) {
  return JSON.stringify([record.subject, record.id]);
}

function displayTitle(record) {
  return record.source || record.question.trim().split("\n")[0] || `错题 #${record.id}`;
}

function duration(minutes) {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (!hours) return `${rest} 分钟`;
  return rest ? `${hours} 小时 ${rest} 分` : `${hours} 小时`;
}

function empty(title, description) {
  const node = element("div", "empty");
  node.append(element("strong", "", title), element("p", "", description));
  return node;
}

function renderSubjects() {
  const counts = new Map();
  for (const record of state.data.mistakes) {
    counts.set(record.subject, (counts.get(record.subject) || 0) + 1);
  }
  const links = ["", ...state.data.subjects].map((subject) => {
    const label = subject || "全部学科";
    const link = button("", "subject-link", (event) => {
      state.subject = subject;
      if (state.tab === "plan") state.tab = "mistakes";
      state.selected = null;
      state.revealed = false;
      state.query = "";
      $("#query").value = "";
      render();
      if (event.detail === 0) $('#subjects [aria-current="true"]').focus();
    });
    link.setAttribute("aria-current", String(subject === state.subject));
    const count = subject ? counts.get(subject) || 0 : state.data.mistakes.length;
    link.append(element("span", "subject-name", label), element("span", "subject-count", count));
    return link;
  });
  $("#subjects").replaceChildren(...links);
}

function renderOverview() {
  const mistakes = scoped(state.data.mistakes);
  const sessions = scoped(state.data.sessions);
  const dueCount = mistakes.filter(due).length;
  const planning = state.tab === "plan";
  const location = planning ? "复习规划" : state.subject;
  $("#heading").textContent = planning ? "复习规划" : state.subject || "全部学科";
  $("#breadcrumb").textContent = location ? `复习台 / ${location}` : "复习台";
  $("#summary").textContent = planning
    ? "选择今天或其他日期，划出要留给复习的时段。"
    : (dueCount ? `今天有 ${dueCount} 道错题待复做。` : "今天的复做清单已清空。");
  $(".metrics").hidden = planning;
  $("#due-count").textContent = dueCount;
  $("#mistake-count").textContent = mistakes.length;
  $("#study-time").textContent = duration(sessions.reduce((total, record) => total + record.minutes, 0));
  const today = $("#today");
  today.dateTime = state.data.today;
  today.textContent = new Intl.DateTimeFormat("zh-CN", {month: "long", day: "numeric", weekday: "long"})
    .format(new Date(`${state.data.today}T12:00:00`));
}

function loadReadingStyle() {
  try {
    const saved = localStorage.getItem(READING_KEY);
    if (READING_STYLES.some(([key]) => key === saved)) return saved;
  } catch {
    // Reading preferences still work when browser storage is unavailable.
  }
  return "standard";
}

function readingControl(detail) {
  const label = element("label", "reading-control", "阅读样式");
  const picker = element("select");
  for (const [key, name] of READING_STYLES) picker.add(new Option(name, key));
  picker.value = state.readingStyle;
  picker.addEventListener("change", () => {
    state.readingStyle = picker.value;
    detail.dataset.readingStyle = state.readingStyle;
    try {
      localStorage.setItem(READING_KEY, state.readingStyle);
    } catch {
      // The page can still apply this choice even if it cannot remember it.
    }
  });
  label.append(picker);
  return label;
}

function recordSection(label, text, className = "") {
  const section = element("section", "record-section");
  const body = element("div", `reading-copy ${className}`);
  const groups = [];
  for (const line of text.split(/\r?\n/)) {
    const matrixRow = /^[ \t]*(?:\[[^\]]+\]|[⎡⎢⎣│][^\n]*)[ \t]*$/.test(line);
    const previous = groups.at(-1);
    if (previous?.matrixRow === matrixRow) previous.lines.push(line);
    else groups.push({matrixRow, lines: [line]});
  }
  for (const group of groups) {
    const lines = group.lines.join("\n");
    body.append(element(group.matrixRow ? "pre" : "p", group.matrixRow ? "reading-matrix" : "record-text", lines));
  }
  section.append(element("h3", "", label), body);
  return section;
}

function renderDetail(record) {
  const detail = $("#detail");
  detail.dataset.readingStyle = state.readingStyle;
  if (!record) {
    detail.replaceChildren(empty("没有可查看的错题", "可以切换学科、调整筛选或换一个搜索词。"));
    return;
  }
  const title = displayTitle(record);
  const top = element("div", "detail-meta");
  top.append(
    element("span", "meta", `${record.subject} · #${record.id}`),
    element("span", due(record) ? "status due" : "status", statusOf(record)),
    element("span", "meta", `复做日期 ${record.review_day}`),
    readingControl(detail),
  );
  const items = [top, element("h2", "", title)];
  if (record.knowledge_points) items.push(element("p", "knowledge", record.knowledge_points));
  if (record.given_data) items.push(recordSection("已知数据", record.given_data, "given-data"));
  if (record.question !== title) items.push(recordSection("题目", record.question));
  if (record.reason) items.push(recordSection("错因", record.reason));

  const actions = element("div", "actions");
  if (record.solution) {
    const toggle = button(state.revealed ? "收起解答" : "查看解答", "primary", () => {
      state.revealed = !state.revealed;
      renderDetail(record);
      $("#toggle-solution").focus();
    });
    toggle.id = "toggle-solution";
    toggle.setAttribute("aria-expanded", String(state.revealed));
    toggle.setAttribute("aria-controls", "solution");
    actions.append(toggle);
  } else {
    items.push(element("p", "meta", "这道题还没有录入解答。"));
  }
  actions.append(button(record.done ? "恢复待复做" : "标记已复做", "secondary", (event) => {
    updateReview(record, event.currentTarget);
  }));
  items.push(actions);
  if (record.solution) {
    const solution = recordSection("解答", record.solution, "solution");
    solution.id = "solution";
    solution.hidden = !state.revealed;
    items.push(solution);
  }
  detail.replaceChildren(...items);
}

function renderMistakes() {
  const records = scoped(state.data.mistakes).filter((record) => {
    if (state.filter === "due" && !due(record)) return false;
    if (state.filter === "open" && record.done) return false;
    if (state.filter === "done" && !record.done) return false;
    return matches(record, ["id", "subject", "source", "question", "given_data", "knowledge_points", "reason", "solution"]);
  }).sort((left, right) => (
    Number(left.done) - Number(right.done)
    || left.review_day.localeCompare(right.review_day)
    || left.subject.localeCompare(right.subject, "zh-CN")
    || left.id - right.id
  ));
  if (!records.some((record) => recordKey(record) === state.selected)) {
    state.selected = records.length ? recordKey(records[0]) : null;
    state.revealed = false;
  }
  $("#result-count").textContent = `${records.length} 道`;
  const cards = records.map((record) => {
    const item = element("li");
    const card = button("", "mistake-card", (event) => {
      state.selected = recordKey(record);
      state.revealed = false;
      renderMistakes();
      if (event.detail === 0) {
        $('#mistake-list [aria-current="true"]').focus();
      } else if (window.matchMedia("(max-width: 730px)").matches) {
        $("#detail").scrollIntoView({block: "nearest"});
      }
    });
    card.setAttribute("aria-current", String(recordKey(record) === state.selected));
    card.append(
      element("span", "meta", `${record.subject} · #${record.id}`),
      element("strong", "", displayTitle(record)),
      element("span", due(record) ? "meta due" : "meta", `${statusOf(record)} · ${record.review_day}`),
    );
    item.append(card);
    return item;
  });
  if (!cards.length) cards.push(element("li", "index-empty", "没有符合条件的记录"));
  $("#mistake-list").replaceChildren(...cards);
  renderDetail(records.find((record) => recordKey(record) === state.selected));
}

function renderSessions() {
  const panel = $("#sessions-panel");
  const sessions = scoped(state.data.sessions)
    .filter((record) => matches(record, ["id", "subject", "day", "task", "minutes", "result"]))
    .sort((left, right) => right.day.localeCompare(left.day) || right.id - left.id);
  if (!sessions.length) {
    panel.replaceChildren(empty("没有符合条件的学习记录", "切换学科或清除搜索词可以查看更多记录。"));
    return;
  }
  const list = element("ul", "session-list");
  for (const record of sessions) {
    const item = element("li", "session-card");
    item.append(
      element("div", "meta", `${record.day} · ${record.subject} · ${duration(record.minutes)} · #${record.id}`),
      element("h2", "", record.task),
      element("p", "record-text", record.result),
    );
    list.append(item);
  }
  panel.replaceChildren(list);
}

let noticeTimer;
function notify(message) {
  const notice = $("#notice");
  window.clearTimeout(noticeTimer);
  notice.textContent = message;
  notice.hidden = false;
  noticeTimer = window.setTimeout(() => { notice.hidden = true; }, 4500);
}

function renderPanel(refreshPlan = false) {
  $("#mistakes-panel").hidden = state.tab !== "mistakes";
  $("#sessions-panel").hidden = state.tab !== "sessions";
  $("#plan-panel").hidden = state.tab !== "plan";
  $(".search").hidden = state.tab === "plan";
  $("#query").placeholder = state.tab === "mistakes" ? "搜索题目、知识点、错因…" : "搜索学习任务、日期或结果…";
  document.querySelectorAll("[data-tab]").forEach((tab) => {
    tab.setAttribute("aria-pressed", String(tab.dataset.tab === state.tab));
  });
  if (state.tab === "mistakes") renderMistakes();
  else if (state.tab === "sessions") renderSessions();
  else planner.open(state.data.today, state.data.subjects, state.subject, refreshPlan);
}

function render(refreshPlan = false) {
  renderSubjects();
  renderOverview();
  renderPanel(refreshPlan);
}

async function request(url, options = {}) {
  const response = await fetch(url, {cache: "no-store", ...options});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "请求失败。");
  return data;
}

async function load() {
  const refresh = $("#refresh");
  refresh.disabled = true;
  try {
    state.data = await request("/api/review");
    if (state.subject && !state.data.subjects.includes(state.subject)) state.subject = "";
    render(true);
  } catch (error) {
    if (!state.data) {
      $("#summary").textContent = "读取数据失败";
      $("#detail").replaceChildren(empty("未能打开数据库", "请点击刷新数据，或重新打开复习台。"));
    }
    notify(error.message);
  } finally {
    refresh.disabled = false;
  }
}

function post(path, body) {
  return request(path, {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Review-Token": state.data.token},
    body: JSON.stringify(body),
  });
}

async function updateReview(record, sourceButton) {
  sourceButton.disabled = true;
  try {
    const result = await post("/api/review", {subject: record.subject, id: record.id, done: !record.done});
    record.done = result.done;
    renderOverview();
    renderPanel();
    notify(result.done ? "已标记为复做完成" : "已恢复为待复做");
  } catch (error) {
    sourceButton.disabled = false;
    notify(error.message);
  }
}

$("#query").addEventListener("input", (event) => {
  state.query = event.target.value;
  if (state.data) renderPanel();
});
$("#filter").addEventListener("change", (event) => {
  state.filter = event.target.value;
  if (state.data) renderPanel();
});
document.querySelectorAll("[data-tab]").forEach((tab) => tab.addEventListener("click", () => {
  state.tab = tab.dataset.tab;
  state.revealed = false;
  state.query = "";
  $("#query").value = "";
  if (state.data) {
    renderOverview();
    renderPanel();
  }
}));
$("#refresh").addEventListener("click", load);
$("#close").addEventListener("click", async () => {
  if (!state.data) return;
  try {
    await post("/api/close", {});
    document.body.replaceChildren(empty("复习台已关闭", "可以关闭此页面。下次双击 OpenReview.vbs 继续复习。"));
  } catch (error) {
    notify(error.message);
  }
});

const planner = new ReviewPlanner(request, post);
load();
