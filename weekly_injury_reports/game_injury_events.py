"""Original non-injury distinction from game-event preparation."""
import re

BODY = r'lower[ -]body|upper[ -]body|lower[ -]back|hamstring|ankle|knee|shoulder|concussion|foot|groin|calf|back|head|ribs?|abdomen|hand|wrist|hip|neck|elbow'


NIR = r'\bNIR\b|not[ -]injury[ -]related|non[ -]injury|\brest\b|personal'


def non_injury_reason(value):
    """Mixed 'rest/foot' remains injury related; rest alone is non-injury."""
    value = value or ''
    return bool(re.search(NIR, value, re.I) and not re.search(BODY, value, re.I))
