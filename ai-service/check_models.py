from atguigu.agent.audio.runner import model_text, jev_route, AudioFlowManager, restore_state
from atguigu.agent.audio.models import MessageRequest
from atguigu.app.models.models import AgentTrace
from atguigu.common.event_loop import run_async
from langchain_core.messages import HumanMessage

async def main():
    trace=AgentTrace(conversation_id='connectivity',model_name='probe',prompt_version='probe',input_tokens=0,output_tokens=0)
    answer=await model_text([HumanMessage(content='请用一句中文介绍你是听书客服')],trace)
    print('Generation model:',bool(answer),'model:',trace.model_name,'tokens:',trace.input_tokens,trace.output_tokens)
    if not answer:
        print('提示：主/备模型均未通过认证或调用失败。请更换 ai-service/.env 中有效的 LLM_API_KEY，'
              '并让 LLM_FALLBACK_* 指向真正独立的备用服务；当前主备若相同，只会重复同一次失败。')
    route=await jev_route(MessageRequest(messageId='probe',text='能让真人帮我看看这个问题吗'),AudioFlowManager(),restore_state([]),trace)
    print('Jev decision:',route)

if __name__=='__main__':
    run_async(main())
