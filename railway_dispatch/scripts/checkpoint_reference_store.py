"""Offline checkpoint conversion for the isolated reference validation driver."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from unittest.mock import patch

from harness.checkpoint_references import FORMAT, ReferenceSaver as ProductReferenceSaver, StageReferences, _TABLE_SQL
from railway_agent.orchestration.codec import CODEC_VERSION


class ReferenceSaver(ProductReferenceSaver):
    def __init__(self, connection, **_options):
        super().__init__(connection, stage_codec=CODEC_VERSION, write_references=True)


@contextmanager
def isolated_reference_runtime():
    """Use the prototype only in the single-process validation driver."""
    with patch('harness.runtime.SqliteSaver', ReferenceSaver), patch('langgraph.checkpoint.sqlite.SqliteSaver', ReferenceSaver), \
            patch('harness.checkpoint_references.ReferenceSaver', ReferenceSaver):
        yield


def convert_copy(path):
    """Rewrite an already isolated copy. Original runtime rows stay readable via the native codec."""
    with closing(sqlite3.connect(Path(path))) as db:
        serde = StageReferences(db, stage_codec=CODEC_VERSION, write_references=True)
        rewritten = 0
        with db:
            db.execute(_TABLE_SQL)
            for table, column in (('checkpoints','checkpoint'), ('writes','value')):
                rows = [row[0] for row in db.execute(f'SELECT rowid FROM {table}')]
                for row_id in rows:
                    original = db.execute(f'SELECT type,{column} FROM {table} WHERE rowid=?', (row_id,)).fetchone()
                    kind, data = serde.dumps_typed(serde.native.loads_typed(original))
                    if kind.startswith(FORMAT+':'):
                        db.execute(f'UPDATE {table} SET type=?,{column}=? WHERE rowid=?', (kind,data,row_id))
                        rewritten += 1
        db.execute('VACUUM')
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        count, size = db.execute('SELECT COUNT(*),COALESCE(SUM(LENGTH(content)),0) FROM karail_stage_artifacts').fetchone()
    return {'referenced_rows':rewritten, 'unique_artifacts':count, 'artifact_payload_bytes':size}
