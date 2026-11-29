"""CSV and reviewed manifest parsing, without coercing identifiers to numbers."""
import csv
import io
import json

def preview_csv(text):
    reader = csv.DictReader(io.StringIO(text, newline=''))
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError('CSV requires distinct column headers')
    return reader.fieldnames, list(reader)

def import_csv(text, mapping):
    columns, rows = preview_csv(text)
    for key, column in mapping.items():
        if column and column not in columns:
            raise ValueError(f'Unknown CSV column: {column}')
    return [{key: (row.get(mapping.get(key)) or '') for key in ('name', 'student_id', 'program', 'email')} for row in rows]

def import_json(text):
    data = json.loads(text)
    rows = []
    for record in data['recipients']:
        if not isinstance(record['id'], str):
            raise ValueError('Manifest IDs must be strings')
        rows.append({'name': record['name'], 'student_id': record['id'], 'program': '', 'email': record['to'], 'certificate': record['certificate']})
    return data, rows
