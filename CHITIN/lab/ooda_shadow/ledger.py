"""Single-writer, bounded, tamper-evident local research ledger.

No network, external actions, SQLite connection or authority is provided.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

SCHEMA = 'chitin.ooda.shadow.v1'
MAX_BYTES = 1_048_576
MAX_RECORD_BYTES = 32_768
MAX_RECORDS = 128
ZERO_HASH = '0' * 64


class EvidenceError(ValueError):
    """A missing, invalid, ambiguous or altered evidence record."""


def canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (TypeError, ValueError) as exc:
        raise EvidenceError('non-canonical JSON') from exc


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def read_chain(path):
    path = Path(path)
    if not path.exists():
        raise EvidenceError('missing evidence')
    if path.stat().st_size > MAX_BYTES:
        raise EvidenceError('evidence size cap exceeded')
    data = path.read_bytes()
    if data and not data.endswith(b'\n'):
        raise EvidenceError('incomplete tail')
    lines = data.splitlines()
    if len(lines) > MAX_RECORDS:
        raise EvidenceError('record count cap exceeded')
    records, previous = [], ZERO_HASH
    for number, line in enumerate(lines, 1):
        if len(line) > MAX_RECORD_BYTES:
            raise EvidenceError('record size cap exceeded')
        try:
            event = json.loads(line)
        except (ValueError, UnicodeDecodeError) as exc:
            raise EvidenceError('invalid record') from exc
        if (not isinstance(event, dict) or set(event) != {'schema','seq','kind','previous','payload','hash'}
                or event['schema'] != SCHEMA or event['seq'] != number or event['previous'] != previous):
            raise EvidenceError('chain sequence or schema mismatch')
        body = {k:event[k] for k in ('schema','seq','kind','previous','payload')}
        if event['hash'] != digest(body):
            raise EvidenceError('record hash mismatch')
        if canonical(event) != line:
            raise EvidenceError('record is not canonical')
        previous = event['hash']
        records.append(event)
    return records


class Ledger:
    """Create once; writes append-only. One explicitly isolated writer per file."""
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Existing evidence is never truncated or silently resumed.
        with self.path.open('xb'):
            pass

    def append(self, kind, payload):
        records = read_chain(self.path)
        if len(records) >= MAX_RECORDS:
            raise EvidenceError('record count cap exceeded')
        previous = records[-1]['hash'] if records else ZERO_HASH
        body = {'schema': SCHEMA, 'seq':len(records)+1, 'kind':kind,
                'previous':previous, 'payload':payload}
        event = dict(body, hash=digest(body))
        line = canonical(event) + b'\n'
        if len(line)-1 > MAX_RECORD_BYTES or self.path.stat().st_size+len(line) > MAX_BYTES:
            raise EvidenceError('evidence size cap exceeded')
        # The API is deliberately single-writer; concurrent writers are not supported.
        with self.path.open('ab') as stream:
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())
        return event['hash']
