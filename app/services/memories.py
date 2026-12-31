import re
import unicodedata
from collections import defaultdict
from datetime import timedelta, timezone
from uuid import UUID, uuid5

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Device, Event, Evidence

WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
RELATIVE = re.compile(r"\b(yesterday|today|tomorrow|last (?:" + "|".join(WEEKDAYS) + r"))\b", re.I)


def local_time(event):
    zone = timezone(timedelta(minutes=event.offset_minutes))
    return event.captured_at.astimezone(zone)


def resolve(sentence, event):
    day = local_time(event).date()

    def replace(match):
        key = match[0].casefold()
        if key.startswith("last "):
            target = WEEKDAYS.index(key.split()[1])
            delta = -((day.weekday() - target) % 7 or 7)
        else:
            delta = {"yesterday": -1, "today": 0, "tomorrow": 1}[key]
        try:
            return (day + timedelta(days=delta)).isoformat()
        except OverflowError:
            return match[0]

    return RELATIVE.sub(replace, sentence)


def events_for(uid):
    return (
        select(Event)
        .join(Device)
        .where(Device.user_id == uid)
        .order_by(Event.captured_at, Event.sequence, Event.device_id, Event.event_id)
    )


def normalized(text):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold()))


def qualifying_days(days):
    # Every qualifying window contains at least one consecutive triple.
    ordered = sorted(set(days))
    result = set()
    for a, b, c in zip(ordered, ordered[1:], ordered[2:]):
        if (c - a).days < 30:
            result.update((a, b, c))
    return result


def rebuild(db: Session, uid: UUID):
    db.flush()
    owned = events_for(uid).with_only_columns(Event.id).order_by(None)
    db.execute(
        delete(Evidence).where(Evidence.event_pk.in_(owned)),
        execution_options={"synchronize_session": False},
    )
    phrases = defaultdict(dict)
    for event in db.scalars(events_for(uid)):
        for raw in re.split(r"(?<=[.!?])\s+|[\r\n]+", event.text):
            sentence = raw.strip()
            key = normalized(sentence)
            if key:
                phrases[key].setdefault(event.id, (sentence, local_time(event).date()))
    for key, occurrences in phrases.items():
        explicit = key.startswith(("i decided ", "i will "))
        days = qualifying_days(day for _, day in occurrences.values())
        for pk, (sentence, day) in occurrences.items():
            if explicit:
                db.add(
                    Evidence(
                        memory_id=uuid5(uid, f"explicit:{pk}:{key}"),
                        event_pk=pk,
                        kind="explicit",
                        sentence=sentence,
                    )
                )
            if day in days:
                db.add(
                    Evidence(
                        memory_id=uuid5(uid, "repeat:" + key),
                        event_pk=pk,
                        kind="repeat",
                        sentence=sentence,
                    )
                )
    db.flush()


def memories(db, uid):
    rows = db.execute(
        select(Evidence, Event)
        .join(Event, Evidence.event_pk == Event.id)
        .join(Device, Event.device_id == Device.id)
        .where(Device.user_id == uid)
        .order_by(Event.captured_at.desc(), Event.id, Evidence.memory_id)
    )
    result = {}
    for link, event in rows:
        item = result.setdefault(
            link.memory_id,
            {
                "memory_id": link.memory_id,
                "kind": link.kind,
                "statement": resolve(link.sentence, event),
                "sources": [],
            },
        )
        item["sources"].append(
            {
                "id": event.id,
                "event_id": event.event_id,
                "device_id": event.device_id,
                "captured_at": local_time(event),
                "quote": link.sentence,
                "resolved": resolve(link.sentence, event),
            }
        )
    return list(result.values())


STOP = set(
    "a an the to of for what where which when why who how did do does have has i my me "
    "about tell say said make made please was is are on in at that with any and ever you can "
    "remember memory memories recall decided decide will plan plans planned repeated repeat "
    "often".split()
)
ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


def recall(db, uid, question):
    words = set(normalized(question).split())
    topics = words - STOP
    dates = set(ISO_DATE.findall(question))
    wants_repeat = bool(words & {"repeated", "repeat", "often"})
    decision = bool(words & {"decide", "decided", "decision", "decisions"})
    plan = bool(words & {"will", "plan", "plans", "planned"})
    topics -= {"decision", "decisions"}
    matches = []
    for item in memories(db, uid):
        quote = item["sources"][0]["quote"]
        phrase = normalized(quote)
        statement = item["statement"]
        if wants_repeat and item["kind"] != "repeat":
            continue
        # An explicit statement can also qualify by repetition. Cite it only once.
        if (
            not wants_repeat
            and item["kind"] == "repeat"
            and phrase.startswith(("i decided ", "i will "))
        ):
            continue
        if decision or plan:
            matched_decision = decision and phrase.startswith("i decided ")
            matched_plan = plan and phrase.startswith("i will ")
            if not (matched_decision or matched_plan):
                continue
        if dates and not dates.issubset(ISO_DATE.findall(statement + " " + quote)):
            continue
        searchable = set(phrase.split()) | set(normalized(statement).split())
        if not topics.issubset(searchable):
            continue
        if not topics and not (
            decision or plan or wants_repeat or words & {"memory", "memories", "remember"}
        ):
            continue
        matches.append(item)
        if len(matches) == 5:
            break
    answer = " ".join(item["statement"] for item in matches) or "I found no supporting memory."
    return {"answer": answer, "citations": matches}
