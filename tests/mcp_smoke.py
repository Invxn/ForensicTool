import asyncio,sys,json,os
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
BASE=Path(__file__).resolve().parents[1]
async def main():
    token=next(iter(json.loads((BASE/'data/users.json').read_text(encoding='utf-8'))))
    params=StdioServerParameters(command=sys.executable,args=[str(BASE/'backend/mcp_server.py')],env={**os.environ,'FORENSIC_TOKEN':token})
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as session:
            await session.initialize()
            tools=await session.list_tools()
            names={t.name for t in tools.tools}
            assert 'search_evidence' in names and 'get_audit_log' in names and len(names)==7,names
            result=await session.call_tool('list_cases',{})
            assert not result.is_error,result
            scenario=json.loads((BASE/'docs/scenario-result.json').read_text(encoding='utf-8'))
            cid=scenario['cases'][0]['id']
            for name,args in [('search_evidence',{'case_id':cid,'query':'NOTE'}),('find_related_cases',{'case_id':cid}),('verify_case',{'case_id':cid}),('get_timeline',{'case_id':cid}),('generate_report_draft',{'case_id':cid})]:
                result=await session.call_tool(name,args);assert not result.is_error,(name,result)
            denied=await session.call_tool('search_evidence',{'case_id':'../escape'})
            assert denied.is_error,denied
            result=await session.call_tool('get_audit_log',{'case_id':cid});assert not result.is_error
            print('MCP handshake, all seven tools called, unauthorized case rejected: OK')
asyncio.run(main())
