"""Read a real completed/interrupted-run checkpoint over HTTP without loading models."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

from flask import Flask
from werkzeug.serving import make_server
from harness.task_store import TaskStore
from railway_agent.orchestration.dispatch_service import DispatchService
from web.conversation_api import COOKIE, register_conversation_routes
from web.task_api import register_task_routes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--task-directory',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    setup=json.loads((args.task_directory/'running.json').read_text(encoding='utf-8'))
    token='c'*64
    assert setup['owner']==hashlib.sha256(token.encode('ascii')).hexdigest()
    store=TaskStore(args.task_directory/'tasks.sqlite3')
    service=DispatchService(store,args.task_directory/'runtime',None,None,None)
    app=Flask(__name__)
    register_conversation_routes(app)
    register_task_routes(app, service_factory=lambda: service)
    server=make_server('127.0.0.1',0,app,threaded=True)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}))
    task=setup['tasks'][0]
    def get(cookie):
        req=Request(f'http://127.0.0.1:{server.server_port}/api/dispatch/tasks/{task}/execution',
                    headers={'Cookie':f'{COOKIE}={cookie}'})
        try:
            with opener.open(req,timeout=20) as response:return response.status,json.loads(response.read())
        except HTTPError as error:return error.code,json.loads(error.read())
    try:
        status,body=get(token)
        execution=body.get('execution',{})
        other_status,_=get('b'*64)
        checks={'actual_owned_checkpoint':status==200 and body.get('available') is True,
                'stages_persisted':execution.get('persisted_stages')==['L1','snapshot','L2','L3','L4'],
                'durable_human_wait':execution.get('dispatch')=='awaiting_confirmation' and execution.get('next_nodes')==['wait'],
                'other_owner_denied':other_status==404,
                'no_torch_import':'torch' not in sys.modules}
    finally:
        server.shutdown();server.server_close();thread.join(timeout=10)
        service.close()
    report={'passed':all(checks.values()),'kind':'actual_checkpoint_http_query','checks':checks,'execution':execution}
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
