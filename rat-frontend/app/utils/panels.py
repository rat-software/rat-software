"""
Participants from online panels (Prolific, MTurk, other panels with an id in the link).

Invitation link with panel parameters, e.g.
    https://<rat>/join/12?PROLIFIC_PID={{%PROLIFIC_PID%}}&STUDY_ID={{%STUDY_ID%}}&SESSION_ID={{%SESSION_ID%}}
- the panel id is stored with the participant (external_id / external_source), all parameters as JSON
- the same panel id opening the link again continues as the same participant (no second account)
- at the end the participant is sent to study.panel_completion_url (e.g. the Prolific completion URL)
"""
import json
import re

# parameter name (lower case) -> panel name, first match wins
PANEL_ID_PARAMS = [
    ('prolific_pid', 'prolific'),
    ('workerid', 'mturk'),
    ('psid', 'panel'),
    ('panel_id', 'panel'),
    ('participant_id', 'panel'),
    ('pid', 'panel'),
]
MAX_ID_LENGTH = 255
MAX_PARAMS_LENGTH = 4000


def panel_identity(args):
    """(external_id, source, all parameters as JSON) from the query string of the invitation link, or None."""
    lowered = {k.lower(): (k, v) for k, v in args.items()}
    for name, source in PANEL_ID_PARAMS:
        if name in lowered:
            value = (lowered[name][1] or '').strip()
            # placeholders that the panel did not fill in, e.g. {{%PROLIFIC_PID%}}
            if not value or re.search(r'[{}%]', value):
                return None
            params = json.dumps({k: v[:200] for k, v in args.items()}, ensure_ascii=False)[:MAX_PARAMS_LENGTH]
            return value[:MAX_ID_LENGTH], source, params
    return None


def completion_label(study):
    url = (study.panel_completion_url or '').lower()
    if 'prolific' in url:
        return 'Return to Prolific'
    if 'mturk' in url or 'amazon' in url:
        return 'Return to Mechanical Turk'
    return 'Finish and return'
