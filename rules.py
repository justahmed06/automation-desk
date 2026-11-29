"""Deterministic roster validation. All identifiers remain strings."""
import re
from collections import defaultdict
from string import Formatter

EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")

def validate(rows, rule='{lowercase_program}{exact_student_id}@example.org'):
    for _, field, spec, conversion in Formatter().parse(rule):
        if field is not None and (field not in {'lowercase_program', 'exact_student_id'} or spec or conversion):
            raise ValueError('Address rule may use only {lowercase_program} and {exact_student_id}')
    prepared = []
    for source in rows:
        row = {key: str(source.get(key) or '').strip() for key in ('name', 'student_id', 'program', 'email')}
        sid, program, explicit = row['student_id'], row['program'], row['email']
        derived = ''
        if sid and program:
            try:
                derived = rule.format(lowercase_program=program.lower(), exact_student_id=sid)
            except (KeyError, ValueError, IndexError):
                raise ValueError('Address rule may use only {lowercase_program} and {exact_student_id}')
            if not EMAIL.fullmatch(derived):
                derived = ''
        row.update(derived_email=derived, selected_email='', status='READY', reason='')
        if not row['name'] or not sid:
            row.update(status='SKIPPED', reason='Missing name or student ID')
        elif explicit and not EMAIL.fullmatch(explicit):
            row.update(status='FLAGGED', reason='Explicit email is invalid')
        elif explicit and derived and explicit.casefold() != derived.casefold():
            row.update(status='FLAGGED', reason='Explicit and derived addresses differ; select an address')
        elif explicit or derived:
            row['selected_email'] = explicit or derived
        else:
            row.update(status='SKIPPED', reason='No usable email address')
        prepared.append(row)
    ids = defaultdict(list)
    addresses = defaultdict(set)
    for row in prepared:
        if row['student_id']:
            ids[row['student_id']].append(row)
            for address in (row['email'], row['derived_email']):
                if EMAIL.fullmatch(address):
                    addresses[address.casefold()].add(row['student_id'])
    for row in prepared:
        reasons = [row['reason']] if row['reason'] else []
        duplicates = ids[row['student_id']] if row['student_id'] else []
        if len(duplicates) > 1:
            details = {(r['name'].casefold(), r['program'].casefold(), r['email'].casefold()) for r in duplicates}
            reasons.append('Duplicate student ID with conflicting details' if len(details) > 1 else 'Duplicate student ID')
        if any(len(addresses[a.casefold()]) > 1 for a in (row['email'], row['derived_email']) if EMAIL.fullmatch(a)):
            reasons.append('Address shared by different student IDs')
        if reasons:
            row['reason'] = '; '.join(reasons)
            if len(reasons) > 1 or row['status'] == 'READY':
                row['status'] = 'FLAGGED'
    return prepared
