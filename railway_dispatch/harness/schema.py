"""Additive state migrations with an immutable pre-upgrade SQLite snapshot."""
from contextlib import closing
from pathlib import Path
import sqlite3
import time
import uuid
from functools import lru_cache

from .schema_definitions import TASK_DDL,CHAT_DDL,TASK_SCHEMA_VERSION,CHAT_SCHEMA_VERSION,SERVICE_DDL,SERVICE_SCHEMA_VERSION

SCHEMAS={
    'tasks':(TASK_SCHEMA_VERSION,TASK_DDL,{'tasks','task_runs','task_events','workspaces'}),
    'conversations':(CHAT_SCHEMA_VERSION,CHAT_DDL,{'conversations','turns'}),
    'service_observations':(SERVICE_SCHEMA_VERSION,SERVICE_DDL,{'service_requests','service_events'}),
}


class SchemaError(sqlite3.DatabaseError):
    pass


MIGRATION_DDL='''CREATE TABLE IF NOT EXISTS harness_schema_migrations(
    version INTEGER PRIMARY KEY,role TEXT NOT NULL,from_version INTEGER NOT NULL,applied REAL NOT NULL)'''


@lru_cache(maxsize=None)
def _expected_columns(role):
    with closing(sqlite3.connect(':memory:')) as db:
        for statement in SCHEMAS[role][1]:db.execute(statement)
        db.execute(MIGRATION_DDL)
        names=[row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {name:tuple((row[1],row[2],row[3],row[5]) for row in db.execute('PRAGMA table_info("'+name+'")')) for name in names}


def validate_schema(db,role):
    if role not in SCHEMAS:raise SchemaError('未知产品数据库角色')
    for name,expected in _expected_columns(role).items():
        actual=tuple((row[1],row[2],row[3],row[5]) for row in db.execute('PRAGMA table_info("'+name+'")'))
        if actual!=expected:raise SchemaError('数据库结构与版本契约不符: '+role+'/'+name)


def sqlite_snapshot(source,target,*,timeout=30):
    source,target=Path(source).resolve(),Path(target).resolve()
    if not source.is_file() or target.exists():raise ValueError('快照须使用已有源库与全新目标文件')
    started=time.monotonic()
    def progress(status,remaining,total):
        if time.monotonic()-started>timeout:raise TimeoutError('SQLite快照超过维护预算')
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as reader,closing(sqlite3.connect(target)) as writer:
        reader.backup(writer,pages=128,progress=progress,sleep=.01)
        if writer.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise SchemaError('快照完整性检查失败')
        if writer.execute('PRAGMA foreign_key_check').fetchall():raise SchemaError('快照存在外键错误')


def ensure_schema(db,role):
    if role not in SCHEMAS:raise ValueError('未知产品数据库角色')
    current,ddl,required=SCHEMAS[role]
    version=db.execute('PRAGMA user_version').fetchone()[0]
    if version>current or version<0:raise SchemaError('数据库版本不受当前产品支持: '+role+'/'+str(version))
    if version==current:
        validate_schema(db,role);return
    if db.in_transaction:raise SchemaError('数据库迁移须在独立事务中执行')
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('BEGIN IMMEDIATE')
    try:
        # Re-read under the write lock; another constructor may have upgraded it.
        version=db.execute('PRAGMA user_version').fetchone()[0]
        if version==current:
            validate_schema(db,role);db.rollback();return
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if tables and not required<=tables:raise SchemaError('已有数据库与产品角色不符，拒绝自动建表')
        if tables:
            filename=db.execute('PRAGMA database_list').fetchone()[2]
            if not filename:raise SchemaError('已有内存库不执行磁盘产品升级')
            path=Path(filename)
            sqlite_snapshot(path,path.with_name(path.name+'.pre-v'+str(current)+'-'+uuid.uuid4().hex+'.sqlite3'))
        for statement in ddl:db.execute(statement)
        if role=='conversations':
            if 'card' not in {row[1] for row in db.execute('PRAGMA table_info(conversations)')}:
                db.execute("ALTER TABLE conversations ADD COLUMN card TEXT NOT NULL DEFAULT 'null'")
        db.execute(MIGRATION_DDL)
        db.execute('INSERT INTO harness_schema_migrations VALUES(?,?,?,?)',(current,role,version,time.time()))
        db.execute('PRAGMA user_version='+str(current))
        validate_schema(db,role)
        if db.execute('PRAGMA foreign_key_check').fetchall():raise SchemaError('迁移后外键检查失败')
        db.commit()
    except BaseException:
        db.rollback();raise
