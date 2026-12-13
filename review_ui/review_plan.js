"use strict";

class ReviewPlanner {
  constructor(request, post) {
    this.request = request;
    this.post = post;
    this.grid = document.querySelector("#plan-grid");
    this.dateInput = document.querySelector("#plan-date");
    this.subjectPicker = document.querySelector("#plan-subject");
    this.total = document.querySelector("#plan-total");
    this.ranges = document.querySelector("#plan-ranges");
    this.status = document.querySelector("#plan-status");
    this.agendaDialog = document.querySelector("#plan-agenda-dialog");
    this.agendaText = document.querySelector("#plan-agenda-text");
    this.agendaHours = document.querySelector("#plan-agenda-hours");
    this.agendaStart = document.querySelector("#plan-agenda-start");
    this.agendaEnd = document.querySelector("#plan-agenda-end");
    this.agendaMessage = document.querySelector("#plan-agenda-message");
    this.agendaSave = document.querySelector("#plan-agenda-save");
    this.agendaCancel = document.querySelector("#plan-agenda-cancel");
    this.day = "";
    this.today = "";
    this.hours = new Map();
    this.subjectColors = new Map();
    this.contextSubject = null;
    this.loaded = false;
    this.busy = false;
    this.stroke = null;
    this.agendaEdit = null;

    document.querySelector("#plan-agenda-form").addEventListener("submit", (event) => {
      event.preventDefault();
      this.saveAgenda();
    });
    this.agendaCancel.addEventListener("click", () => this.agendaDialog.close());
    this.agendaStart.addEventListener("change", () => this.fillAgendaEnd());
    this.agendaDialog.addEventListener("close", () => { this.agendaEdit = null; });
    this.agendaDialog.addEventListener("cancel", (event) => {
      if (this.busy) event.preventDefault();
    });

    const previous = document.querySelector("#plan-prev");
    const next = document.querySelector("#plan-next");
    const today = document.querySelector("#plan-today");
    this.controls = [this.dateInput, this.subjectPicker, previous, next, today];
    previous.addEventListener("click", () => this.shiftDate(-1));
    next.addEventListener("click", () => this.shiftDate(1));
    today.addEventListener("click", () => this.load(this.today));
    this.dateInput.addEventListener("change", () => {
      if (this.dateInput.value) this.load(this.dateInput.value);
      else this.dateInput.value = this.day;
    });
    this.cells = Array.from({length: 24}, (_, hour) => {
      const cell = document.createElement("button");
      cell.type = "button";
      cell.className = "plan-hour";
      cell.dataset.hour = hour;
      const time = document.createElement("span");
      time.textContent = String(hour).padStart(2, "0");
      const subject = document.createElement("span");
      subject.className = "plan-hour-subject";
      cell.append(time, subject);
      const range = `${this.clock(hour)} 至 ${this.clock(hour + 1)}`;
      cell.setAttribute("aria-label", range);
      cell.title = range;
      cell.setAttribute("aria-pressed", "false");
      cell.addEventListener("click", (event) => {
        if (event.detail === 0 && this.canEdit()) this.toggleHour(hour);
      });
      return cell;
    });
    this.grid.append(...this.cells);
    this.grid.addEventListener("pointerdown", (event) => this.startStroke(event));
    this.grid.addEventListener("pointermove", (event) => this.paintPath(event));
    this.grid.addEventListener("pointerup", (event) => this.finishStroke(event, false));
    this.grid.addEventListener("pointercancel", (event) => this.finishStroke(event, true));
    this.grid.addEventListener("lostpointercapture", (event) => this.finishStroke(event, true));
    this.render();
  }

  clock(hour) {
    return `${String(hour).padStart(2, "0")}:00`;
  }

  canEdit() {
    return this.loaded && !this.busy && !this.stroke && !this.agendaDialog.open;
  }

  open(today, subjects, currentSubject, reload = false) {
    this.today = today;
    const preferred = this.contextSubject === currentSubject ? this.subjectPicker.value : currentSubject;
    this.contextSubject = currentSubject;
    this.subjectColors = new Map(subjects.map((subject, index) => [subject, String(index % 5 + 1)]));
    const options = [new Option("通用复习", ""), ...subjects.map((subject) => new Option(subject, subject))];
    this.subjectPicker.replaceChildren(...options);
    this.subjectPicker.value = this.subjectColors.has(preferred) ? preferred : "";
    this.render();
    if (reload || !this.loaded) this.load(this.day || today);
  }

  shiftDate(days) {
    const day = new Date(`${this.day}T12:00:00Z`);
    day.setUTCDate(day.getUTCDate() + days);
    if (day.getUTCFullYear() >= 1 && day.getUTCFullYear() <= 9999) {
      this.load(day.toISOString().slice(0, 10));
    }
  }

  async load(day) {
    if (this.busy || this.stroke) return;
    this.busy = true;
    const previous = {day: this.day, hours: this.hours, loaded: this.loaded};
    this.day = day;
    this.dateInput.value = day;
    this.hours = new Map();
    this.loaded = false;
    this.status.textContent = "正在读取规划…";
    this.render();
    try {
      const result = await this.request(`/api/plan?day=${encodeURIComponent(day)}`);
      this.hours = new Map(result.hours.map((slot) => [slot.hour, slot]));
      this.loaded = true;
      this.status.textContent = "";
    } catch (error) {
      this.day = previous.day || day;
      this.dateInput.value = this.day;
      this.hours = previous.hours;
      this.loaded = previous.loaded;
      this.status.textContent = error.message;
    } finally {
      this.busy = false;
      this.render();
    }
  }

  render() {
    for (const cell of this.cells) {
      cell.disabled = !this.loaded;
      const hour = Number(cell.dataset.hour);
      const selected = this.hours.has(hour);
      const subject = this.hours.get(hour)?.subject;
      const label = selected ? subject || "通用复习" : "未安排";
      const time = `${this.clock(hour)} 至 ${this.clock(hour + 1)}`;
      cell.setAttribute("aria-pressed", String(selected));
      cell.setAttribute("aria-label", `${time}，${label}`);
      cell.title = `${time} · ${label}`;
      cell.dataset.planColor = this.subjectColors.get(subject) || "";
      cell.lastElementChild.textContent = selected ? subject || "通用" : "";
    }
    for (const control of this.controls) control.disabled = this.busy || Boolean(this.stroke);
    this.grid.setAttribute("aria-busy", String(this.busy));
    this.total.textContent = `${this.hours.size} 小时`;
    this.renderRanges();
  }

  renderRanges() {
    const ranges = [];
    for (let hour = 0; hour < 24; hour += 1) {
      const slot = this.hours.get(hour);
      if (!slot) continue;
      const start = hour;
      const {subject, agenda} = slot;
      let next = this.hours.get(hour + 1);
      while (next?.subject === subject && next.agenda === agenda) {
        hour += 1;
        next = this.hours.get(hour + 1);
      }
      ranges.push(this.rangeCard(start, hour + 1, subject, agenda));
    }
    if (!ranges.length && this.loaded) {
      const item = document.createElement("li");
      item.className = "meta";
      item.textContent = "尚未安排时段";
      ranges.push(item);
    }
    this.ranges.replaceChildren(...ranges);
  }

  rangeCard(start, end, subject, agenda) {
    const name = `${subject || "通用复习"} ${this.clock(start)}–${this.clock(end)}`;
    const item = element("li", "plan-block");
    const header = element("div", "plan-block-head");
    const range = element("span", "plan-range", name);
    range.dataset.planColor = this.subjectColors.get(subject) || "";
    const edit = button(agenda ? "编辑事项" : "添加事项", "quiet-button", () => {
      this.openAgenda(start, end, subject, agenda, name);
    });
    edit.disabled = !this.canEdit();
    edit.dataset.start = start;
    edit.setAttribute("aria-label", `${name} ${edit.textContent}`);
    header.append(range, edit);
    item.append(header);
    if (agenda) {
      const tasks = element("ul", "plan-items");
      for (const line of agenda.split("\n")) {
        if (line.trim()) tasks.append(element("li", "", line.trim()));
      }
      item.append(tasks);
    }
    return item;
  }

  openAgenda(start, end, subject, previous, name) {
    if (!this.canEdit()) return;
    this.agendaEdit = {day: this.day, start, end, subject, previous};
    document.querySelector("#plan-agenda-range").textContent = name;
    this.agendaHours.hidden = end - start === 1;
    this.agendaStart.replaceChildren(...this.hourOptions(start, end - 1));
    this.fillAgendaEnd(end);
    this.agendaText.value = previous;
    this.agendaMessage.textContent = "";
    this.agendaDialog.showModal();
    this.agendaText.focus();
  }

  hourOptions(first, last) {
    return Array.from({length: last - first + 1}, (_, index) => {
      const hour = first + index;
      return new Option(this.clock(hour), hour);
    });
  }

  fillAgendaEnd(value = Number(this.agendaEnd.value)) {
    const earliest = Number(this.agendaStart.value) + 1;
    this.agendaEnd.replaceChildren(...this.hourOptions(earliest, this.agendaEdit.end));
    this.agendaEnd.value = Math.max(earliest, value);
  }

  async saveAgenda() {
    const edit = this.agendaEdit;
    if (!edit || this.busy) return;
    const start = Number(this.agendaStart.value);
    const end = Number(this.agendaEnd.value);
    this.busy = true;
    this.agendaSave.disabled = true;
    this.agendaCancel.disabled = true;
    this.agendaStart.disabled = true;
    this.agendaEnd.disabled = true;
    this.agendaText.readOnly = true;
    this.agendaMessage.textContent = "正在保存…";
    try {
      const result = await this.post("/api/plan/agenda", {...edit, start, end, agenda: this.agendaText.value.trim()});
      this.hours = new Map(result.hours.map((slot) => [slot.hour, slot]));
      this.status.textContent = "事项已保存";
      this.agendaDialog.close();
    } catch (error) {
      this.agendaMessage.textContent = error.message;
    } finally {
      this.busy = false;
      this.agendaSave.disabled = false;
      this.agendaCancel.disabled = false;
      this.agendaStart.disabled = false;
      this.agendaEnd.disabled = false;
      this.agendaText.readOnly = false;
      if (!this.agendaDialog.open) {
        this.render();
        this.ranges.querySelector(`[data-start="${start}"]`)?.focus({preventScroll: true});
      }
    }
  }

  startStroke(event) {
    const cell = event.target.closest(".plan-hour");
    if (!this.canEdit() || !cell || !event.isPrimary || event.button !== 0) return;
    event.preventDefault();
    cell.focus({preventScroll: true});
    const hour = Number(cell.dataset.hour);
    const subject = this.subjectPicker.value;
    this.stroke = {
      pointer: event.pointerId,
      subject,
      selected: this.hours.get(hour)?.subject !== subject,
      before: new Map(this.hours),
      changes: new Set(),
      x: event.clientX,
      y: event.clientY,
    };
    this.grid.setPointerCapture(event.pointerId);
    this.paintHour(hour);
    this.render();
  }

  paintHour(hour) {
    const {subject, selected, changes} = this.stroke;
    if (this.applyHour(hour, subject, selected)) changes.add(hour);
  }

  applyHour(hour, subject, selected) {
    const slot = this.hours.get(hour);
    if ((slot?.subject === subject) === selected) return false;
    if (selected) this.hours.set(hour, {subject, agenda: slot?.agenda || ""});
    else this.hours.delete(hour);
    return true;
  }

  paintPath(event) {
    const stroke = this.stroke;
    if (!stroke || event.pointerId !== stroke.pointer) return;
    const dx = event.clientX - stroke.x;
    const dy = event.clientY - stroke.y;
    const steps = Math.max(1, Math.ceil(Math.hypot(dx, dy) / 8));
    const before = stroke.changes.size;
    for (let step = 1; step <= steps; step += 1) {
      const target = document.elementFromPoint(stroke.x + dx * step / steps, stroke.y + dy * step / steps);
      const cell = target?.closest(".plan-hour");
      if (cell && this.grid.contains(cell)) this.paintHour(Number(cell.dataset.hour));
    }
    stroke.x = event.clientX;
    stroke.y = event.clientY;
    if (before !== stroke.changes.size) this.render();
  }

  finishStroke(event, cancelled) {
    const stroke = this.stroke;
    if (!stroke || event.pointerId !== stroke.pointer) return;
    if (!cancelled) this.paintPath(event);
    this.stroke = null;
    if (this.grid.hasPointerCapture(stroke.pointer)) this.grid.releasePointerCapture(stroke.pointer);
    if (cancelled) {
      this.hours = stroke.before;
      this.render();
    } else {
      this.save(stroke.changes, stroke.subject, stroke.selected, stroke.before);
    }
  }

  toggleHour(hour) {
    const before = new Map(this.hours);
    const subject = this.subjectPicker.value;
    const selected = this.hours.get(hour)?.subject !== subject;
    this.applyHour(hour, subject, selected);
    this.save([hour], subject, selected, before);
  }

  async save(changes, subject, selected, before) {
    const hours = [...changes];
    const clearAgenda = !selected && hours.some((hour) => before.get(hour)?.agenda);
    if (clearAgenda && !window.confirm("取消这些时段也会移除其中的复习事项。确定取消吗？")) {
      this.hours = before;
      this.render();
      return;
    }
    this.busy = true;
    this.status.textContent = "正在保存…";
    this.render();
    try {
      const result = await this.post("/api/plan", {day: this.day, hours, subject, selected, clearAgenda});
      this.hours = new Map(result.hours.map((slot) => [slot.hour, slot]));
      this.status.textContent = "已保存";
    } catch (error) {
      this.hours = before;
      this.status.textContent = error.message;
    } finally {
      this.busy = false;
      this.render();
    }
  }
}
