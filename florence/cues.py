"""Cue lists: the rule-based reader.

They do three jobs. They are the second reader that must agree with the model
before a count changes. They are the whole reader when the model file is
missing. And they find the words code needs (which kind was named, what was
negated, who it happened to) so every decision can point at her text.
"""
from __future__ import annotations

import contextvars
import re
from dataclasses import dataclass, field

from .quantities import find_drug

KINDS = ["seizure", "fall", "sleep", "food", "mood_behavior", "illness", "dose_event",
         "med_statement", "doctor_question", "note", "none"]
STATUSES = ["happened", "did_not_happen", "unsure", "hypothetical", "not_about_child", "old_history"]
INTENTS = ["log", "correct", "remove", "undo", "recall", "onepager", "advice", "chat"]

KIND_LABEL = {
    "seizure": "seizure", "fall": "fall", "sleep": "sleep", "food": "food", "mood_behavior": "mood",
    "illness": "illness", "dose_event": "dose", "med_statement": "medicine",
    "doctor_question": "question for the doctor", "note": "note", "none": "note",
}

_I = re.I


def _rx(s: str) -> re.Pattern:
    return re.compile(s, _I)


_SEIZURE_WORDS = (r"seizures?|seizing|seized(?!\s+up\s+(?:his|her|my|the|carrying|lifting)\b)(?!\s+(?:my|our|their)\b)|siezures?|sezures?|seazures?|seisures?|seizurs?|seizers?|seizure-?like|"
                  r"sz|szs|convulsions?|convulsing|convulsed|convulsi[o\u00f3]n(?:es)?|absence\s+seizures?|absences|"
                  r"staring\s+spells?|tonic[- ]clonic|grand\s+mal|petit\s+mal|drop\s+attacks?|drop\s+seizures?|"
                  r"cluster\s+of\s+seizures|ataque")
KIND_CUES: list[tuple[str, re.Pattern]] = [
    ("dose_event", _rx(
        r"\b(?:forgot|forget|missed|skipped|late|extra|spit\s+(?:it\s+|them\s+)?out|spat\s+(?:it\s+)?out|refused|"
        r"wouldn'?t\s+take|didn'?t\s+take|threw\s+up)\b[^.]{0,30}\b(?:meds?|medicines?|medications?|dose|doses|pills?|"
        r"keppra|kepra|clobazam|cloba|onfi|depakote|lamictal|trileptal|topamax|epidiolex|levetiracetam|melatonin)\b"
        r"|\b(?:meds?|dose|keppra|kepra|kep|clobazam|cloba|onfi|depakote|lamictal|trileptal|topamax|epidiolex|levetiracetam)\b[^.]{0,25}\b(?:late|missed|forgot|skipped)\b"
        r"|\b(?:gave|given|givn|gve|did|done)\b[^.]{0,25}\b(?:meds?|keppra|kepra|kep|clobazam|cloba|onfi|depakote|lamictal|trileptal|topamax|"
        r"epidiolex|levetiracetam)\b(?![^.]{0,20}\b(?:daily|a\s+day|per\s+day|twice\s+a|bid|every\s+day)\b)"
        r"|\b(?:meds?|keppra|kepra|kep|clobazam|cloba|onfi|depakote|lamictal|trileptal|topamax|epidiolex|levetiracetam)\b"
        r"(?:\s*(?:\+|&|and)\s*\w+)?[^.]{0,20}\b(?:given|givn|gave|on\s+time|done|in\s+him|went\s+down|down\s+(?:fine|ok|easy))\b"
        r"|\b(?:gave|given|give|giving)\b[^.]{0,30}\b(?:meds?|medicines?|dose|doses|pills?|keppra|clobazam|onfi|depakote|lamictal|"
        r"trileptal|topamax|epidiolex|levetiracetam)\b[^.]{0,15}\b(?:twice|again|two\s+times|double)\b"
        r"|\b(?:double|doubled|extra)\s+(?:dose|doses|dosed)\b"
        r"|\b(?:gave|give|given|giving|used|did|administered)\b[^.]{0,20}\b(?:rescue|nose\s+spray|nasal\s+spray|diastat|valtoco|nayzilam|midazolam|versed)\b"
        r"|\b(?:rescue\s+med(?:s|icine|ication)?|nose\s+spray|diastat|valtoco|nayzilam)\b[^.]{0,20}\b(?:given|at\s+\d)")),
    ("med_statement", _rx(
        r"\b(?:on|takes?|taking|started|start|starting|stopped|stop|stopping|upped|up|raised|increased|increase|"
        r"lowered|lower|decreased|decrease|weaned|weaning|switched|switching|changed|bumped|dose|now|went\s+up|"
        r"went\s+down|is\s+at|at)\b[^.]{0,30}\b(?:keppra|kepra|levetiracetam|clobazam|onfi|sympazan|depakote|"
        r"valproate|lamictal|lamotrigine|trileptal|oxcarbazepine|topamax|topiramate|zonegran|zonisamide|"
        r"ethosuximide|zarontin|epidiolex|cbd|fycompa|briviact|vimpat|banzel|xcopri|fintepla|diacomit|"
        r"phenobarb(?:ital)?|klonopin|clonazepam|melatonin|risperdal|risperidone|abilify|guanfacine|intuniv|"
        r"clonidine|ritalin|concerta|zoloft)\b"
        r"|\b(?:keppra|kepra|levetiracetam|clobazam|onfi|depakote|lamictal|trileptal|topamax|epidiolex|fycompa|"
        r"briviact|vimpat|banzel|xcopri|fintepla|melatonin|clonidine|risperdal)\b[^.]{0,25}"
        r"(?:\d|\bhalf\b|twice|daily|once|morning|night|bedtime|upped|increased|stopped|started|lowered|decreased)"
        r"|\b(?:actually\s+)?(?:it'?s|its|it\s+is)\s+\d+(?:\.\d+)?\s*(?:mg|ml|mgs)\b(?:\s+now)?"
        r"|\b(?:his|the)\s+(?:dose|meds?|medicine|medication)\s+(?:went|is|was|got)\s+(?:up|down|changed|increased|decreased)")),
    ("doctor_question", _rx(
        r"\b(?:ask\s+(?:the\s+|his\s+|dr\.?\s+)?(?:neuro|neurologist|doctor|dr\.?|doc|ped|pediatrician|nurse|epileptologist)|"
        r"question\s+for\s+(?:the\s+|his\s+|dr\.?\s*)?(?:neuro|neurologist|doctor|dr|doc|ped)|"
        r"(?:add|put)\s+(?:that\s+|this\s+|it\s+)?(?:to|on)\s+(?:my|the|his|our)\s+(?:(?:dr|doc|doctor|neuro|neurologist|ped)'?s?\s+)?(?:questions|question\s+list|list)|for\s+my\s+list|"
        r"(?:dr|doc|doctor|neuro|neurologist|ped)'?s?\s+(?:list|questions?\s+list)|"
        r"(?:for|to|q\s+for|question\s+for)\s+(?:dr\.?|doctor)\s+[a-z]+(?=\s*:)|want\s+to\s+ask|wanna\s+ask|need\s+to\s+ask|remind\s+me\s+to\s+ask|bring\s+(?:it\s+|that\s+)?up\s+with|"
        r"questions?\s+for\s+(?:friday|monday|tuesday|wednesday|thursday|the\s+visit|the\s+appt|the\s+appointment))\b")),
    ("seizure", _rx(rf"\b(?:{_SEIZURE_WORDS})\b|\b(?:had|has|having)\s+(?:a\s+|another\s+|2\s+|two\s+)?(?:\w+\s+)?fits?\b")),
    ("fall", _rx(r"\b(?:fell|fel|falls?|fallen|falling|tripped|tripd|triped|trips?|tripping|slipped|slipd|slipping|stumbled|stumbling|tumbled|face\s*-?\s*planted|"
                 r"se\s+cay[o\u00f3]|rolled\s+off|went\s+down\s+hard|wiped\s+out\s+(?:on|off)|took\s+a\s+(?:tumble|spill|header)|toppled)\b(?!\s+asleep)")),
    ("illness", _rx(
        r"\b(?:fever|temp(?:erature)?\s*(?:of\s*|was\s*|is\s*)?\d|febrile|sick|ill|vomit(?:ed|ing|s)?|threw\s+up|"
        r"throwing\s+up|puk(?:e|ed|ing)|a\s+cold|cough(?:ing|s|ed)?|flu|covid|rsv|strep|rash|ear\s+infection|"
        r"infection|congested|congestion|runny\s+nose|diarrhea|stomach\s+(?:bug|ache)|tummy\s+ache|"
        r"emergency\s+room|the\s+er\b|to\s+er\b|urgent\s+care|hospital|ambulance|911|fiebre|enfermo)\b")),
    ("sleep", _rx(
        r"\b(?:slept|sleep|sleeping|asleep|nap(?:s|ped|ping)?|woke|wakes?|waking|awake|insomnia|"
        r"up\s+all\s+night|up\s+at\s+\d|night\s+wakings?|durmi[o\u00f3]|fell\s+asleep|fall(?:ing)?\s+asleep|"
        r"restless\s+night|bad\s+night|rough\s+night|good\s+night'?s?\s+sleep|up\s+(?:till|until|til)\s|stayed\s+up|"
        r"couldn'?t\s+(?:fall\s+)?(?:sleep|settle)|wouldn'?t\s+(?:go\s+to\s+)?sleep)\b")),
    ("food", _rx(
        r"\b(?:ate|eat|eats|eating|appetite|hungry|drank|drink|drinking|snack(?:s|ed)?|meals?|food|picky|fed|"
        r"feeding|bottle|com[i\u00ed]o|(?:\d+|a\s+few|two|three|couple(?:\s+of)?)\s+bites?|bites?\s+of|skipped\s+(?:breakfast|lunch|dinner)|barely\s+touched|"
        r"(?:wouldn'?t|didn'?t|won'?t|refused\s+to)\s+(?:touch|eat)|refused\s+(?:his\s+)?(?:breakfast|lunch|dinner|food))\b")),
    ("mood_behavior", _rx(
        r"\b(?:meltdowns?|meltdwns?|melt(?:ed|ing)?\s*down|(?:he|sam)\s+bit\s+(?!(?:his|her)\s+(?:own\s+)?(?:tongue|lip|cheek)|into|down)\w+|tantrums?|threw\s+an?\s+(?:\w+\s+)?fit|pitched\s+a\s+fit|hissy\s+fit|"
        r"freak(?:ed|ing)?\s+out|lost\s+it|lost\s+his\s+(?:mind|temper|marbles|cool)|cranky|grumpy|irritable|happy|sad|kicked|kicking|pushed\s+(?:a|another|his|her)|"
        r"bit\s+(?:a|another)\s+(?:kid|child|boy|girl|classmate)|"
        r"upset|angry|mad|aggressive|hitting(?!\s+(?:his|her)\s+(?:head|hed|face|chin))|hit\s+(?:me|his|her|the|a)(?!\s+(?:head|hed|face|chin|nose|mouth|knee|arm|leg|back|chair|table|floor|wall|ground|door))|biting|bit\s+(?:me|his|her)(?!\s+(?:tongue|lip|cheek))|scream(?:ed|ing)?|"
        r"cry(?:ing)?|cried|anxious|scared(?!\s+(?:he|that))|frightened|calm|mood|hyper|stimming|overstimulated|dysregulated|regulated|zoned\s+out|"
        r"spaced\s+out|stared\s+off|staring\s+off|out\s+of\s+it|rough\s+(?:morning|day|afternoon|evening)|"
        r"good\s+(?:day|morning|mood)|great\s+(?:day|mood)|bad\s+(?:day|mood)|twitchy|clingy|whiny|silly|giggly|"
        r"lethargic|tired|exhausted|sleepier|sleepy|drowsy|wiped\s+out(?!\s+(?:on|off))|worn\s+out|groggy|dazed|sensory|elopement|eloped|ran\s+off)\b")),
    ("note", _rx(r"\b(?:therapy|speech|\bot\b|\bpt\b|aba|eeg|mri|appointment|appt|new\s+word|first\s+word|said\s+\w+\s+for\s+the\s+first|iep)\b")),
]


_SEIZURE_NOUN = _rx(r"\s+(?:action\s+)?(?:plan|meds?|medicines?|medications?|log|diary|journal|doctor|clinic|dog|monitor|mat|"
                    r"watch|precautions|protocol|team|nurse|threshold|binder|app|tracker|kit|support|group|awareness|training|foundation|types?|videos?)\b")


@dataclass
class KindHit:
    kind: str
    start: int
    end: int
    word: str


def kind_hits(text: str) -> list[KindHit]:
    out: list[KindHit] = []
    for kind, pat in KIND_CUES:
        for m in pat.finditer(text):
            out.append(KindHit(kind, m.start(), m.end(), m.group(0)))
    # "fell asleep" is sleep, not a fall
    out = [h for h in out if not (h.kind == "fall" and re.match(r"f[ae]ll(?:ing)?\s+(?:back\s+)?asleep", text[h.start:h.start + 25], _I))]
    # "his seizure plan", "seizure meds": the word names a thing, not an event
    out = [h for h in out if not (h.kind == "seizure" and _SEIZURE_NOUN.match(text, h.end))]
    out.sort(key=lambda h: h.start)
    return out


def first_kind(text: str) -> str | None:
    order = [k for k, _ in KIND_CUES]
    hits = kind_hits(text)
    if not hits:
        return None
    if any(h.kind == "doctor_question" for h in hits):
        return "doctor_question"  # "question for the neuro: can we move his keppra to 7"
    hits.sort(key=lambda h: (order.index(h.kind), h.start))
    return hits[0].kind


# ------------------------------------------------------------------ flags

_NEG_BEFORE = _rx(r"\b(?:no|zero|0|not\s+(?:a|one|any|a\s+single)|without\s+(?:a|any)|nothing\s+like\s+a|free\s+of)\s+(?:\w+\s+){0,2}$")
_NEG_VERB = _rx(r"\b(?:didn'?t|didnt|did\s+not|hasn'?t|hasnt|has\s+not|haven'?t|hadn'?t|wasn'?t|wasnt|never|no\s+more|isn'?t|aint)\s+(?:\w+\s+){0,3}$")
_NEG_AFTER = _rx(r"^\s*-?\s*(?:free|none)\b")
_REPORT_NEG = _rx(r"\b(?:never|didn'?t|did\s+not|forgot\s+to|haven'?t|hadn'?t|not\s+yet)\s+(?:\w+\s+)?(?:log(?:ged)?|tell|told|"
                  r"mention(?:ed)?|write|wrote|record(?:ed)?|text(?:ed)?|send|sent|say|said|put|add(?:ed)?|report(?:ed)?)\b")
_NOT_EXIST_EXCEPT = _rx(r"\b(?:didn'?t|did\s+not|won'?t|wouldn'?t|couldn'?t|can'?t|doesn'?t)\s+(?:stop|end|let\s+up|quit|wake|respond)\b")

HYPO = _rx(r"\b(?:if(?!\s+(?:it\s+was|that\s+was))|in\s+case|incase|dreamt|dream(?:ed|ing|s)?\s+(?:that\s+)?(?:he|sam|about)|nightmares?|googl\w+|read(?:ing)?\s+(?:up\s+)?(?:about|on)\s+seiz\w+|what\s+if|should\s+i|should\s+we|he'?ll|will\s+he|going\s+to|gonna|"
           r"plan(?:ning|s)?\s+to|wants?\s+to\s+(?:try|start|switch|up|increase|lower|add|wean)|want\s+to\s+try|"
           r"try(?:ing)?\s+(?:him\s+on|to\s+start)|next\s+(?:week|time|month)|worried|afraid|scared\s+(?:he|that)|"
           r"nervous|hope\s+he\s+doesn'?t|in\s+the\s+future|tomorrow|tmrw|starting\s+(?:next|on)|"
           r"thinking\s+about|considering|every\s+time\s+he|whenever\s+he|almost\s+(?:used|gave|had\s+to|called)|nearly\s+(?:used|gave|called)|"
           r"(?:was|were)\s+about\s+to\s+(?:use|give|call)|(?:might|may|could)\s+(?:be|get|make|feel|become)|"
           r"(?:i'?m|im|i\s+am|i\s+was|i\s+get|i\s+keep)\s+(?:so\s+|always\s+|just\s+)?(?:convinced|terrified|paranoid|panicking|thinking))\b")
_NOT_SURE_IF = _rx(r"\bnot\s+sure\s+if\b|\bidk\s+if\b")
UNSURE = _rx(r"\b(?:i\s+think|i\s+thought|maybe|not\s+sure|unsure|might\s+have\s+(?:been|had)|may\s+have|possibly|probably|"
             r"could\s+have\s+been|could'?ve\s+been|idk|i\s+don'?t\s+know\s+if|i\s+guess|looked\s+like|seemed\s+like|"
             r"kind\s+of\s+like|kinda\s+like|sort\s+of\s+like|almost\s+like|i\s+wonder\s+if|possible|\?{1,}\s*$)")
HISTORY_GATE = _rx(r"\b(?:when\s+he\s+was\s+(?:a\s+baby|little|younger|an?\s+infant|a\s+toddler|\d+|two|three|four|five|six)|"
              r"his\s+(?:first|very\s+first)\s+(?:seizure|sz)|(?:\d+|a\s+few|two|three|several|couple)\s+(?:years?|yrs?)\s+ago|"
              r"last\s+year|as\s+a\s+baby|he\s+was\s+(?:\d+|two|three|four|five|six)\s+(?:the\s+first\s+time|when)|the\s+first\s+time\s+(?:he|it)\s+(?:ever\s+)?happened|back\s+in\s+\d{4}|used\s+to|years\s+ago|in\s+20[0-2]\d|when\s+he\s+was\s+born)\b")
HISTORY = _rx(r"\b(?:when\s+he\s+was\s+(?:a\s+baby|little|younger|an?\s+infant|a\s+toddler|\d+|two|three|four|five|six)|"
              r"his\s+(?:first|very\s+first)\s+(?:seizure|sz)|(?:\d+|a\s+few|two|three|several|couple)\s+(?:years?|yrs?)\s+ago|"
              r"last\s+year|as\s+a\s+baby|he\s+was\s+(?:\d+|two|three|four|five|six)\s+(?:the\s+first\s+time|when)|the\s+first\s+time\s+(?:he|it)\s+(?:ever\s+)?happened|back\s+in\s+\d{4}|used\s+to|years\s+ago|in\s+20[0-2]\d|when\s+he\s+was\s+born|last\s+month|(?:his|her|the)\s+last\s+(?:seizure|sz|one)\s+was|been\s+[^.]{0,30}since\s+(?:his|her|the)\s+last\s+(?:seizure|sz|one))\b")
OTHER_SUBJECT = _rx(r"\b(?:my\s+friend'?s?\s+(?:son|daughter|kid|child|boy|girl|baby|little\s+one)|"
                    r"(?:her|his|their)\s+(?:son|daughter|kid)|"
                    r"(?:his|sam'?s|my)\s+(?:(?:little|big|older|younger|baby|twin|half|step)[\s-]+)?"
                    r"(?:brother|sister|sibling|cousin|friend|classmate)s?|"
                    r"my\s+(?:other|older|younger|oldest|youngest)\s+(?:son|daughter|kid|one|child)|"
                    r"my\s+(?:daughter|husband|wife|partner|mom|dad|mother|father|sister|brother|niece|nephew)|"
                    r"a\s+(?:kid|boy|girl|child|friend)\s+(?:in|at|from)\s+(?:his|the|sam'?s|sams|her|my)|another\s+(?:kid|child|boy|girl|mom|parent)|"
                    r"(?:saw|seen|watched)\s+(?:a|another|some|this|that)\s+(?:little\s+)?(?:kid|boy|girl|child|toddler|baby)|"
                    r"the\s+other\s+(?:kid|boy|girl)|classmate|neighbou?r'?s?|my\s+friend\b|(?:our|my|the|his|her)\s+(?:dog|cat|puppy|kitten|pup|kitty|bunny|rabbit|hamster|guinea\s+pig|bird|parrot|fish|pet|horse|pony))\b")
_PARENT_START = _rx(r"^\s*(?:(?:lol|omg|ugh|honestly|ok|so)\s*,?\s*)?(?:i|im|i'm|i\s+am|i\s+was|i've|ive|i\s+almost|i\s+nearly|i'll|ill|me|my\s+(?:head|back|phone)|idk|idek|can'?t\s+sleep|cannot\s+sleep|couldn'?t\s+sleep)\b")
_CHILD_REF = _rx(r"\b(?:he|him|his|he's|hes|sam|sammy|son|kid|child|baby|boy|little\s+guy|lil\s+guy)\b")
REPORTER = _rx(r"\b(?:the\s+|his\s+)?(teacher|aide|para|school\s+nurse|nurse|school|therapist|ot|pt|bus\s+driver|grandma|grandpa|"
               r"nana|papa|dad|daddy|babysitter|sitter|daycare|camp|coach)\s+(?:said|says|told\s+me|reported|called|"
               r"texted|emailed|mentioned|thinks|saw|noticed|wrote)\b")
FIGURE = _rx(r"\b(?:fak(?:ed|ing|es?)\s+(?:a\s+|another\s+)?(?:seizures?|sz)|pretend(?:ed|ing|s)?\s+(?:to\s+)?(?:have\s+|be\s+having\s+|he\s+(?:had|was\s+having)\s+)?(?:a\s+)?(?:seizures?|sz)|(?:acting|acted|play(?:ing|ed)?)\s+(?:out\s+)?(?:a\s+)?seizures?|(?:a|his)\s+fake\s+seizure|gonna\s+have\s+a\s+seizure|about\s+to\s+have\s+a\s+seizure|giving\s+me\s+a\s+seizure|"
             r"(?:my|the)\s+(?:phone|laptop|car|wifi|internet|plan|plans)\s+(?:died|fell|crashed)|fell\s+for\s+it|"
             r"fell\s+apart|falling\s+apart|dropped\s+the\s+ball|sick\s+of|sick\s+and\s+tired|fit\s+in|fits?\s+(?:him|well|perfectly)|"
             r"food\s+for\s+thought|sleep\s+on\s+it|"
             r"(?:my|our|the)\s+(?:phone|laptop|computer|wifi|wi-?fi|internet|router|tv|car|printer|brain)\s+"
             r"(?:keeps\s+|is\s+|was\s+|just\s+)?(?:literally\s+|totally\s+|basically\s+|actually\s+|lowkey\s+)?(?:(?:having|had|has)\s+(?:a\s+|another\s+|some\s+)?(?:seizures?|fits?|meltdowns?)|"
             r"seiz(?:ing|ed|es)))\b")
_CHILD_SUBJ = _rx(r"\b(?:he|he'?s|hes|sam|sammy)\b")
_REPORTS = _rx(r"^\s+(?:said|says|told\s+me|thinks|thought|saw|noticed|texted|called|mentioned|reported|wrote)\b")
_DID_TO_CHILD = _rx(r"\b(?:gave|give|giving|given|pushed|hit|bit|kicked|dropped|tripped|fed|took|brought|picked\s+up|put|"
                    r"knocked|bumped\s+into|ran\s+into)\s+(?:him|sam|sammy)\b")
ELLIPTIC_ZERO = _rx(r"^\s*(?:and\s+|but\s+|so\s+)?(?:(?:on\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                    r"yesterday|today|tonight|this\s+(?:morning|afternoon|evening)|last\s+night)\s*,?\s*)?(?:(?:he'?s|he\s+has|he|has|there'?s|there\s+has)\s+(?:had|been)\s+)?"
                    r"(?:none|no\s+more|nothing|not\s+another(?:\s+one)?|no\s+others?|zero)\b"
                    r"(?:\s+(?:since|after|the\s+rest|so\s+far|today|tonight|all\s+(?:day|night|afternoon|evening)|at|in|"
                    r"during|yet|thank)\b|[^\w]*$)")
COUNT_TAIL = _rx(r"\b(?:lost\s+count|too\s+many\s+to\s+count|not\s+sure\s+how\s+many|couldn'?t\s+count|didn'?t\s+count|"
                 r"neither\s+(?:one\s+)?lasted|both\s+(?:were|lasted|about|drops?|short|long)|each\s+(?:one\s+)?(?:was|lasted|about)|"
                 r"(?:weren'?t|wasn'?t|not)\s+sure\s+about\s+the\s+(?:\w+\s+)?(?:one|ones|last|third|second|other))\b")
ANAPHOR = _rx(r"^\s*(?:and\s+|then\s+|but\s+)?(?:(?:today|yesterday|tonight|this\s+(?:morning|afternoon|evening)|last\s+night|"
              r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\s*,?\s*)?(?:(?:he|sam|then\s+he|but\s+he)\s+(?:did\s+)?(?:had|has|have|had\s+like)\s+)?(?:only\s+|just\s+)?(?:another(?:\s+one)?|one|1(?!\s*(?:min|sec|hour|hr|x\b|time|day|week|mg|ml|:|/|\.\d))|"
              r"a\s+(?:\w+\s+){0,2}one|the\s+(?:\w+\s+){1,3}ones|(?:\d+|two|three)(?:\s*(?:-|to|or)\s*(?:\d+|two|three|four|five))?\s+(?:\w+\s+)?ones|"
              r"(?:the\s+)?(?:1st|2nd|3rd|first|second|third)\s+(?:one\s+)?(?:was|at|in|around)|"
              r"the\s+(?:first|second|third|other|next|last)(?:\s+one)?)\b(?!\s+(?:of\s+(?:his|the|my)|day|time|thing|more|sec))")


def elliptical_zero(clause: str, context: str) -> bool:
    """'None since then' after a seizure: a zero for seizures, scoped by its own words."""
    if not ELLIPTIC_ZERO.search(clause):
        return False
    if any(h.kind not in {"seizure"} for h in kind_hits(clause)):
        return False
    return bool(re.search(rf"\b(?:{_SEIZURE_WORDS})\b", context, _I))


# Other children in the house, by name, from the family's setup: "nora had a meltdown" is not about Sam
HOUSEHOLD: contextvars.ContextVar = contextvars.ContextVar("household", default=())


def _named_other(text: str):
    names = [re.escape(n) for n in HOUSEHOLD.get() if n]
    if not names:
        return None
    return re.search(rf"\b(?:{'|'.join(names)})(?:'s)?\b", text, _I)


def _other_subject(text: str) -> tuple[bool, bool]:
    """(someone else is the subject, the child is the one acted on)."""
    om, nm = OTHER_SUBJECT.search(text), _named_other(text)
    if nm and (om is None or nm.start() < om.start()):
        om = nm
    if not om:
        return False, False
    if _DID_TO_CHILD.search(text, om.end()):
        return False, True          # "my husband gave him his meds twice", "a kid pushed him"
    if _REPORTS.match(text[om.end():]):
        return False, False         # "my husband said he had one at 3"
    hits = kind_hits(text)
    if hits and om.start() > hits[0].start:
        return False, False         # "hitting his brother": the relative is the object
    cs = _CHILD_SUBJ.search(text)
    if cs and cs.start() < om.start():
        return False, False         # "he fell at his friend's"
    return True, False


@dataclass
class Flags:
    negated_kinds: set[str] = field(default_factory=set)
    hypothetical: bool = False
    unsure: bool = False
    unsure_detail_only: bool = False
    history: bool = False
    other_subject: bool = False
    named_other: bool = False
    parent_subject: bool = False
    figure_of_speech: bool = False
    child_object: bool = False
    reporter: str | None = None


def flags(text: str, context: str = "") -> Flags:
    f = Flags()
    low = text.lower()
    for h in kind_hits(text):
        before = text[max(0, h.start - 40): h.start]
        after = text[h.end: h.end + 12]
        if _NOT_EXIST_EXCEPT.search(text[max(0, h.start - 40): h.end + 20]) or _REPORT_NEG.search(before):
            continue  # "I never logged the seizure" reports a seizure
        if _NEG_BEFORE.search(before) or _NEG_VERB.search(before) or _NEG_AFTER.search(after):
            # "not a seizure, it was a fall" in a correction negates only the named kind
            f.negated_kinds.add(h.kind)
    f.hypothetical = bool(HYPO.search(text)) and not _NOT_SURE_IF.search(text)
    um = UNSURE.search(text)
    if um:
        tail = text[um.end(): um.end() + 14]
        if re.match(r"\s*(?:like\s+|about\s+|around\s+|~)?(?:\d|(?:one|two|three|four|five|six|seven|eight|nine|ten)\b)|\s*(?:a|an|one|two|half)\s+(?:min|minute|sec|second|hour|hr)", tail, _I):
            f.unsure_detail_only = True
        else:
            f.unsure = True
    f.history = bool(HISTORY.search(text))
    f.other_subject, f.child_object = _other_subject(text)
    if f.other_subject:
        nm = _named_other(text)
        om = OTHER_SUBJECT.search(text)
        f.named_other = bool(nm) and (om is None or nm.start() < om.start())
    f.parent_subject = bool(_PARENT_START.search(text)) and not _CHILD_REF.search(text) and not _REPORT_NEG.search(text)
    f.figure_of_speech = bool(FIGURE.search(text))
    rm = REPORTER.search(text)
    if rm:
        f.reporter = rm.group(1).lower()
    return f


# ----------------------------------------------------------------- intents

UNDO = _rx(r"^\s*(?:pls\s+|please\s+)?(?:undo|un\s*do|undo\s+(?:that|it|this|pls|please|the\s+last\s+(?:one|thing|change))|"
           r"take\s+(?:that|it)\s+back|undo\s+that\s+(?:pls|please)|revert(?:\s+that)?|go\s+back)\s*[.!]*\s*$")
REMOVE = _rx(r"\b(?:delete|remove|erase|scratch|cross\s+(?:that|it)\s+(?:out|off)|take\s+(?:that|it|the\s+\w+)\s+(?:off|out)|"
             r"ignore\s+(?:that|this|what\s+i\s+said|the|my\s+last|it)|disregard|never\s*mind\s+(?:that|the|about)|"
             r"nvm\s+(?:that|the|about)|forget\s+(?:that|what\s+i\s+said|the|about\s+the|it)|"
             r"(?:that|it|the\s+\w+)\s+(?:didn'?t|did\s+not|never)\s+(?:happen|happened)|wasn'?t\s+real|my\s+mistake,?\s+(?:no|there\s+was\s+no))\b")
CLEAR_ALL = _rx(r"\b(?:delete|remove|erase|clear|wipe|scratch|reset)\s+(?:all|everything|every\s+\w+|the\s+whole|his\s+whole|all\s+of)|\bstart\s+over\b|\bclear\s+(?:the\s+)?log\b")
CORRECT = _rx(r"\b(?:i\s+meant|meant\s+to\s+say|correction|wrong\s+(?:day|time|one|date)|make\s+(?:that|it)\s+\w+|"
              r"change\s+(?:that|it|the\s+\w+)\s+to|should\s+(?:be|say|have\s+been|have\s+said)|typo|"
              r"(?:that|it|this)\s+was\s+(?:actually\s+)?(?:a|an|just|yesterday|today|\d|on|at|in|really|only|more|less|longer|shorter)\b|"
              r"(?:that|it|this)\s+wasn'?t\s+(?:a|an)|"
              r"\bnot\s+(?:a|an)\s+\w+\s*,?\s+(?:it\s+was|just|a|an)\b|"
              r"\b(?:was|is)\s+(?:a|an)\s+\w+\s*,?\s+not\s+(?:a|an)\b|"
              r"\bactually\s+(?:it\s+was\s+|there\s+were\s+|he\s+had\s+)?(?:\d|one|two|three|four|five|a\s+fall|a\s+seizure|yesterday|today|in\s+the|at|this|last)|"
              r"(?:the\s+)?(?:seizure|fall|one)\s+(?:at|this|last|from|on)\s+[\w']+\s+was\s+(?:actually\s+)?(?:a|an|\d|yesterday|today|really|only)|"
              r"\d+\s*(?:min|mins|minutes|sec|secs|seconds)?\s*,?\s+not\s+\d+)")
RECALL = _rx(r"\b(?:what\s+(?:do\s+you\s+have|did\s+i\s+(?:log|say|tell\s+you|send|text)|have\s+i\s+(?:logged|told\s+you|said)|"
             r"(?:is|was)\s+(?:logged|saved)|did\s+you\s+(?:save|log|get))|how\s+many|show\s+me|"
             r"what'?s\s+(?:on|in)\s+(?:the\s+|his\s+)?(?:log|list)|did\s+i\s+(?:log|tell\s+you|mention|send)|recap|"
             r"read\s+(?:it|that|them)\s+back|what\s+happened\s+(?:today|yesterday|this\s+week|last\s+week|on)|"
             r"list\s+(?:today|yesterday|this\s+week|his)|when\s+was\s+(?:his|the)\s+last)\b")
# "his appointment is jan 5", "neuro appt is next tuesday", "we see dr patel on the 12th": the next visit, stated.
# Only a plain statement of an upcoming visit; the date itself is read by timeparse in "appt" mode.
VISIT_SET = _rx(r"^(?:(?:his|our|the|sam'?s|next|new)\s+)*(?:neuro(?:logy|logist)?\s+|dr\.?\s+\w+'?s?\s+|doctor'?s?\s+)?"
                r"(?:appointment|appt|visit|follow[\s-]*up)\s+(?:is|was\s+moved|got\s+moved|moved|changed|is\s+now|now)?\s*"
                r"(?:to\s+|on\s+|for\s+)?|"
                r"^(?:we|he)\s+(?:see|sees|are\s+seeing|will\s+see|'?ll\s+see|go\s+to\s+see|have|has)\s+"
                r"(?:the\s+|his\s+)?(?:neuro(?:logist)?|dr\.?\s+\w+|doctor|neurology)\b")
VISIT_NOT = _rx(r"\b(?:saw|seen|went|was(?!\s+(?:moved|changed|pushed|rescheduled))|were|not|no\s+longer|anymore|isn'?t|"
                r"off|postponed|had|yesterday|last|ago|ask|"
                r"question|cancel(?:l?ed)?|seizure|sz|szs|seizures|fell|fall|gave|missed|how|what|when|should|"
                r"if|whether|why|soon|today|tonight)\b|\?")
ONEPAGER =_rx(r"\b(?:one[\s-]*pager|one\s+page|1\s*pager|cheat\s*sheet|summary|summarize|print\s*out|printout|"
               r"(?:visit|doctor|neuro)\s+(?:page|sheet|summary)|page\s+for\s+(?:the\s+)?(?:neuro|doctor|dr|visit|appt|appointment)|"
               r"sheet\s+for|something\s+(?:to\s+bring|for\s+the\s+(?:neuro|doctor|appt|appointment|visit))|"
               r"for\s+(?:his|the|our|sam'?s)\s+(?:neuro|neurologist|doctor|dr|doc|appointment|appt|visit))\b")
_REQUEST = _rx(r"\b(?:make|get|can\s+i|could\s+you|can\s+you|send|need|create|give|prep|prepare|put\s+together|pull\s+up|"
               r"write\s+up|show|want|do\s+(?:a|the|his)|print|update|redo)\b|\?\s*$")
ADVICE = _rx(r"\b(?:should\s+(?:i|we)\s+(?:give|double|skip|increase|decrease|stop|up|lower|call|take\s+him|go\s+to|worry|"
             r"be\s+worried|use|try|wake|let)|how\s+much\s+(?:\w+\s+){0,2}(?:should|do|can)|can\s+i\s+give|"
             r"is\s+(?:it|that|this)\s+(?:normal|ok|okay|bad|safe|dangerous|serious|a\s+problem|a\s+side\s+effect|from\s+the)|"
             r"is\s+(?:\d+|three|two|four|five)\s+(?:a\s+(?:week|day)\s+)?(?:bad|normal|a\s+lot|too\s+many)|"
             r"does\s+(?:that|this|it)\s+mean|what\s+does\s+(?:that|this|it)\s+mean|why\s+(?:is|does|did|would)\s+he|"
             r"do\s+i\s+need\s+to|is\s+he\s+(?:ok|okay|going\s+to\s+be)|what\s+dose|too\s+much\s+(?:keppra|med|meds|medicine)|"
             r"what\s+should\s+i\s+do|what\s+(?:am\s+i|are\s+we|do\s+i|should\s+i)\s+(?:supposed\s+to|meant\s+to)\s+do|is\s+that\s+why|could\s+(?:it|this|that)\s+be|is\s+it\s+because|"
             r"is\s+(?:the|his)\s+\w+\s+(?:causing|making)|do\s+(?:i|we)\s+(?:give|call|wait|use|need\s+to|take\s+him|pull|hold|move|roll|turn|put|let|keep|start|stop|try)|"
             r"or\s+(?:do\s+i\s+)?wait\s+(?:till|until|for|til))\b")
_CHAT_WORDS = {"thanks", "thank you", "thank u", "thx", "ty", "tysm", "ok", "okay", "k", "kk", "lol", "haha", "hi", "hello",
               "hey", "ugh", "good night", "gn", "night", "nite", "cool", "great", "perfect", "got it", "yay", "phew",
               "omg", "wow", "nice", "sweet", "love you", "ok thanks", "ok thank you", "thanks florence", "hi florence",
               "hey florence", "yes", "no", "yep", "nope", "sure", "sounds good", "ok cool", "you're the best",
               "youre the best", "bless", "amazing", "awesome", "good", "fine", "whew", "ok ty"}
_ALNUM = re.compile(r"[a-z0-9]", _I)


_DOCQ = dict(KIND_CUES)["doctor_question"]


HELP = _rx(r"^\W*(?:florence\W*)?(?:help|help\s+me|how\s+does\s+(?:this|it|florence)\s+work|how\s+do\s+i\s+(?:use|start)(?:\s+(?:this|it|you))?|"
          r"what\s+(?:can|do|should)\s+(?:you|i)\s+(?:do|say|text|type)(?:\s+here)?|what\s+is\s+this|who\s+are\s+you|what\s+are\s+you|"
          r"why\s+did\s+you\s+(?:save|file|log|put|add)\b.*)\W*$")


def is_chat(text: str) -> bool:
    t = re.sub(r"[^\w\s']", "", text.lower()).strip()
    if not _ALNUM.search(text):
        return True
    return t in _CHAT_WORDS or bool(HELP.search(text))


def intent_cue(text: str, context: str = "") -> str | None:
    if UNDO.search(text):
        return "undo"
    if CLEAR_ALL.search(text):
        return "remove"
    if NOT_HIM.search(text):
        return "remove"  # "wait no the fall was Nora not Sam": it wasn't him, so it comes off his log
    if REMOVE.search(text):
        new, old = corrected_kinds(text)
        return "correct" if new and old and new != old else "remove"  # "scratch that, not a seizure, he fell"
    if _DOCQ.search(text):
        return None  # "can you add a question for the neuro appt: ..." files a question; "should be giving" in it is not a fix
    if CORRECT.search(text) and not re.search(r"\bwas\s+always\b", text, _I):
        return "correct"
    if ONEPAGER.search(text) and (_REQUEST.search(text) or re.search(r"\b(?:one[\s-]*pager|1\s*pager|cheat\s*sheet)\b", text, _I)):
        return "onepager"
    if RECALL.search(text):
        return "recall"
    if ADVICE.search(text):
        return "advice"
    if is_chat(text):
        return "chat"
    return None


def corrected_kinds(text: str) -> tuple[str | None, str | None]:
    """For a correction, return (new_kind, old_kind) named in the clause."""
    hits = [h for h in kind_hits(text) if h.kind not in {"note"}]
    if not hits:
        return None, None
    new, old = None, None
    for h in hits:
        before = text[max(0, h.start - 25): h.start].lower()
        if re.search(r"\b(?:not|wasn'?t|isn'?t|instead\s+of|no)\s+(?:a\s+|an\s+|the\s+)?$", before) or re.search(r"\bthe\s+$", before):
            old = old or h.kind
        else:
            new = new or h.kind
    if new == old:
        old = None
    return new, old


def cue_predict(clause: str, context: str = "") -> dict:
    """The rule-only reader, in the model's label space."""
    intent = intent_cue(clause, context) or "log"
    f = flags(clause, context)
    kind = "none"
    if intent == "log":
        kind = first_kind(clause) or "none"
        if kind == "none" and find_drug(clause)[1] and re.search(r"\d", clause):
            kind = "med_statement"
        if kind in {"none", "seizure"} and elliptical_zero(clause, context):
            return {"kind": "seizure", "status": "did_not_happen", "intent": "log", "elliptic": True}
    elif intent == "correct":
        kind = corrected_kinds(clause)[0] or "none"
    status = "happened"
    if intent == "log":
        parent_only = f.parent_subject and kind not in {"dose_event", "med_statement", "doctor_question"}
        if f.figure_of_speech or parent_only or f.other_subject:
            status = "not_about_child"
        elif f.history:
            status = "old_history"
        elif f.hypothetical and kind != "doctor_question":
            status = "hypothetical"
        elif kind in f.negated_kinds:
            status = "did_not_happen"
        elif f.unsure:
            status = "unsure"
    return {"kind": kind, "status": status, "intent": intent}


# A state at the time of an event, not an event: "he was asleep", "he was awake and talking to me"
STATE = _rx(r"^\s*(?:and\s+)?(?:he\s+was|he'?s|hes|was|is)\s+(?:still\s+|fully\s+|wide\s+|half\s+|totally\s+)?"
            r"(?:awake|asleep|sleeping|napping|in\s+(?:his\s+)?bed|lying\s+down|sitting|eating|in\s+the\s+(?:car|bath|tub))\b")
# Common dictation slips for "seizure": never counted, always asked
MAYBE_SEIZURE = _rx(r"\b(?:had|has|having)\s+(?:a\s+|another\s+|some\s+)?(?:little\s+|small\s+|big\s+|short\s+|bad\s+)?"
                    r"(?:seashores?|sees\s+your|see\s+sure|seize\s+your|caesars?|seizers?|scissors?|sea\s+sure|c\s+sure)\b")
SEIZURE_WORD = _rx(rf"\b(?:{_SEIZURE_WORDS})\b")

# A new seizure named by reference, never one of the seizures just counted: "then he had another one at breakfast"
ANOTHER = _rx(r"\b(?:another(?:\s+one)?|one\s+more|a\s+(?:second|2nd|third|3rd)\s+one)\b")
# A state after the event, said about it: "he was pale and sleepy after", "tired after but ok"
AFTER_EVENT = _rx(r"\b(?:after(?:wards?)?|afterward)\s*(?:but\s+\w+|and\s+\w+|tho|though)?\s*[.!]*\s*$|"
                  r"\bafter\s+(?:it|that|the\s+seizure|it\s+(?:ended|stopped))\b|\bpost[\s-]?ictal\b")
# Said about the event before: "nurse said it was NOT a seizure", "not a sezure he just rolled off"
NOT_A_SEIZURE = _rx(rf"\b(?:not|wasn'?t|was\s+not|isn'?t|is\s+not)\s+(?:a|an)\s+(?:\w+\s+)?(?:{_SEIZURE_WORDS})\b")
# A fall during the seizure, part of it: "he fell off the bench when it started"
DURING_IT = _rx(r"\b(?:when|as|while|right\s+as)\s+it\s+(?:started|began|hit|happened|came\s+on)\b|\bduring\s+(?:it|the\s+seizure)\b")

# Words about the texting, not about the day: "writing sam's week down before I forget", "catching up"
META = _rx(r"^\s*(?:ok\s+|so\s+|hi\s+|hey\s+)?(?:catching\s+up(?:\s+on)?|writing\s+(?:\w+\s+){0,3}down|forgot\s+to\s+(?:log|tell\s+you|text|write)|"
           r"(?:just\s+)?logging|quick\s+update|for\s+the\s+record|sorry\s+this\s+is\s+(?:a\s+lot|long))\b")
# A state after a seizure, said about it: "he's been groggy but himself", "konked out on the couch now"
POSTICTAL = _rx(r"\b(?:(?:won'?t|wont|can'?t|not|isn'?t)\s+(?:wake|waking|respond(?:ing)?)|groggy|sleepy|tired|wiped(?:\s+out)?|exhausted|out\s+of\s+it|dazed|zonked|konked\s+out|conked\s+out|"
                r"back\s+to\s+(?:himself|normal|his\s+old\s+self)|himself\s+again|bounced\s+(?:right\s+)?back)\b")
# A vague number of falls: "falling over all day, lost count"
VAGUE_MANY = _rx(r"\b(?:lost\s+count|all\s+day|over\s+and\s+over|kept\s+(?:falling|tripping)|constantly|a\s+million\s+times|"
                 r"too\s+many\s+(?:times\s+)?to\s+count)\b")

# A correction that says it was someone else: "the fall was Nora not Sam", "that wasn't him"
NOT_HIM = _rx(r"^\W*not\s+(?:sam|him|sammy)\W*$|\b(?:was|it'?s)\s+(?:\w+\s+){1,2}not\s+(?:sam|him|sammy)\b|\b(?:wasn'?t|was\s+not)\s+(?:sam|him|sammy)\b")


# ---- who had it: a first name in the subject slot that is not Sam
_LEAD = (r"^\W*(?:(?:today|tonight|yesterday|earlier|this\s+(?:morning|afternoon|evening)|last\s+night|"
         r"at\s+(?:school|daycare|camp|the\s+park)|so|ok|okay|ugh|omg|lol|also|and|then|but|update|fyi|well|btw)\W*\s+){0,3}")
_SUBJ_SEIZURE = re.compile(_LEAD + r"(?:(?:the|our|my|a|an)\s+)?(?P<w>[a-z][a-z'\u2019]*?)(?:'s|\u2019s)?\s+"
                           r"(?:just\s+|also\s+|then\s+|finally\s+|has\s+been\s+|had\s+|been\s+)?"
                           r"(?:had|has|is\s+having|was\s+having|having)\s+(?:[a-z0-9]+\s+){0,3}?"
                           r"(?:seizures?|sz|szs|fits?|convulsions?|absences?|episodes?)\b", re.I)
SAM_WORDS = {"sam", "sammy", "sammie", "samuel", "sams", "he", "hes", "he's", "him", "kiddo", "buddy", "bud", "bub",
             "bubba", "son", "boy", "kid", "guy", "man", "child", "little"}
_NOT_NAMES = {"i", "im", "i'm", "we", "you", "it", "who", "that", "this", "which", "there", "what", "both", "all", "each",
              "one", "never", "still", "already", "finally", "just", "also", "then", "today", "tonight", "yesterday",
              "sz", "seizure", "another", "big", "small", "short", "long", "rough", "bad", "mild", "bigger", "first",
              "second", "third", "last", "no", "nobody", "only", "he'd", "hed", "they've", "def", "definitely", "may",
              "might", "could", "would", "should", "didnt", "didn't", "never", "not", "and", "but", "so", "or", "ok",
              "okay", "ugh", "omg", "lol", "update", "fyi", "well", "btw", "had", "has", "have", "having", "was", "is",
              "were", "also", "again", "earlier", "later", "tonight", "morning", "night", "afternoon", "evening",
              "school", "then", "when", "while", "after", "before", "since", "until", "because", "bc", "if", "said",
              "says", "think", "thought", "maybe", "probably", "yeah", "yes", "no", "wait", "actually", "honestly"}
_SAM_SUBJ = re.compile(_LEAD + r"(?:sam|sammy|sammie|he|hes|he'?s|kiddo|buddy|bubba|my\s+son|my\s+boy|the\s+kid|my\s+kid|"
                       r"my\s+(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)[\s-]*(?:year|yr)s?[\s-]*old|"
                       r"my\s+\d{1,2}\s*yo|my\s+little\s+one|my\s+baby\s+boy|"
                       r"little\s+(?:man|guy)|lil\s+guy|poor\s+(?:guy|kid|baby))\b", re.I)


def unknown_subject(text: str) -> str | None:
    """'Emma had a seizure': a name that is not Sam's had it. Returns the word, or None."""
    m = _SUBJ_SEIZURE.search(text or "")
    if not m:
        return None
    w = m.group("w").lower().replace("\u2019", "'")
    w = re.sub(r"'s$", "", w)
    if w in SAM_WORDS or w in _NOT_NAMES:
        return None
    return w


_SAM_HAD = re.compile(r"\s+(?:just\s+|also\s+|then\s+|finally\s+|did\s+|has\s+been\s+|had\s+|been\s+)?"
                      r"(?:had|has|is\s+having|was\s+having|having)\s+(?:[a-z0-9]+\s+){0,3}?"
                      r"(?:seizures?|sz|szs|fits?|convulsions?|absences?|episodes?)\b", re.I)


def sam_subject(text: str) -> bool:
    """'Sam had a seizure', 'my 7 year old had 2 seizures': the child is the one who had it.
    Not 'sam watched a show where a kid had a seizure'."""
    m = _SAM_SUBJ.search(text or "")
    return bool(m and _SAM_HAD.match(text, m.end()))
