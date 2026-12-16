"""Lazy product service factory and owned chat-to-task submission adapter."""
from threading import Lock

from railway_agent.orchestration.task_storage import get_task_store,runtime_directory

_service=None
_lock=Lock()


def get_dispatch_service():
    global _service
    with _lock:
        if _service is None:
            from models.data_loader import get_trains_pydantic,get_stations_pydantic
            from railway_agent.orchestration.dispatch_service import DispatchService
            from railway_agent.orchestration.stage_assembly import DispatchStages
            from web.conversation_store import get_conversation_store
            _service=DispatchService(get_task_store(),runtime_directory(),
                lambda:(get_trains_pydantic(),get_stations_pydantic()),DispatchStages.create,
                lambda owner,session:get_conversation_store().owned(owner,session),
                short_memory_reader=lambda owner,session:get_conversation_store().read(owner,session))
        return _service


def chat_submitter(owner,session_id,request_id,*,request_kind='message',original_input=None):
    return ChatDispatch(owner,session_id,request_id,request_kind,original_input)


class ChatDispatch:
    def __init__(self,owner,session_id,request_id,request_kind,original_input):
        self.owner,self.session_id,self.request_id=owner,session_id,request_id
        self.request_kind,self.original_input=request_kind,original_input

    def read_checked_plan(self):
        return get_dispatch_service().checked_plan(self.owner,self.session_id)

    def __call__(self,user_input,*,objective=None,previous_card=None):
        if self.request_kind=='correction':
            raise ValueError('调度任务纠正命令尚未接入，不能创建新任务覆盖旧执行；请先查看并停止原任务')
        task=get_dispatch_service().submit(self.owner,self.session_id,self.request_id,self.original_input or user_input,
                                           objective=objective,previous_card=previous_card)
        return {'success':True,'mode':'dispatch_task','ui_action':'render_task','task_id':task['id'],
                'task_state':task['state'],'session_id':self.session_id,
                'chat_message':'调度任务已持久登记。可关闭页面，重新打开后查看；方案须人工确认提交。'}
