"""Pure request/response contract; no HTTP, files, UI or global state."""
import math
import random
from ortools.sat.python import cp_model


class ValidationError(ValueError):
    pass


TIMEZONES = (0, 2, 4, 6)
DEFAULT_TIMEZONE = 4


def integer(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValidationError(f"{name}: ожидается целое число {minimum}..{maximum}")
    return value


def known_keys(obj, allowed, name):
    unknown = set(obj) - set(allowed)
    if unknown:
        raise ValidationError(f"{name}: неизвестные поля {', '.join(sorted(unknown))}")


def validate(request):
    if not isinstance(request, dict):
        raise ValidationError("Сценарий должен быть JSON-объектом")
    known_keys(request, ("participants", "config", "rules"), "Запрос")
    people = request.get("participants")
    if not isinstance(people, list) or not 1 <= len(people) <= 300:
        raise ValidationError("Выберите от 1 до 300 участников")
    ids = set()
    for p in people:
        if not isinstance(p, dict):
            raise ValidationError("Участник должен быть объектом")
        known_keys(p, ("id", "name", "points", "timezone"), "Участник")
        if not isinstance(p.get("id"), str) or not p["id"].strip() or len(p["id"]) > 100:
            raise ValidationError("ID участника: непустая строка до 100 символов")
        if p["id"] in ids:
            raise ValidationError(f"Повтор ID: {p['id']}")
        ids.add(p["id"])
        if not isinstance(p.get("name"), str) or len(p["name"]) > 200:
            raise ValidationError("Имя должно быть строкой до 200 символов")
        integer(p.get("points"), f"Баллы {p['id']}", 0, 100)
        zone = p.get("timezone", DEFAULT_TIMEZONE)
        if type(zone) is not int or zone not in TIMEZONES:
            raise ValidationError(f"Часовой пояс {p['id']}: допустимы МСК+0, МСК+2, МСК+4, МСК+6")
    c = request.get("config", {})
    if not isinstance(c, dict):
        raise ValidationError("config должен быть объектом")
    known_keys(c, ("team_count", "size_mode", "exact_size", "min_size", "max_size", "mode", "mentorship", "seed", "time_limit_seconds", "timezone_mode", "timezone_severity", "timezone_weight"), "config")
    k = integer(c.get("team_count", 2), "Количество команд", 1, len(people))
    size = c.get("size_mode", "equal")
    if size == "equal":
        low, high = len(people) // k, math.ceil(len(people) / k)
    elif size == "exact":
        low = high = integer(c.get("exact_size"), "Точный размер", 1, 300)
    elif size == "range":
        low = integer(c.get("min_size"), "Минимальный размер", 1, 300)
        high = integer(c.get("max_size"), "Максимальный размер", low, 300)
    else:
        raise ValidationError("Неизвестный режим численности")
    if not k * low <= len(people) <= k * high:
        raise ValidationError(f"Нельзя разместить {len(people)} человек: {k} команд по {low}..{high}")
    mode = c.get("mode", "balanced")
    if mode not in ("balanced", "random"):
        raise ValidationError("Режим: balanced или random")
    mentor = c.get("mentorship", "off")
    if mentor not in ("off", "hard", "soft"):
        raise ValidationError("Наставничество: off, hard или soft")
    if c.get("timezone_mode", "off") not in ("off", "same", "different"):
        raise ValidationError("Часовые пояса: off, same или different")
    if c.get("timezone_severity", "hard") not in ("hard", "soft"):
        raise ValidationError("Правило часовых поясов: hard или soft")
    integer(c.get("timezone_weight", 5), "Вес часовых поясов", 1, 100)
    seed = integer(c.get("seed", 0), "Seed", 0, 2147483647)
    seconds = integer(c.get("time_limit_seconds", 5), "Лимит времени", 1, 15)
    rules = request.get("rules", [])
    if not isinstance(rules, list) or len(rules) > 500:
        raise ValidationError("Допустимо не более 500 правил")
    rule_ids = set()
    for r in rules:
        if not isinstance(r, dict):
            raise ValidationError("Правило должно быть объектом")
        known_keys(r, ("id", "type", "severity", "participant_ids", "weight", "team"), "Правило")
        rid = r.get("id")
        if not isinstance(rid, str) or not rid or len(rid) > 100 or rid in rule_ids:
            raise ValidationError("ID правил должны быть уникальными непустыми строками до 100 символов")
        rule_ids.add(rid)
        if r.get("type") not in ("together", "apart", "fixed") or r.get("severity") not in ("hard", "soft"):
            raise ValidationError(f"Неизвестный тип/важность правила {rid}")
        members = r.get("participant_ids")
        count = 1 if r["type"] == "fixed" else 2
        if not isinstance(members, list) or len(members) != count or any(not isinstance(i, str) or i not in ids for i in members):
            raise ValidationError(f"Правило {rid}: выберите {count} участников из списка распределения")
        if len(set(members)) != count:
            raise ValidationError(f"Правило {rid}: участники должны различаться")
        integer(r.get("weight", 5), f"Вес {rid}", 1, 100)
        if r["type"] == "fixed":
            integer(r.get("team"), f"Команда {rid}", 1, k)
    return people, c, k, low, high, mode, mentor, seed, seconds, rules


def evaluate(request, assignment):
    """Independent final check, also usable for externally edited assignments."""
    people, c, k, low, high, mode, mentor, _, _, rules = validate(request)
    ids = {p["id"] for p in people}
    if set(assignment) != ids or any(type(t) is not int or not 1 <= t <= k for t in assignment.values()):
        raise ValidationError("Каждый выбранный участник должен быть ровно в одной существующей команде")
    teams, report = [], []

    def add(rid, kind, severity, ok, detail, weight=0):
        report.append(dict(id=rid, type=kind, severity=severity, satisfied=bool(ok),
                           status="OK" if ok else "VIOLATED", detail=detail,
                           penalty=0 if ok or severity == "hard" else weight))

    for t in range(1, k + 1):
        members = [dict(p, timezone=p.get("timezone", DEFAULT_TIMEZONE)) for p in people if assignment[p["id"]] == t]
        total = sum(p["points"] for p in members)
        experts = sum(p["points"] >= 75 for p in members)
        novices = sum(p["points"] <= 25 for p in members)
        teams.append(dict(id=t, members=members, total=total, experts=experts, novices=novices))
        add(f"size-{t}", "size", "hard", low <= len(members) <= high,
            f"Команда {t}: {len(members)} человек, допустимо {low}..{high}")
        if mentor != "off":
            add(f"mentor-{t}", "mentorship", mentor, not novices or experts > 0,
                f"Команда {t}: опытных {experts}, новичков {novices}", 20)
        zone_mode = c.get("timezone_mode", "off")
        if zone_mode != "off":
            counts = [sum(p["timezone"] == z for p in members) for z in TIMEZONES]
            same_pairs = sum(count * (count - 1) // 2 for count in counts)
            violations = len(members) * (len(members) - 1) // 2 - same_pairs if zone_mode == "same" else same_pairs
            description = "одинаковые пояса" if zone_mode == "same" else "все пояса разные"
            distribution = ", ".join(f"МСК+{z}: {count}" for z, count in zip(TIMEZONES, counts) if count)
            add(f"timezone-{t}", "timezone", c.get("timezone_severity", "hard"), violations == 0,
                f"Команда {t}: {description}; {distribution}; нарушающих пар: {violations}",
                violations * c.get("timezone_weight", 5))
    for r in rules:
        a = assignment[r["participant_ids"][0]]
        kind = r["type"]
        if kind == "fixed":
            ok = a == r["team"]
            detail = f"{r['participant_ids'][0]} → команда {r['team']} (фактически {a})"
        else:
            b = assignment[r["participant_ids"][1]]
            ok = (a == b) if kind == "together" else (a != b)
            detail = f"{' / '.join(r['participant_ids'])}: команды {a}, {b}"
        add(r["id"], kind, r["severity"], ok, detail, r.get("weight", 5))
    totals = [t["total"] for t in teams]
    return dict(teams=teams, rules_report=report, metrics=dict(
        spread=max(totals) - min(totals), total_points=sum(totals),
        soft_penalty=sum(r["penalty"] for r in report),
        soft_violations=sum(r["severity"] == "soft" and not r["satisfied"] for r in report)))


def solve(request):
    people, c, k, low, high, mode, mentor, seed, seconds, rules = validate(request)
    model = cp_model.CpModel()
    x = {(p["id"], t): model.new_bool_var(f"x_{i}_{t}")
         for i, p in enumerate(people) for t in range(1, k + 1)}
    for p in people:
        model.add_exactly_one(x[p["id"], t] for t in range(1, k + 1))
    penalties, assumptions = [], {}

    def hard_guard(label):
        guard = model.new_bool_var(f"guard_{len(assumptions)}")
        model.add_assumption(guard)
        assumptions[guard.index] = label
        return guard

    capacity = hard_guard("Численность команд")
    zone_mode = c.get("timezone_mode", "off")
    zone_severity = c.get("timezone_severity", "hard")
    totals = []
    for t in range(1, k + 1):
        count = sum(x[p["id"], t] for p in people)
        model.add(count >= low).only_enforce_if(capacity)
        model.add(count <= high).only_enforce_if(capacity)
        total = model.new_int_var(0, 30000, f"total_{t}")
        model.add(total == sum(p["points"] * x[p["id"], t] for p in people))
        totals.append(total)
        if zone_mode != "off":
            # Aggregate by four categories instead of introducing O(N² × K) pair variables.
            counts = []
            for z in TIMEZONES:
                count_z = model.new_int_var(0, len(people), f"zone_{t}_{z}")
                model.add(count_z == sum(x[p["id"], t] for p in people if p.get("timezone", DEFAULT_TIMEZONE) == z))
                counts.append(count_z)
            if zone_severity == "hard":
                guard = hard_guard(f"Часовые пояса команды {t}: {'одинаковые' if zone_mode == 'same' else 'все разные'}")
                if zone_mode == "same":
                    present = []
                    for z, count_z in zip(TIMEZONES, counts):
                        has_zone = model.new_bool_var(f"has_zone_{t}_{z}")
                        model.add(count_z >= 1).only_enforce_if(has_zone)
                        model.add(count_z == 0).only_enforce_if(has_zone.Not())
                        present.append(has_zone)
                    model.add(sum(present) <= 1).only_enforce_if(guard)
                else:
                    for count_z in counts:
                        model.add(count_z <= 1).only_enforce_if(guard)
            else:
                weight = c.get("timezone_weight", 5)
                if zone_mode == "same":
                    for a in range(4):
                        for b in range(a + 1, 4):
                            pairs = model.new_int_var(0, len(people) ** 2, f"cross_zone_{t}_{a}_{b}")
                            model.add_multiplication_equality(pairs, [counts[a], counts[b]])
                            penalties.append(weight * pairs)
                else:
                    for z, count_z in zip(TIMEZONES, counts):
                        square = model.new_int_var(0, len(people) ** 2, f"zone_square_{t}_{z}")
                        pairs = model.new_int_var(0, len(people) ** 2, f"same_zone_{t}_{z}")
                        model.add_multiplication_equality(square, [count_z, count_z])
                        model.add(2 * pairs == square - count_z)
                        penalties.append(weight * pairs)
        if mentor != "off":
            has_novice = model.new_bool_var(f"novices_{t}")
            novice_count = sum(x[p["id"], t] for p in people if p["points"] <= 25)
            expert_count = sum(x[p["id"], t] for p in people if p["points"] >= 75)
            model.add(novice_count >= 1).only_enforce_if(has_novice)
            model.add(novice_count == 0).only_enforce_if(has_novice.Not())
            if mentor == "hard":
                guard = hard_guard(f"Наставничество в команде {t}")
                model.add(expert_count >= 1).only_enforce_if([guard, has_novice])
            else:
                bad = model.new_bool_var(f"mentor_bad_{t}")
                model.add(expert_count >= 1).only_enforce_if([has_novice, bad.Not()])
                penalties.append(20 * bad)
    for r in rules:
        a = r["participant_ids"][0]
        if r["severity"] == "hard":
            guard = hard_guard(f"Правило {r['id']}: {r['type']} {', '.join(r['participant_ids'])}")
        else:
            bad = model.new_bool_var(f"bad_{r['id']}")
            guard = bad.Not()
            penalties.append(r.get("weight", 5) * bad)
        if r["type"] == "fixed":
            model.add(x[a, r["team"]] == 1).only_enforce_if(guard)
        else:
            b = r["participant_ids"][1]
            for t in range(1, k + 1):
                constraint = (x[a, t] == x[b, t]) if r["type"] == "together" else (x[a, t] + x[b, t] <= 1)
                model.add(constraint).only_enforce_if(guard)
    highest = model.new_int_var(0, 30000, "highest")
    lowest = model.new_int_var(0, 30000, "lowest")
    model.add_max_equality(highest, totals)
    model.add_min_equality(lowest, totals)
    # One point of spread costs one penalty unit. Soft wishes remain active in random mode.
    primary = sum(penalties) + (highest - lowest if mode == "balanced" else 0)
    rng = random.Random(seed)
    noise = sum(rng.randint(0, 100) * v for v in x.values())
    model.minimize((100 * len(people) + 1) * primary + noise)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.random_seed = seed
    solver.parameters.num_search_workers = 1
    status = solver.solve(model)
    meta = dict(status=solver.status_name(status), elapsed_seconds=round(solver.wall_time, 3), seed=seed,
                engine="OR-Tools CP-SAT", engine_version=__import__("ortools").__version__)
    if status == cp_model.INFEASIBLE:
        meta["conflicts"] = [assumptions.get(i, str(i)) for i in solver.sufficient_assumptions_for_infeasibility()]
        meta["message"] = "Жёсткие ограничения несовместимы. Указан достаточный, не обязательно минимальный набор конфликтов."
        return meta
    if status == cp_model.MODEL_INVALID:
        raise RuntimeError("Invalid CP-SAT model")
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        meta["message"] = "За лимит решение не найдено; это не доказывает невозможность распределения."
        return meta
    assignment = {p["id"]: next(t for t in range(1, k + 1) if solver.value(x[p["id"], t])) for p in people}
    result = evaluate(request, assignment)
    if any(r["severity"] == "hard" and not r["satisfied"] for r in result["rules_report"]):
        raise RuntimeError("Независимая проверка отклонила состав")
    result.update(meta)
    result["metrics"]["primary_objective"] = result["metrics"]["soft_penalty"] + (result["metrics"]["spread"] if mode == "balanced" else 0)
    result["message"] = "Оптимум доказан для заданной целевой функции." if status == cp_model.OPTIMAL else "Найден допустимый состав, оптимальность не доказана."
    return result
