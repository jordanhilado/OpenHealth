"""Owner-only conversations and the vault's single Markdown coaching profile."""

import re
import secrets
from collections import Counter, defaultdict

from . import coach_data, connectors, insights, model, providers, store
from .model import Problem, text, valid_day


def preferences(p):
    r = model.RUNNER | p["runner"]
    units = "Imperial" if p["units"] == "us" else "Metric"
    pace = round(r["threshold_pace"] / (1 if p["units"] == "us" else 1.609344))
    sync = f"every {p['sync_minutes']} min" if p["sync_minutes"] else "off"
    return [
        f"Focus: {p['focus'] or 'Not set'}",
        f"Daily goals: {insights.hours_minutes(p['sleep_goal'])} sleep, {p['step_goal']:,} steps, "
        f"{p['kcal_goal']:,} active kcal",
        f"{units} units; {p['timezone']}; {p['theme']} appearance",
        f"Training load: {r['model']} ({r['discipline']}); fitness {r['ctl']} days, fatigue {r['atl']} days",
        f"Heart rate: resting {r['rest']}, threshold {r['threshold_hr']}, target {r['target']}, "
        f"speed-fit baseline {r['baseline']} bpm",
        f"Threshold pace: {pace // 60}:{pace % 60:02d} per {'mile' if p['units'] == 'us' else 'km'}; "
        f"FTP (W): run {r['run_ftp'] or 'unset'}, bike {r['bike_ftp'] or 'unset'}",
        f"Running report: {r['metric']}; treadmills {'included' if r['include_treadmill'] else 'excluded'}; "
        f"excluded runs {'shown' if r['show_excluded'] else 'hidden'}",
        f"Device sync: {sync}; automatic FIT {'on' if p['auto_fit'] else 'off'}; "
        f"COROS sleep matching {'on' if p['sleep_samples'] else 'off'}",
    ]


def plans(entries, today):
    groups = defaultdict(list)
    for row in entries:
        if row["kind"] == "scheduled":
            groups[row.get("plan") or "Individual workouts"].append(row)
    for label, rows in groups.items():
        rows.sort(key=lambda i: (i["day"], i.get("time", "")))
        done = sum(i["done"] for i in rows)
        paused = sum(not i["done"] and i.get("paused", False) for i in rows)
        status = f"{done}/{len(rows)} complete" + (f", {paused} paused" if paused else "")
        yield f"{label} ({rows[0]['day']} to {rows[-1]['day']}): {status}"
        for i in rows:
            if not i["done"]:
                state = "paused" if i.get("paused") else "overdue" if i["day"] < today else "planned"
                when = f"{i['day']} {i.get('time', '')[:5]}".strip()
                yield f"{when}: {i['title']} ({i['sport']}, {insights.hours_minutes(i['duration'])}, {state})"


def device_status(db):
    return {c.source: c.connected(db) for c in connectors.all()}


def sources(entries, connected):
    groups = defaultdict(list)
    for row in entries:
        if row["kind"] not in ("chat", "memory", "custom_chart") and not model.retired(row):
            groups[row["source"]].append(row)
    for name, active in connected.items():
        yield f"{name}: " + ("connected" if active else "not connected")
    for name, rows in sorted(groups.items()):
        days = [i["day"] for i in rows]
        counts = Counter(i["kind"] for i in rows)
        kinds = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in sorted(counts.items()))
        yield f"{name}: {kinds} ({min(days)} to {max(days)})"
    if not groups:
        yield "No data recorded yet."


def memory(entries, profile, connected, *, excerpt=False):
    # Project live vault facts on read, including after background sync, API ingestion and restore.
    notes = next((i["note"] for i in entries if i["kind"] == "memory"), "")
    sections = [("Preferences", preferences(profile)),
                ("Training plan", list(plans(entries, model.today(profile))) or ["No scheduled workouts."]),
                ("Data sources", sources(entries, connected))]
    if excerpt and len(notes) > 4200:
        notes = notes[:2100] + "\n… [shortened]\n" + notes[-2100:]
    parts = ["# Coach profile", "## Notes", notes or "No notes yet."]
    for heading, lines in sections:
        body = "\n".join(f"- {line}" for line in lines)
        parts += [f"## {heading}", coach_data.clip(body, 1700) if excerpt else body]
    return {"markdown": "\n\n".join(parts) + "\n", "notes": notes, "revision": store.digest(notes)}


def conversations(entries):
    # A conversation is rooted at its first turn. Pre-threading turns are already valid standalone chats.
    groups = defaultdict(list)
    for row in entries:  # newest rowid first, including turns sent during the same second
        if row["kind"] == "chat":
            groups[row.get("conversation", row["id"])].append(row)
    result = []
    for uid, turns in groups.items():
        root = turns[-1]
        result.append({"id": uid, "title": root.get("title") or root["question"][:80],
                       "pinned": root.get("pinned", False), "updated": turns[0]["updated"], "turns": turns[::-1]})
    return sorted(result, key=lambda t: not t["pinned"])


def workspace(entries, profile, connected):
    return {"memory": memory(entries, profile, connected), "conversations": conversations(entries)}


def current_notes(db):
    row = db.execute("SELECT * FROM entries WHERE kind='memory'").fetchone()
    return store.item(row) if row else {"note": "", "origins": {}}


def save_notes(db, notes, origins):
    if notes.strip():
        body = {"title": "memory.md", "note": notes, "origins": origins}
        store.save(db, "memory", model.today(store.get(db, "profile")), "Manual", body, external="memory.md")
    else:
        db.execute("DELETE FROM entries WHERE kind='memory'")


def edit_memory(db, data):
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = current_notes(db)
        if data.get("revision") != store.digest(old["note"]):
            raise Problem("Memory has changed. Copy your edits and reopen memory.md before saving.", 409)
        notes = data.get("notes")
        text(notes, "Markdown notes", max(64000, len(old["note"])), False)
        # Changing an automatically saved line transfers ownership to the user.
        lines = set(notes.splitlines())
        save_notes(db, notes, {line: ids for line, ids in old.get("origins", {}).items() if line in lines})


def memory_intent(question):
    """Only retain statements by the owner, never assistant guesses or text from retrieved records."""
    candidates = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", question):
        if sentence.endswith("?"):
            continue
        command = re.fullmatch(r"(?:please\s+)?(remember|forget)(?:\s+that)?[,:]?\s+(.+)", sentence, re.I)
        if command and sentence == question:
            return command[1].lower(), text(command[2], "Memory statement", 500), []
        if command and command[1].lower() == "remember":
            return "learn", text(command[2], "Memory statement", 500), []
        if len(sentence) > 500 or not re.match(r"(?:I|my)\b", sentence, re.I):
            continue
        if re.match(r"(?:I (?:prefer|usually|always|avoid|can only train|train on|want to (?:run|train|build))"
                    r"|I(?:'m|’m| am) training for|my (?:training )?(?:goal|target|preference|schedule) is)\s+\S",
                    sentence, re.I):
            return "learn", sentence.rstrip(".!"), []
        if re.search(r"\b(train(?:ing)?|workouts?|runs?|running|rides?|cycling|swim(?:ming)?|fitness|sleep|"
                     r"gym|races?|marathon|goals?|schedule|coaching)\b", sentence, re.I):
            candidates.append(sentence)
    return None, None, candidates


def remove_lines(notes, origins, removed):
    lines = []
    for line in notes.splitlines():
        if line in removed:
            removed.remove(line)
            origins.pop(line)
        else:
            lines.append(line)
    return "\n".join(lines).strip("\n")


def update_memory(db, uid, intent, fact):
    if not intent:
        return ""
    doc = current_notes(db)
    notes, origins = doc["note"], doc.get("origins", {})
    key = fact.rstrip(".!").casefold()
    if intent == "forget":
        removed = {line for line in origins if key == line[2:].rstrip(".!").casefold()}
        if not removed:
            return "No matching chat note. You can edit or remove any line in memory.md."
        notes = remove_lines(notes, origins, removed)
        message = "Removed from memory.md."
    else:
        line = next((line for line in notes.splitlines() if line.removeprefix("- ").rstrip(".!").casefold() == key), None)
        if line and line not in origins:
            return "Already in memory.md."
        if not line:
            correction = re.match(r"my ((?:training )?goal|schedule|target) is now ", key)
            if correction:
                prefix = f"- my {correction[1]} is "
                notes = remove_lines(notes, origins, {s for s in origins if s.casefold().startswith(prefix)})
            line = f"- {fact}"
            notes = f"{notes}\n{line}" if notes else line
            origins[line] = []
        if uid not in origins[line]:
            origins[line].append(uid)
        message = "Saved to memory.md."
    save_notes(db, notes, origins)
    return message


def root_turn(db, uid):
    row = store.item(store.find(db, uid))
    if row["kind"] != "chat" or row.get("conversation"):
        raise Problem("Conversation not found.", 404)
    return row


def edit_conversation(db, uid, data):
    if not data.keys() & {"pinned", "title"}:
        raise Problem("Provide a new title or pin state.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        root = root_turn(db, uid)
        if "title" in data:
            root["title"] = text(data["title"], "Conversation title", 120)
        if "pinned" in data:
            root["pinned"] = data["pinned"]
        body = model.clean("chat", root)
        db.execute("UPDATE entries SET body=? WHERE id=?", (store.encoded(body), uid))


def delete_conversation(db, uid):
    with db:
        db.execute("BEGIN IMMEDIATE")
        root_turn(db, uid)
        db.execute("DELETE FROM entries WHERE kind='chat' AND (id=? OR json_extract(body,'$.conversation')=?)",
                   (uid, uid))
        doc = current_notes(db)
        origins = doc.get("origins", {})
        if any(uid in ids for ids in origins.values()):
            origins = {line: [i for i in ids if i != uid] for line, ids in origins.items()}
            notes = remove_lines(doc["note"], origins, {line for line, ids in origins.items() if not ids})
            save_notes(db, notes, origins)


def chat_history(turns, current):
    history = []
    for turn in turns:
        if turn.get("mode") != current["mode"]:
            continue
        if any(turn.get(k) and not current[k] for k in ("memory", "private")):
            continue
        if turn.get("refs", []) != current["refs"] or any(turn.get(k) != current.get(k) for k in ("from", "to")):
            continue
        history += [{"role": "user", "content": turn["question"][:1000]},
                    {"role": "assistant", "content": turn["answer"][:1000]}]
    return history[-8:]


def ask(db, key, data):
    epoch = store.get(db, "coach_epoch")
    p = store.get(db, "profile")
    entries = store.rows(db)
    question = text(data.get("question"), "Question", 2000)
    mode = text(data.get("mode", "local"), "Coach mode")
    turn = {"question": question, "mode": mode, "memory": data.get("memory") is True,
            "private": data.get("private") is True}
    turns = []
    if data.get("conversation") is not None:
        uid = text(data["conversation"], "Conversation")
        root_turn(db, uid)
        turn["conversation"] = uid
        turns = [i for i in reversed(entries) if i["kind"] == "chat" and i.get("conversation", i["id"]) == uid]
    previous = turns[-1] if turns else {}
    previous_refs = previous.get("refs", []) if mode == previous.get("mode") else []
    turn["refs"] = model.coach_refs(data.get("refs", previous_refs))
    if not turn["refs"]:
        for field in ("from", "to"):
            if value := data.get(field, previous.get(field)):
                turn[field] = valid_day(value)
    intent, fact, candidates = memory_intent(question)
    command = intent in ("remember", "forget")
    archive = coach_data.Archive(db, entries, p, turn)
    if command or (mode == "local" and intent and question.rstrip(".!") == fact):
        turn["mode"] = "local"
    else:
        connected = device_status(db)
        if mode == "local":
            turn["answer"] = coach_data.local_answer(archive, memory(entries, p, connected), preferences(p))
        else:
            config = providers.selected(db, key, mode, data.get("consent"))
            doc = memory(entries, p, connected, excerpt=True) if turn["memory"] else None
            turn["answer"], selected = coach_data.model_answer(archive, doc, config, chat_history(turns, turn), candidates)
            if selected:
                intent, fact = "learn", selected

    # Don't hold a write transaction over inference, or resurrect a chat erased while it was in flight.
    with db:
        db.execute("BEGIN IMMEDIATE")
        if store.get(db, "coach_epoch") != epoch:
            raise Problem("The vault was erased while Coach was working.", 409)
        if "conversation" in turn:
            root_turn(db, turn["conversation"])
        turn_id = secrets.token_hex(12)
        uid = turn.get("conversation", turn_id)
        change = update_memory(db, uid, intent, fact)
        turn.setdefault("answer", change)
        store.save(db, "chat", model.today(p), "Manual", turn, insert_id=turn_id)
    return {"answer": turn["answer"], "conversation": uid, "memory_change": change}
