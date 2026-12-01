"""Real compiled client + local HTTP stand-ins; never sends a real call."""
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

requests = []


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0))).decode()
        requests.append((self.command, self.path, body, dict(self.headers)))
        wrong='a'*32; source='b'*32
        if self.path in ['/v1/pages/'+'f'*32, '/v1/pages/'+'9'*32]:
            data={'object':'page','id':self.path.rsplit('/',1)[1],'properties':{}}
            self.send_response(200);self.end_headers();self.wfile.write(json.dumps(data).encode());return
        if self.path.startswith('/v1/blocks/'+'9'*32+'/children'):
            self.send_response(403);self.end_headers();self.wfile.write(b'{"code":"restricted_resource","message":"Body not shared"}');return
        if self.path == '/v1/pages/'+wrong or self.path in ['/v1/data_sources/'+wrong+'/query','/v1/data_sources/'+'c'*32+'/query']:
            encoded=json.dumps({'code':'object_not_found','message':'Wrong resource type'}).encode()
            self.send_response(404);self.end_headers();self.wfile.write(encoded);return
        if self.path == '/v1/databases/'+wrong:
            data={'object':'database','id':wrong,'data_sources':[{'id':source,'name':'An arbitrary source'}]}
            encoded=json.dumps(data).encode();self.send_response(200);self.end_headers();self.wfile.write(encoded);return
        if self.path == '/v1/databases/'+'c'*32:
            data={'object':'database','data_sources':[{'id':'b'*32},{'id':'e'*32}]}
            self.send_response(200);self.end_headers();self.wfile.write(json.dumps(data).encode());return
        if self.path == '/v1/pages/'+'d'*32:
            self.send_response(403);self.end_headers();self.wfile.write(b'{"code":"restricted_resource","message":"Access denied"}');return
        if self.path.endswith('/Calls.json'):
            data = {'sid': 'CA' + '1'*32, 'status': 'queued'}
        elif '/children' in self.path:
            data = {'results': [{'id':'child-a','type':'table_row','table_row':{'cells':[[{'plain_text':'नमस्ते'}]]},'has_children':False}], 'has_more':True, 'next_cursor':'next-page'}
        elif self.path.endswith('/query'):
            data = {'results':[{'id':'task-a','properties':{'Any custom status':{'status':{'name':'Finished'}}}}], 'has_more':False, 'next_cursor':None}
        else:
            data = {'id':'observed-id','properties':{'Any custom status':{'type':'status','status':{'groups':[{'name':'complete','option_ids':['status-a']}]}}}}
        encoded=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(encoded)));self.end_headers();self.wfile.write(encoded)

    do_GET = respond
    do_POST = respond


server = ThreadingHTTPServer(('127.0.0.1',0), Provider)
threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    with tempfile.TemporaryDirectory(prefix='nova-connected-services-') as folder:
        env = {**os.environ,'NOTION_API_KEY':'local-only','NOVA_NOTION_ENDPOINT':f'http://127.0.0.1:{server.server_port}/v1',
               'TWILIO_ACCOUNT_SID':'AC'+'0'*32,'TWILIO_AUTH_TOKEN':'local-only','TWILIO_FROM_NUMBER':'+15550000001','NOVA_PHONE_TO':'+15550000002',
               'NOVA_TWILIO_ENDPOINT':f'http://127.0.0.1:{server.server_port}/2010-04-01','NOVA_CALLS_ENABLED':'1','NOVA_CALL_LEDGER':folder,'NOVA_TIMEZONE':'Asia/Kolkata'}
        def run(request, overrides=None):
            result=subprocess.run([str(Path(sys.argv[1]).resolve())],input=json.dumps(request),capture_output=True,text=True,encoding='utf-8',env={**env,**(overrides or {})},timeout=8)
            assert result.returncode==0,result.stderr
            return json.loads(result.stdout)
        target='https://app.notion.com/p/A-title-2a029cfcef3d814590fac72915c7dbdc?v=ignored'
        result=run({'operation':'notion.read','target':target,'query':'data_source'})
        assert result['success'] and result['data']['properties']['Any custom status']['status']['groups'][0]['name']=='complete'
        assert requests[-1][1]=='/v1/data_sources/2a029cfcef3d814590fac72915c7dbdc'
        assert requests[-1][3]['Authorization']=='Bearer local-only'
        assert requests[-1][3]['Notion-Version']=='2025-09-03'
        before=len(requests)
        result=run({'operation':'notion.read','target':'f'*32,'query':'page'})
        assert len(requests)==before+2 and result['page_content']['success']
        assert result['page_content']['data']['has_more'] and result['page_content']['data']['next_cursor']=='next-page'
        assert result['page_content']['data']['results'][0]['table_row']['cells'][0][0]['plain_text']=='नमस्ते'
        result=run({'operation':'notion.read','target':'9'*32,'query':'page'})
        assert result['success'] and not result['page_content']['success'] and result['page_content']['http_status']==403
        assert 'failed page_content read is not an empty page' in result['content_guidance']
        wrong='a'*32
        result=run({'operation':'notion.read','target':wrong,'query':'page'})
        assert result['success'] and result['data']['object']=='database',result
        result=run({'operation':'notion.query','target':wrong})
        assert result['success'] and requests[-1][1]=='/v1/data_sources/'+'b'*32+'/query',result
        result=run({'operation':'notion.query','target':'c'*32})
        assert result['category']=='resource_selection_required' and len(result['database']['data_sources'])==2,result
        before=len(requests);result=run({'operation':'notion.read','target':'d'*32,'query':'page'})
        assert result['http_status']==403 and result['provider_code']=='restricted_resource' and len(requests)==before+1,result
        result=run({'operation':'notion.children','target':target,'offset':'cursor & value'})
        assert result['data']['has_more'] and result['data']['next_cursor']=='next-page'
        assert result['data']['results'][0]['table_row']['cells'][0][0]['plain_text']=='नमस्ते'
        assert 'start_cursor=cursor%20%26%20value' in requests[-1][1]
        query={'filter':{'property':'Custom deadline','date':{'equals':'2026-11-06'}}}
        result=run({'operation':'notion.query','target':target,'content':json.dumps(query)})
        sent=json.loads(requests[-1][2]);assert sent['filter']==query['filter'] and sent['page_size']==100
        count=len(requests)
        result=run({'operation':'notion.read','target':'not-an-id','query':'page'})
        assert result['category']=='invalid_input' and len(requests)==count
        result=run({'operation':'notion.read','target':target,'query':'page'},{'NOTION_API_KEY':''})
        assert result['category']=='configuration' and len(requests)==count
        result=run({'operation':'notion.read','target':target,'query':'page'}, {'NOVA_NOTION_ENDPOINT':'http://127.0.0.1:80@evil.example'})
        assert result['category']=='invalid_input' and len(requests)==count
        result=run({'operation':'clock.now'});assert result['local_date']==datetime.datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat() and 'utc_offset_seconds' in result
        call={'operation':'voice.call','content':'Task A <review> & notes. नमस्ते','request_id':'safe_call_001','confirmation':'true'}
        result=run(call);assert result['success'] and result['status']=='queued'
        form=urllib.parse.parse_qs(requests[-1][2]);root=ET.fromstring(form['Twiml'][0]);assert root.find('Say').text==call['content']
        assert form['To']==['+15550000002'] and root.find('Say').attrib['voice']=='Polly.Joanna'
        count=len(requests);result=run(call);assert result['reused_receipt'] and len(requests)==count
        result=run({**call,'content':'different content'});assert result['category']=='ambiguous_dispatch' and len(requests)==count
        result=run({**call,'request_id':'new_call_002','confirmation':'false'});assert result['category']=='confirmation_required' and len(requests)==count
        result=run({**call,'request_id':'new_call_003'},{'NOVA_CALLS_ENABLED':'0'});assert result['category']=='configuration' and len(requests)==count
        print('Connected services HTTP tests passed: Notion schema/cursors/Unicode, date, voice XML, confirmation and duplicate-call prevention. No real calls placed.')
finally:
    server.shutdown();server.server_close()
