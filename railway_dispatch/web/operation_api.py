"""Owned read-only access to historical diagnostic records after entry retirement."""
from flask import g,jsonify,request,url_for
from harness.operation_store import OperationStore

def register_operation_routes(app,conversation_store_factory):
    def repository():return OperationStore(conversation_store_factory()._db)

    @app.get('/api/operations')
    def operation_list():
        try:rows=repository().list(g.chat_owner,after=int(request.args.get('after','0')))
        except ValueError:return jsonify(success=False,message='无效操作游标'),400
        for row in rows:row['detail_url']=url_for('operation_detail',identifier=row['id'])
        return jsonify(success=True,operations=rows,next_cursor=rows[-1]['seq'] if rows else int(request.args.get('after','0')))

    @app.get('/api/operations/<identifier>')
    def operation_detail(identifier):
        try:result=repository().detail(g.chat_owner,identifier)
        except KeyError:return jsonify(success=False,message='操作不存在或不属于当前客户端'),404
        return jsonify(success=True,observation=result)
