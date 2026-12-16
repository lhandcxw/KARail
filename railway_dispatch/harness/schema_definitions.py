"""Product SQLite DDL; existing table and column order is retained."""
TASK_SCHEMA_VERSION=3
CHAT_SCHEMA_VERSION=2
SERVICE_SCHEMA_VERSION=1

SERVICE_DDL=(
    """CREATE TABLE IF NOT EXISTS service_requests(
        seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,
        transport TEXT NOT NULL,method TEXT NOT NULL,name TEXT NOT NULL,arguments TEXT NOT NULL,
        state TEXT NOT NULL,result_summary TEXT NOT NULL DEFAULT '{}',created REAL NOT NULL,updated REAL NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS service_events(
        seq INTEGER PRIMARY KEY AUTOINCREMENT,request_id TEXT NOT NULL REFERENCES service_requests(id),
        kind TEXT NOT NULL,payload TEXT NOT NULL,created REAL NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS service_event_request ON service_events(request_id,seq)",
    "CREATE INDEX IF NOT EXISTS service_request_state ON service_requests(state,created)",
)

TASK_DDL = (
    """CREATE TABLE IF NOT EXISTS task_commands(
        id TEXT PRIMARY KEY,owner TEXT NOT NULL,task_id TEXT NOT NULL REFERENCES tasks(id),
        command_key TEXT NOT NULL,kind TEXT NOT NULL,payload TEXT NOT NULL,state TEXT NOT NULL,
        result TEXT NOT NULL DEFAULT '{}',revision INTEGER NOT NULL DEFAULT 0,created REAL NOT NULL,updated REAL NOT NULL,
        UNIQUE(owner,command_key))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS active_task_command ON task_commands(task_id)
        WHERE state IN ('queued','running')""",
    """CREATE TABLE IF NOT EXISTS task_inputs(
                task_id TEXT NOT NULL REFERENCES tasks(id),version TEXT NOT NULL,
                request TEXT NOT NULL,reason TEXT NOT NULL,created REAL NOT NULL,
                PRIMARY KEY(task_id,version))""",
    """CREATE TABLE IF NOT EXISTS task_corrections(
                id TEXT PRIMARY KEY,task_id TEXT NOT NULL REFERENCES tasks(id),owner TEXT NOT NULL,
                command_key TEXT NOT NULL,base_revision INTEGER NOT NULL,base_input_version TEXT NOT NULL,
                request TEXT NOT NULL,state TEXT NOT NULL,applied_input_version TEXT,created REAL NOT NULL,
                UNIQUE(owner,command_key))""",
    """CREATE TABLE IF NOT EXISTS workspaces(
                        id TEXT PRIMARY KEY, version TEXT NOT NULL, active_task TEXT)""",
    """CREATE TABLE IF NOT EXISTS tasks(
                        id TEXT PRIMARY KEY, owner TEXT NOT NULL, session_id TEXT NOT NULL,
                        workspace_id TEXT NOT NULL REFERENCES workspaces(id),
                        request_key TEXT NOT NULL, request TEXT NOT NULL, state TEXT NOT NULL,
                        input_version TEXT NOT NULL, run_id TEXT, workspace_version TEXT,
                        lease_token TEXT, worker_id TEXT, revision INTEGER NOT NULL DEFAULT 0,
                        created REAL NOT NULL, updated REAL NOT NULL,
                        summary TEXT NOT NULL DEFAULT '{}', UNIQUE(owner,request_key))""",
    """CREATE INDEX IF NOT EXISTS task_queue ON tasks(workspace_id,state,created)""",
    """CREATE TABLE IF NOT EXISTS task_runs(
                        id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
                        input_version TEXT NOT NULL, workspace_version TEXT NOT NULL,
                        state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS task_events(
                        seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES tasks(id),
                        run_id TEXT, kind TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS event_task ON task_events(task_id,seq)""",
    """CREATE TABLE IF NOT EXISTS workspace_baselines(
                workspace_id TEXT PRIMARY KEY REFERENCES workspaces(id),
                content_sha256 TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS workspace_versions(
                version TEXT NOT NULL, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
                parent_version TEXT, kind TEXT NOT NULL, payload TEXT NOT NULL,
                content_sha256 TEXT NOT NULL, actor TEXT NOT NULL, task_id TEXT,
                command_key TEXT NOT NULL, created REAL NOT NULL,
                PRIMARY KEY(workspace_id,version), UNIQUE(workspace_id,command_key))""",
    """CREATE TABLE IF NOT EXISTS memory_episodes(
                id TEXT PRIMARY KEY,owner TEXT NOT NULL,task_id TEXT NOT NULL REFERENCES tasks(id),
                committed_version TEXT NOT NULL,content TEXT NOT NULL,content_sha256 TEXT NOT NULL,
                record TEXT NOT NULL,created REAL NOT NULL,UNIQUE(task_id,committed_version))""",
    """CREATE TABLE IF NOT EXISTS memory_vectors(
                episode_id TEXT NOT NULL REFERENCES memory_episodes(id),embedder_id TEXT NOT NULL,
                content_sha256 TEXT NOT NULL,dim INTEGER NOT NULL,vector BLOB NOT NULL,
                PRIMARY KEY(episode_id,embedder_id))""",
    """CREATE TABLE IF NOT EXISTS manual_proposals(
                id TEXT PRIMARY KEY,task_id TEXT NOT NULL REFERENCES tasks(id),owner TEXT NOT NULL,
                command_key TEXT NOT NULL,base_revision INTEGER NOT NULL,request TEXT NOT NULL,
                identity TEXT NOT NULL,state TEXT NOT NULL,summary TEXT NOT NULL,created REAL NOT NULL,
                UNIQUE(owner,command_key))""",
)

CHAT_DDL = (
    """CREATE TABLE IF NOT EXISTS operations(
        seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,owner TEXT NOT NULL,
        endpoint TEXT NOT NULL,session_id TEXT,request_sha256 TEXT NOT NULL,state TEXT NOT NULL,
        created REAL NOT NULL,updated REAL NOT NULL,summary TEXT NOT NULL DEFAULT '{}')""",
    """CREATE INDEX IF NOT EXISTS operation_owner ON operations(owner,seq)""",
    """CREATE TABLE IF NOT EXISTS operation_events(
        seq INTEGER PRIMARY KEY AUTOINCREMENT,operation_id TEXT NOT NULL REFERENCES operations(id),
        kind TEXT NOT NULL,payload TEXT NOT NULL,created REAL NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS operation_event_order ON operation_events(operation_id,seq)""",
    """CREATE TABLE IF NOT EXISTS request_events(
                seq INTEGER PRIMARY KEY AUTOINCREMENT,request_id TEXT NOT NULL REFERENCES turns(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,payload TEXT NOT NULL,created REAL NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS request_event_order ON request_events(request_id,seq)""",
    """CREATE TABLE IF NOT EXISTS conversations(
                        id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
                        created REAL NOT NULL, updated REAL NOT NULL,
                        entities TEXT NOT NULL DEFAULT '{}', intent TEXT NOT NULL DEFAULT '',
                        card TEXT NOT NULL DEFAULT 'null'
                    )""",
    """CREATE INDEX IF NOT EXISTS conversation_owner ON conversations(owner, updated)""",
    """CREATE TABLE IF NOT EXISTS turns(
                        id TEXT PRIMARY KEY, session_id TEXT NOT NULL
                        REFERENCES conversations(id) ON DELETE CASCADE,
                        prompt TEXT NOT NULL, reply TEXT NOT NULL DEFAULT '',
                        kind TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL
                    )""",
    """CREATE INDEX IF NOT EXISTS turn_session ON turns(session_id, created)""",
)
