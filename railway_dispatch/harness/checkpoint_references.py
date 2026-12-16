"""Versioned content references stored atomically with SQLite checkpoints."""
from contextlib import closing, contextmanager
import hashlib
import sqlite3
from threading import RLock

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

FORMAT = 'karail_stage_refs_v1'
_TAG = FORMAT+':'
_TAG_FAMILY = 'karail_stage_refs_*'
_REF = '__karail_stage_ref_v1__'
_MIN_BYTES = 64 * 1024
_TABLE_SQL = '''CREATE TABLE IF NOT EXISTS karail_stage_artifacts (
    digest TEXT PRIMARY KEY, codec TEXT NOT NULL, content BLOB NOT NULL
) WITHOUT ROWID'''


def _fingerprint(codec, content):
    return hashlib.sha256(codec.encode('utf-8') + b'\0' + content).hexdigest()


def _is_stage_record(value):
    return set(value) == {'codec_version','stage','payload','models'} and isinstance(value['codec_version'],str)


class _ReferenceKeyCollision(Exception):
    pass


class StageReferences:
    def __init__(self, connection, *, stage_codec=None, write_references=False):
        self.connection = connection
        self.stage_codec = stage_codec
        self.write_references = write_references
        self.native = JsonPlusSerializer()

    def dumps_typed(self, value):
        if not self.write_references:
            return self.native.dumps_typed(value)
        references = []

        def rewrite(item):
            if not isinstance(item, dict):
                return item
            if _REF in item:
                raise _ReferenceKeyCollision
            if _is_stage_record(item) and item['codec_version'] == self.stage_codec:
                codec, content = self.native.dumps_typed(item)
                if len(content) >= _MIN_BYTES:
                    digest = _fingerprint(codec, content)
                    references.append((digest, codec, content))
                    return {_REF: digest}
            return item

        try:
            encoded = _visit(value, rewrite)
        except _ReferenceKeyCollision:
            return self.native.dumps_typed(value)
        if not references:
            return self.native.dumps_typed(value)
        codec, content = self.native.dumps_typed(encoded)
        self.connection.execute(_TABLE_SQL)
        self.connection.executemany('INSERT OR IGNORE INTO karail_stage_artifacts VALUES (?,?,?)', references)
        return _TAG+codec, content

    def loads_typed(self, encoded):
        codec, content = encoded
        if not codec.startswith(_TAG):
            return self.native.loads_typed(encoded)

        def expand(item):
            if not isinstance(item, dict) or set(item) != {_REF}:
                return item
            return self.native.loads_typed(_read_artifact(self.connection, item[_REF]))

        return _visit(self.native.loads_typed((codec[len(_TAG):], content)), expand)


def _visit(value, transform):
    changed = transform(value)
    if changed is not value:
        return changed
    if isinstance(value, dict):
        # A stage record is already a complete application codec unit.
        if _is_stage_record(value):
            return value
        return {key: _visit(item, transform) for key, item in value.items()}
    if isinstance(value, list):
        return [_visit(item, transform) for item in value]
    if isinstance(value, tuple):
        return tuple(_visit(item, transform) for item in value)
    return value


def _read_artifact(connection, digest):
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('Invalid checkpoint stage artifact reference')
    try:
        row = connection.execute('SELECT codec,content FROM karail_stage_artifacts WHERE digest=?', (digest,)).fetchone()
    except sqlite3.Error as error:
        raise ValueError('Missing or invalid checkpoint stage artifact table') from error
    if row is None or not isinstance(row[0], str) or not isinstance(row[1], bytes) or _fingerprint(*row) != digest:
        raise ValueError('Missing or invalid checkpoint stage artifact: '+digest)
    return row


def verify_checkpoint_references(connection):
    """Check every persisted reference; hash each distinct artifact once per backup scan."""
    serializer = JsonPlusSerializer()
    verified = set()
    for table, column in (('checkpoints', 'checkpoint'), ('writes', 'value')):
        for _, codec, content in _reference_rows(connection, table, column):
            found = set()

            def collect(item):
                if isinstance(item, dict) and set(item) == {_REF}:
                    digest = item[_REF]
                    if not isinstance(digest, str):
                        raise ValueError('Invalid checkpoint stage artifact reference')
                    if digest not in verified:
                        _read_artifact(connection, digest)
                        verified.add(digest)
                    found.add(digest)
                return item

            _visit(serializer.loads_typed((codec[len(_TAG):], content)), collect)
            if not found:
                raise ValueError('Tagged checkpoint row contains no stage reference')


def _reference_rows(connection, table, column):
    rows = connection.execute(f'SELECT rowid,type,{column} FROM {table} WHERE type GLOB ?', (_TAG_FAMILY,))
    for row_id, codec, content in rows:
        if not codec.startswith(_TAG):
            raise ValueError('Unsupported checkpoint stage reference format: '+codec)
        yield row_id, codec, content


def materialize_checkpoint_copy(path):
    """Expand references in a freshly restored copy, preserving native rows and identities."""
    with closing(sqlite3.connect(path)) as db, db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'checkpoints', 'writes'} <= tables:
            return 0  # An optional, unused checkpoint member can be empty.
        serde = StageReferences(db)
        rewritten = 0
        for table, column in (('checkpoints', 'checkpoint'), ('writes', 'value')):
            # Key the walk by rowid so that updating the current row cannot alter
            # the pending scan. Stage payloads are read one at a time.
            identifiers = [row[0] for row in db.execute(
                f'SELECT rowid FROM {table} WHERE type GLOB ?', (_TAG_FAMILY,))]
            for identifier in identifiers:
                codec, content = db.execute(f'SELECT type,{column} FROM {table} WHERE rowid=?',
                                            (identifier,)).fetchone()
                if not codec.startswith(_TAG):
                    raise ValueError('Unsupported checkpoint stage reference format: '+codec)
                inline = serde.dumps_typed(serde.loads_typed((codec, content)))
                db.execute(f'UPDATE {table} SET type=?,{column}=? WHERE rowid=?', (*inline, identifier))
                rewritten += 1
        if rewritten:
            db.execute('DROP TABLE karail_stage_artifacts')
        return rewritten


class ReferenceSaver(SqliteSaver):
    def __init__(self, connection, *, stage_codec=None, write_references=False):
        super().__init__(connection, serde=StageReferences(connection, stage_codec=stage_codec,
                                                         write_references=write_references))
        self.lock = RLock()

    @contextmanager
    def cursor(self, transaction=True):
        # Native put_writes encodes under this cursor. Roll back references and
        # their newly inserted artifacts together when the write fails.
        with self.lock:
            self.setup()
            with closing(self.conn.cursor()) as cursor:
                try:
                    yield cursor
                    if transaction:
                        self.conn.commit()
                except BaseException:
                    if transaction:
                        self.conn.rollback()
                    raise

    def put(self, *args, **kwargs):
        # The native saver encodes a checkpoint before opening its cursor.
        with self.lock:
            self.setup()
            try:
                return super().put(*args, **kwargs)
            except BaseException:
                self.conn.rollback()
                raise

