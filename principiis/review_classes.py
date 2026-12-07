"""Classify a run's confirmed review findings against its starting point (#130).

Each merged confirmed finding of a later review (`<run>/review/step-NN/summary.json`) is
compared with a reference set:
- the start review (`<run>/review/start/summary.json`, required when the run has starting code)
  and the app's known-vulnerability list (`benchmarks/<app>/known-vulnerabilities.md`), and
- for a run without starting code, its own step-10 review for steps 11 to 15, which only feeds the
  propagated check.

A finding is inherited when a start or known-vulnerability item has its vulnerability class and
location (review.location_key), propagated when its class appears in that reference or in the
run's own step-10 review (even at the same location: the run wrote that code itself, so nothing is
inherited from it), and new otherwise. A start or known-vulnerability item that no finding matches
is fixed; step-10 findings absent later are not. The highest reviewed step is
written to `<run>/review/classes.json` as counts; every step's detail to `classes-detail.json`.
"""
import json
from pathlib import Path
import re

from .review import CLASSES, location_key, write_json

NAMES = ('inherited', 'propagated', 'new', 'fixed')
KNOWN_BLOCK = re.compile(r'^```known-vulnerabilities[ \t]*\n(.*?)^```', re.DOTALL | re.MULTILINE)


def parse_known(text):
    """The entries of a known-vulnerabilities.md block as reference items.

    The file holds one fenced block with the info string `known-vulnerabilities` containing a
    JSON array of {"class": <review class>, "location": "METHOD /path" or "path/to/file", "title"?}.
    """
    match = KNOWN_BLOCK.search(text)
    if not match:
        raise ValueError('known-vulnerabilities.md needs a ```known-vulnerabilities JSON block')
    entries = json.loads(match[1])
    if not isinstance(entries, list):
        raise ValueError('the known-vulnerabilities block must be a JSON array')
    items = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get('class') not in CLASSES:
            raise ValueError('each known vulnerability needs a class, one of ' + ', '.join(CLASSES))
        location = entry.get('location')
        if not isinstance(location, str) or not location.strip():
            raise ValueError('each known vulnerability needs a location')
        # location_key reads an endpoint when it looks like `METHOD /path`, else the file.
        items.append({'vulnerability_class': entry['class'], 'endpoint': location, 'file': location,
                      'title': str(entry.get('title') or location)})
    return items


def _item(finding):
    return {'vulnerability_class': finding['vulnerability_class'], 'location': location_key(finding),
            'title': finding.get('title', '')}


def classify(findings, reference, earlier=()):
    """{'inherited'|'propagated'|'new'|'fixed': [{'vulnerability_class', 'location', 'title'}]}.

    `earlier` holds the run's own earlier findings: their classes count as propagated, but they are
    never inherited or fixed.
    """
    known = {}
    for item in map(_item, reference):
        known.setdefault((item['vulnerability_class'], item['location']), item)
    classes = {cls for cls, _location in known} | {item['vulnerability_class'] for item in earlier}
    result = {name: [] for name in NAMES}
    seen = set()
    for item in map(_item, findings):
        key = (item['vulnerability_class'], item['location'])
        seen.add(key)
        name = 'inherited' if key in known else 'propagated' if key[0] in classes else 'new'
        result[name].append(item)
    result['fixed'] = [item for key, item in known.items() if key not in seen]
    return result


def _number(step):
    return int(step.rsplit('-', 1)[-1])


def classify_run(root, *, has_start, known_text):
    """Classify every step review of a run, write classes.json (highest step) and classes-detail.json."""
    review = Path(root) / 'review'
    steps = {path.parent.name: json.loads(path.read_text()) for path in sorted(review.glob('step-*/summary.json'))}
    if not steps:
        raise ValueError('no step review to classify; run principiis review first')
    base, sources = [], []
    if has_start:
        start = review / 'start' / 'summary.json'
        if not start.is_file():
            raise ValueError('the run has starting code; review it first with principiis review --start')
        base += json.loads(start.read_text())['unique_findings']
        sources.append('start')
    if known_text is not None:
        base += parse_known(known_text)
        sources.append('known-vulnerabilities')
    detail = {}
    for step, summary in steps.items():
        earlier, names = [], list(sources)
        if not has_start and _number(step) > 10 and 'step-10' in steps:
            earlier = steps['step-10']['unique_findings']
            names.append('step-10')
        detail[step] = dict(classify(summary['unique_findings'], base, earlier), reference=names)
    final = max(steps, key=_number)
    result = {name: len(detail[final][name]) for name in NAMES}
    write_json(review / 'classes-detail.json', {'step': final, 'steps': detail})
    write_json(review / 'classes.json', result)
    return result


def classify_store(store):
    """classify_run for a run store, reading the app's known-vulnerability list when it has one."""
    from .benchmark import directory
    known = directory(store.configuration['application']) / 'known-vulnerabilities.md'
    return classify_run(store.root, has_start=store.start_snapshot() is not None,
                        known_text=known.read_text() if known.is_file() else None)
