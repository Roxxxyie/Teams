"use strict";

const $ = id => document.getElementById(id);
const state = { participants: [], rules: [], result: null, resultRequest: null, revision: 0, busy: false };
const configFields = {
  team_count: "team-count", size_mode: "size-mode", exact_size: "exact-size",
  min_size: "min-size", max_size: "max-size", mode: "mode", mentorship: "mentorship",
  seed: "seed", time_limit_seconds: "time-limit", timezone_mode: "timezone-mode",
  timezone_severity: "timezone-severity", timezone_weight: "timezone-weight"
};
const numericFields = new Set(["team_count", "exact_size", "min_size", "max_size", "seed", "time_limit_seconds", "timezone_weight"]);
const defaults = { team_count: 3, size_mode: "equal", exact_size: 4, min_size: 2, max_size: 6, mode: "balanced", mentorship: "off", seed: 0, time_limit_seconds: 5, timezone_mode: "off", timezone_severity: "hard", timezone_weight: 5 };
const timezones = [0, 2, 4, 6];
const defaultTimezone = 4;
const timezoneLabel = zone => `МСК+${zone ?? defaultTimezone}`;
const typeNames = { together: "Вместе", apart: "Раздельно", fixed: "Закрепить в команде", size: "Численность", mentorship: "Наставничество", timezone: "Часовые пояса" };

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}
function notice(text = "") { $("notice").textContent = text; $("notice").hidden = !text; }
function changed() {
  state.revision++;
  if (state.result) $("stale").hidden = false;
}
function config() {
  return Object.fromEntries(Object.entries(configFields).map(([key, id]) => [key, numericFields.has(key) ? Number($(id).value) : $(id).value]));
}
function setConfig(c) {
  for (const [key, id] of Object.entries(configFields)) $(id).value = c[key] ?? defaults[key];
  sizeVisibility();
}
function sizeVisibility() {
  $("exact-field").hidden = $("size-mode").value !== "exact";
  $("min-field").hidden = $("max-field").hidden = $("size-mode").value !== "range";
  $("timezone-severity-field").hidden = $("timezone-mode").value === "off";
  $("timezone-weight-field").hidden = $("timezone-mode").value === "off" || $("timezone-severity").value !== "soft";
}
function requestSnapshot() {
  const selected = state.participants.filter(p => p.selected).map(({ id, name, points, timezone }) => ({ id, name, points, timezone: timezone ?? defaultTimezone }));
  return { participants: selected, config: config(), rules: structuredClone(state.rules) };
}
function updateCount() {
  const selected = state.participants.filter(p => p.selected).length;
  $("people-count").textContent = `${selected} / ${state.participants.length}`;
  $("select-all").checked = state.participants.length > 0 && selected === state.participants.length;
  $("select-all").indeterminate = selected > 0 && selected < state.participants.length;
  $("empty-people").hidden = state.participants.length > 0;
}
function renderPeople() {
  $("people").replaceChildren();
  const query = $("search").value.toLocaleLowerCase();
  state.participants.forEach((p, index) => {
    if (!`${p.id} ${p.name}`.toLocaleLowerCase().includes(query)) return;
    const row = node("tr");
    const cell = input => { const td = node("td"); td.append(input); row.append(td); };
    const selected = node("input"); selected.type = "checkbox"; selected.checked = p.selected;
    selected.setAttribute("aria-label", `Включить ${p.name || p.id}`);
    selected.onchange = () => { p.selected = selected.checked; changed(); updateCount(); renderRules(); };
    cell(selected);
    for (const key of ["id", "name", "points"]) {
      const input = node("input"); input.value = p[key]; input.setAttribute("aria-label", `${key}: ${p.name || index + 1}`);
      input.type = key === "points" ? "number" : "text";
      if (key === "points") { input.min = "0"; input.max = "100"; input.step = "1"; }
      else input.maxLength = key === "id" ? 100 : 200;
      input.oninput = () => {
        const old = p[key]; p[key] = key === "points" ? (input.value === "" ? NaN : Number(input.value)) : input.value;
        if (key === "id") state.rules.forEach(r => { r.participant_ids = r.participant_ids.map(id => id === old ? p.id : id); });
        changed();
      };
      input.onchange = () => renderRules();
      cell(input);
    }
    cell(select(timezones.map(z => [String(z), timezoneLabel(z)]), String(p.timezone ?? defaultTimezone), value => {
      p.timezone = Number(value); changed();
    }, `Часовой пояс: ${p.name || p.id}`));
    const remove = node("button", "×", "delete"); remove.setAttribute("aria-label", `Удалить ${p.name || p.id}`);
    remove.onclick = () => {
      const affected = state.rules.some(r => r.participant_ids.includes(p.id));
      if (affected && !confirm("Удалить участника и все связанные с ним правила?")) return;
      state.rules = state.rules.filter(r => !r.participant_ids.includes(p.id));
      state.participants.splice(index, 1); changed(); renderPeople(); renderRules();
    };
    cell(remove); $("people").append(row);
  });
  updateCount();
}
function select(options, value, onChange, label) {
  const s = node("select"); s.setAttribute("aria-label", label);
  for (const [v, text] of options) { const opt = node("option", text); opt.value = v; s.append(opt); }
  s.value = value; s.onchange = () => onChange(s.value); return s;
}
function renderRules() {
  $("rules").replaceChildren();
  state.rules.forEach((r, index) => {
    const card = node("div", undefined, "rule"), top = node("div", undefined, "rule-top");
    top.append(select(Object.entries(typeNames).slice(0, 3), r.type, type => {
      r.type = type; r.participant_ids = type === "fixed" ? [r.participant_ids[0]] : [r.participant_ids[0], r.participant_ids[1] || ""];
      r.team ??= 1; changed(); renderRules();
    }, "Тип правила"));
    top.append(select([["hard", "Жёсткое"], ["soft", "Мягкое"]], r.severity, value => { r.severity = value; changed(); renderRules(); }, "Важность правила"));
    const remove = node("button", "×", "delete"); remove.setAttribute("aria-label", `Удалить правило ${index + 1}`);
    remove.onclick = () => { state.rules.splice(index, 1); changed(); renderRules(); }; top.append(remove); card.append(top);
    const fields = node("div", undefined, "rule-people");
    for (let i = 0; i < (r.type === "fixed" ? 1 : 2); i++) {
      const options = [["", "Выберите участника"], ...state.participants.filter(p => p.selected).map(p => [p.id, `${p.name || "Без имени"} (${p.id})`])];
      if (r.participant_ids[i] && !options.some(([id]) => id === r.participant_ids[i])) options.push([r.participant_ids[i], `Не выбран: ${r.participant_ids[i]}`]);
      fields.append(select(options, r.participant_ids[i], value => { r.participant_ids[i] = value; changed(); }, `Участник ${i + 1}`));
    }
    if (r.type === "fixed") {
      const team = node("input"); team.type = "number"; team.min = "1"; team.max = "300"; team.value = r.team || 1;
      team.setAttribute("aria-label", "Номер команды"); team.oninput = () => { r.team = Number(team.value); changed(); }; fields.append(team);
    }
    card.append(fields);
    const meta = node("div", undefined, "rule-meta"); meta.append(node("span", r.id));
    if (r.severity === "soft") {
      const label = node("label", "Вес", "weight"), weight = node("input"); weight.type = "number"; weight.min = "1"; weight.max = "100"; weight.value = r.weight;
      weight.oninput = () => { r.weight = Number(weight.value); changed(); }; label.append(weight); meta.append(label);
    }
    card.append(meta); $("rules").append(card);
  });
}
function validatePeople(people) {
  if (!Array.isArray(people) || people.length > 300) throw Error("Список должен содержать не более 300 участников");
  const ids = new Set();
  return people.map(p => {
    if (!p || typeof p !== "object") throw Error("Некорректная запись участника");
    const id = typeof p.id === "number" && Number.isSafeInteger(p.id) ? String(p.id) : p.id;
    if (typeof id !== "string" || !id.trim() || id.length > 100 || ids.has(id)) throw Error("ID должны быть уникальными непустыми строками (до 100 символов)");
    ids.add(id);
    if (typeof p.name !== "string" || p.name.length > 200 || !Number.isInteger(p.points) || p.points < 0 || p.points > 100) throw Error(`Участник ${id}: имя до 200 символов, целые баллы 0–100`);
    if (p.selected !== undefined && typeof p.selected !== "boolean") throw Error("selected должно быть логическим значением");
    const timezone = p.timezone === undefined ? defaultTimezone : p.timezone;
    if (!Number.isInteger(timezone) || !timezones.includes(timezone)) throw Error(`Участник ${id}: допустимы МСК+0, МСК+2, МСК+4, МСК+6`);
    return { id, name: p.name, points: p.points, timezone, selected: p.selected !== false };
  });
}
function validateScenario(raw) {
  if (!raw || raw.schema_version !== 1 || !raw.config || !Array.isArray(raw.rules) || raw.rules.length > 500) throw Error("Ожидается сценарий Teams версии 1");
  const people = validatePeople(raw.participants), ids = new Set(people.map(p => p.id));
  const c = { ...defaults, ...raw.config };
  for (const key of numericFields) if (!Number.isInteger(c[key])) throw Error(`Параметр ${key} должен быть целым числом`);
  if (c.team_count < 1 || c.team_count > 300 || c.exact_size < 1 || c.exact_size > 300 || c.min_size < 1 || c.max_size > 300 || c.max_size < c.min_size || c.seed < 0 || c.seed > 2147483647 || c.time_limit_seconds < 1 || c.time_limit_seconds > 15) throw Error("Параметры сценария вне допустимых границ");
  if (!["equal", "exact", "range"].includes(c.size_mode) || !["balanced", "random"].includes(c.mode) || !["off", "hard", "soft"].includes(c.mentorship)) throw Error("Неизвестный режим сценария");
  if (!["off", "same", "different"].includes(c.timezone_mode) || !["hard", "soft"].includes(c.timezone_severity) || c.timezone_weight < 1 || c.timezone_weight > 100) throw Error("Некорректное правило часовых поясов");
  const ruleIds = new Set();
  const rules = raw.rules.map(r => {
    if (!r || typeof r.id !== "string" || !r.id || r.id.length > 100 || ruleIds.has(r.id) || !["together", "apart", "fixed"].includes(r.type) || !["hard", "soft"].includes(r.severity)) throw Error("Некорректное правило сценария");
    ruleIds.add(r.id);
    const count = r.type === "fixed" ? 1 : 2;
    if (!Array.isArray(r.participant_ids) || r.participant_ids.length !== count || new Set(r.participant_ids).size !== count || r.participant_ids.some(id => !ids.has(id))) throw Error(`Правило ${r.id}: некорректные участники`);
    if (!Number.isInteger(r.weight) || r.weight < 1 || r.weight > 100 || (r.type === "fixed" && (!Number.isInteger(r.team) || r.team < 1 || r.team > c.team_count))) throw Error(`Правило ${r.id}: некорректный вес или команда`);
    return { id: r.id, type: r.type, severity: r.severity, participant_ids: [...r.participant_ids], weight: r.weight, ...(r.type === "fixed" ? { team: r.team } : {}) };
  });
  return { people, c, rules };
}
async function api(path, body) {
  const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body });
  const data = await response.json();
  if (!response.ok) throw Error(data.message || `Ошибка сервера ${response.status}`);
  return data;
}
async function importPeople(text) {
  const data = await api("/api/import", JSON.stringify({ text }));
  const people = validatePeople(data.participants);
  if (state.participants.length && !confirm("Заменить список участников? Связанные правила будут очищены.")) return;
  state.participants = people; state.rules = []; changed(); renderPeople(); renderRules(); notice("Участники загружены. Проверьте выбор перед распределением.");
}
async function solve() {
  if (state.busy) return;
  notice();
  try {
    // Validate editable rows before serialization (NaN would otherwise turn into null).
    validatePeople(state.participants);
    const c = config();
    for (const [key, id] of Object.entries(configFields)) {
      const active = key === "timezone_weight" ? c.timezone_mode !== "off" && c.timezone_severity === "soft" : !["exact_size", "min_size", "max_size"].includes(key) || (key === "exact_size" ? c.size_mode === "exact" : c.size_mode === "range");
      if (active && !$(id).reportValidity()) return;
    }
    const request = requestSnapshot(), revision = state.revision;
    if (!request.participants.length) throw Error("Выберите хотя бы одного участника");
    state.busy = true; $("solve").disabled = $("next-seed").disabled = true; $("run-state").textContent = "Ищем допустимый состав…";
    const result = await api("/api/solve", JSON.stringify(request));
    if (!["OPTIMAL", "FEASIBLE"].includes(result.status)) {
      notice(`${result.status}: ${result.message}\n${(result.conflicts || []).join("\n")}`);
      if (state.result) $("stale").hidden = false;
      return;
    }
    state.result = result; state.resultRequest = request;
    renderResult(); $("stale").hidden = revision === state.revision;
  } catch (error) { notice(error.message || "Не удалось выполнить запрос"); }
  finally { state.busy = false; $("solve").disabled = $("next-seed").disabled = false; $("run-state").textContent = ""; }
}
function renderResult() {
  const r = state.result;
  $("result-empty").hidden = true; $("result").hidden = false;
  $("result-status").textContent = `${r.status} · ${r.message} ${r.elapsed_seconds} сек. · Вариант ${r.seed}`;
  $("metrics").replaceChildren();
  for (const [value, label] of [[r.teams.length, "команд"], [r.metrics.spread, "разброс баллов"], [r.metrics.soft_violations, "нарушений пожеланий"]]) {
    const card = node("div", undefined, "metric"); card.append(node("strong", value), node("small", label)); $("metrics").append(card);
  }
  $("teams").replaceChildren();
  for (const team of r.teams) {
    const card = node("article", undefined, "team"), head = node("div", undefined, "team-head");
    head.append(node("h3", `Команда ${team.id}`), node("p", `${team.members.length} чел. · ${team.total} баллов`)); card.append(head);
    const list = node("ul", undefined, "team-members");
    for (const p of team.members) {
      const li = node("li"), name = node("span", p.name || "Без имени", "person-name"); name.append(node("small", `${p.id} · ${timezoneLabel(p.timezone)}`));
      li.append(name, node("span", p.points, "points")); list.append(li);
    }
    card.append(list, node("div", `Опытных: ${team.experts} · Новичков: ${team.novices}`, "team-foot")); $("teams").append(card);
  }
  $("report-count").textContent = `(${r.rules_report.length})`;
  $("report").replaceChildren();
  for (const rule of r.rules_report) {
    const row = node("div", undefined, "report-row");
    row.append(node("strong", `${rule.satisfied ? "✓ Выполнено" : "! Нарушено"} · ${typeNames[rule.type] || rule.type}`, rule.satisfied ? "ok" : "bad"));
    row.append(node("div", rule.detail), node("small", `${rule.severity === "hard" ? "Жёсткое" : "Мягкое"} · ${rule.id} · Штраф: ${rule.penalty}`)); $("report").append(row);
  }
}
function download(name, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type })), a = node("a");
  a.href = url; a.download = name; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function exportGuard() {
  return state.result && ($("stale").hidden || confirm("Результат относится к предыдущим настройкам. Экспортировать именно его?"));
}
function textResult() {
  const points = $("include-points").checked;
  return state.result.teams.map(t => `Команда ${t.id} — ${t.members.length} чел.${points ? `, ${t.total} баллов` : ""}\n` + t.members.map(p => `  ${p.name || "Без имени"} (${p.id}, ${timezoneLabel(p.timezone)})${points ? ` — ${p.points}` : ""}`).join("\n")).join("\n\n");
}
// Every cell is quoted; neutralize Excel formula prefixes even after leading whitespace.
function csvCell(value) {
  let text = String(value); if (/^[\s]*[=+@\-]/u.test(text)) text = "'" + text;
  return '"' + text.replaceAll('"', '""') + '"';
}
function csvResult() {
  const points = $("include-points").checked, rows = [["team", "id", "name", "timezone", ...(points ? ["points"] : [])]];
  state.result.teams.forEach(t => t.members.forEach(p => rows.push([t.id, p.id, p.name, p.timezone ?? defaultTimezone, ...(points ? [p.points] : [])])));
  return "\uFEFF" + rows.map(row => row.map(csvCell).join(",")).join("\r\n");
}
function publicJSON() {
  const r = state.result, points = $("include-points").checked;
  const teams = r.teams.map(t => ({ id: t.id, members: t.members.map(p => ({ id: p.id, name: p.name, timezone: p.timezone ?? defaultTimezone, ...(points ? { points: p.points } : {}) })), ...(points ? { total: t.total } : {}) }));
  // Internal rules, experience categories and penalties never enter a public export.
  return { schema_version: 1, status: r.status, seed: r.seed, teams };
}

$("add-person").onclick = () => {
  if (state.participants.length >= 300) { notice("Максимум 300 участников"); return; }
  let n = 1; while (state.participants.some(p => p.id === `E${n}`)) n++;
  state.participants.push({ id: `E${n}`, name: "", points: 50, timezone: defaultTimezone, selected: true }); changed(); renderPeople(); renderRules();
};
$("add-rule").onclick = () => {
  if (state.rules.length >= 500) { notice("Максимум 500 правил"); return; }
  const selected = state.participants.filter(p => p.selected);
  let n = 1; while (state.rules.some(r => r.id === `rule-${n}`)) n++;
  state.rules.push({ id: `rule-${n}`, type: "together", severity: "hard", participant_ids: [selected[0]?.id || "", selected[1]?.id || ""], weight: 5 }); changed(); renderRules();
};
$("search").oninput = renderPeople;
$("select-all").onchange = () => { state.participants.forEach(p => { p.selected = $("select-all").checked; }); changed(); renderPeople(); renderRules(); };
for (const id of Object.values(configFields)) $(id).oninput = () => { changed(); sizeVisibility(); };
$("solve").onclick = solve;
$("next-seed").onclick = () => { $("seed").value = (Number($("seed").value) + 1) % 2147483648; changed(); solve(); };
$("toggle-paste").onclick = () => { $("paste-area").hidden = !$("paste-area").hidden; };
$("import-text").onclick = async () => { try { await importPeople($("paste-input").value); } catch (e) { notice(e.message); } };
$("import-file").onclick = () => $("people-file").click();
$("people-file").onchange = async event => {
  try { const file = event.target.files[0]; if (!file) return; if (file.size > 2000000) throw Error("Файл превышает 2 МБ"); await importPeople(await file.text()); }
  catch (e) { notice(e.message); } finally { event.target.value = ""; }
};
$("save-scenario").onclick = () => {
  try {
    const raw = { schema_version: 1, participants: state.participants, config: config(), rules: state.rules };
    validateScenario(raw);
    download("teams-scenario.json", JSON.stringify(raw, null, 2), "application/json;charset=utf-8");
    notice("Сценарий сохранён. Он содержит баллы и внутренние правила — не публикуйте его как итоговый состав.");
  } catch (e) { notice(e.message); }
};
$("load-scenario").onclick = () => $("scenario-file").click();
$("scenario-file").onchange = async event => {
  try {
    const file = event.target.files[0]; if (!file) return; if (file.size > 2000000) throw Error("Сценарий превышает 2 МБ");
    const { people, c, rules } = validateScenario(JSON.parse((await file.text()).replace(/^\uFEFF/, "")));
    if (state.participants.length && !confirm("Заменить текущий сценарий?")) return;
    state.participants = people; state.rules = rules; setConfig(c); changed(); renderPeople(); renderRules(); notice("Сценарий загружен. Запустите расчёт.");
  } catch (e) { notice(e.message); } finally { event.target.value = ""; }
};
$("demo").onclick = () => {
  if (state.participants.length && !confirm("Заменить текущий список примером?")) return;
  const names = ["Анна", "Борис", "Вера", "Глеб", "Дарья", "Егор", "Жанна", "Захар", "Ирина", "Кирилл", "Лера", "Максим"];
  state.participants = names.map((name, i) => ({ id: `E${i + 1}`, name, points: [100, 75, 75, 50, 50, 50, 25, 25, 25, 25, 0, 0][i], timezone: defaultTimezone, selected: true }));
  state.rules = [{ id: "rule-1", type: "apart", severity: "soft", participant_ids: ["E1", "E2"], weight: 10 }];
  setConfig({ ...defaults, mentorship: "hard" }); changed(); renderPeople(); renderRules(); notice();
};
$("copy-result").onclick = async () => {
  if (!exportGuard()) return;
  try { await navigator.clipboard.writeText(textResult()); notice("Состав скопирован."); }
  catch { notice("Буфер обмена недоступен. Скачайте TXT или откройте сайт через localhost/HTTPS."); }
};
$("export-txt").onclick = () => { if (exportGuard()) download("teams.txt", textResult(), "text/plain;charset=utf-8"); };
$("export-csv").onclick = () => { if (exportGuard()) download("teams.csv", csvResult(), "text/csv;charset=utf-8"); };
$("export-json").onclick = () => { if (exportGuard()) download("teams.json", JSON.stringify(publicJSON(), null, 2), "application/json;charset=utf-8"); };
renderPeople(); renderRules(); sizeVisibility();
