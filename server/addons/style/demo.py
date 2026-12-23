"""The style add-on's sample data for the demo household (core/demo.py): messages one made-up person pasted, in English
and Hebrew, what is counted in them (really counted, by ``measure.py``) and the cards a learning would write."""

from collections import defaultdict
from typing import Dict, List, Tuple

from core.addons import DemoContext, StyleItem
from core.users import User
from addons.style import learner, measure, sources, store, words
from addons.style.addon import addon

ENGLISH = """
hey! are we still on for tuesday?
running 10 min late, sorry
haha that's exactly what I said
sounds good, see you there
can you send me the slides when you get a sec?
nice, thanks!
yep
I'll bring the snacks
no worries at all
ok so the plan is climbing first and then food
want to grab coffee before the meeting?
just left the office
haha no way
that works for me
could we do half an hour later?
Biscuit says hi 🐶
hey! did the package show up?
all good, take your time
yep
I'll check and get back to you tonight
let's skip this week, I'm wiped
perfect, thanks!
is it ok if Jamie joins?
hey! happy birthday!! dinner's on me 🎉
sounds good
almost there, two more stops
"""
HEBREW = """
היי, מה קורה?
בדיוק יצאתי, עוד רבע שעה אצלך
חחח ברור
סבבה
אפשר לדחות לשבוע הבא?
איזה כיף, מזל טוב!! 🎉
תודה רבה, זה עזר ממש
מחר ב-18:00 נוח?
סבבה
שלחתי לך עכשיו במייל
חחח אין עליך
בטח, למה לא
היי, הגעתם בשלום?
אני בודק וחוזר אליך הערב
לא דחוף בכלל
יאללה סגור
עוד לא החלטנו, נדבר בשישי
סבבה
היי, רוצה לבוא איתנו לטיול בשבת?
כבר בדרך
חחח נכון
אין בעיה, קחו את הזמן
אפשר להביא גם את הכלב?
נשמע מעולה
יאללה סגור
תודה!
"""
MAIL = """Hi Taylor,

The slides for the spring launch are attached. I kept the first part short and moved the numbers to the end.

If anything looks off, tell me and I'll fix it today.

Thanks,
Sam"""

# (register, language) → the card, the user's own words with their meaning, and which messages are examples
CARDS: Dict[Tuple[str, str], Tuple[str, Tuple[Tuple[str, str], ...], Tuple[str, ...]]] = {
    ("chat", "en"): (
        "Opens with \"hey!\" when it has been a while, otherwise straight to the point.\n"
        "Friendly and light. One short line, no full stop at the end, often in lower case.\n"
        "Says yes with \"sounds good\", \"that works for me\" or just \"yep\". Asks with \"can you\" or \"could we\".\n"
        "Laughs with \"haha\". An emoji only for birthdays and the dog.\n"
        "Never formal, never \"Dear\" or \"Regards\".",
        (("wiped", "very tired"), ("all good", "it's fine, no need to do anything")),
        ("hey! are we still on for tuesday?", "running 10 min late, sorry", "that works for me",
         "I'll check and get back to you tonight", "let's skip this week, I'm wiped")),
    ("chat", "he"): (
        "Opens with \"היי\" and a comma, then the question. Uses the masculine form for themselves.\n"
        "Short and warm, one line, no full stop. Agrees with \"סבבה\" or \"יאללה סגור\".\n"
        "Laughs with \"חחח\". Two exclamation marks only for good news.\n"
        "Never \"שלום רב\" or \"בברכה\".",
        (("יאללה סגור", "agreed, it's settled"), ("אין עליך", "you're the best")),
        ("בדיוק יצאתי, עוד רבע שעה אצלך", "אפשר לדחות לשבוע הבא?", "אני בודק וחוזר אליך הערב", "אין בעיה, קחו את הזמן")),
}


@addon.demo
def demo_style(user: User, ctx: DemoContext) -> int:
    """Three pasted samples of the first demo user, learned: two cards with examples. Nothing for the others."""
    if ctx.index:
        return 0
    label = next(s.label for s in sources.own(user) if s.key == sources.SAMPLES)
    store.turn_on(user, sources.SAMPLES, label)
    groups: Dict[Tuple[str, str], List[StyleItem]] = defaultdict(list)
    for register, text in (("mail", MAIL), ("chat", HEBREW.strip()), ("chat", ENGLISH.strip())):
        store.add_sample(user, register, text)
    items = sources.sample_items(user, learner.PER_SOURCE)
    for i in items:
        groups[(i.register, words.language(i.text, user))].append(i)
    mask = words.Masker(("Jamie", "Taylor"), (), (user.name, "Sam"))
    learned = []
    for key, (card, own, examples) in CARDS.items():
        found = {i.text: i for i in groups[key]}
        learned.append({
            "register": key[0], "language": key[1], "measures": measure.measure(groups[key], mask), "card": card,
            "words": [{"word": w, "meaning": m} for w, m in own], "count": len(groups[key]), "sources": {sources.SAMPLES},
            "examples": [{"source": sources.SAMPLES, "chat": store.chat_hash(sources.SAMPLES, found[t].to_key),
                          "hash": words.digest(t), "text": mask.example(t)} for t in examples]})
    store.save_learned(user, learned, used={sources.SAMPLES}, left_out=set())
    store.note_read(user, {sources.SAMPLES: len(items)}, {})
    return len(items)
