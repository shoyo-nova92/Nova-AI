"""Compiled Notion adapter against local HTTP only; never uses real credentials."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

calls=[]
schema_id='b'*32

class Provider(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def respond(self):
        body=self.rfile.read(int(self.headers.get('Content-Length','0'))).decode()
        calls.append({'method':self.command,'path':self.path,'body':json.loads(body) if body else None})
        code=200
        if self.path=='/v1/data_sources/'+'a'*32:
            code=404;result={'code':'object_not_found','message':'Not a data source'}
        elif self.path=='/v1/data_sources/'+schema_id:
            result={'object':'data_source','id':schema_id,'properties':{'任意の期日':{'id':'moment','type':'date','date':{}},'Signal':{'id':'signal','type':'checkbox','checkbox':{}}}}
        elif self.path=='/v1/data_sources/'+'c'*32:
            result={'object':'database','data_sources':[{'id':schema_id}]}
        elif self.path=='/v1/data_sources/'+schema_id+'/query':
            query=json.loads(body)
            result={'object':'list','results':[],'has_more':'start_cursor' not in query,'next_cursor':'continuation & cursor' if 'start_cursor' not in query else None}
        elif self.path.startswith('/v1/blocks/'+'e'*32+'/children'):
            result={'object':'list','results':[],'has_more':False,'next_cursor':None}
        elif self.path=='/v1/pages/'+'f'*32:
            result={'object':'page','id':'f'*32,'properties':{}}
        elif self.path.startswith('/v1/blocks/'+'f'*32+'/children'):
            code=403;result={'code':'restricted_resource','message':'Body is not shared'}
        else:
            code=501;result={'code':'fixture_route_missing','message':'This test does not model that request'}
        encoded=json.dumps(result,ensure_ascii=False).encode()
        self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(encoded)));self.end_headers();self.wfile.write(encoded)
    do_GET=respond
    do_POST=respond

server=ThreadingHTTPServer(('127.0.0.1',0),Provider)
threading.Thread(target=server.serve_forever,daemon=True).start()
binary=str(Path(sys.argv[1]).resolve())
env={**os.environ,'NOTION_API_KEY':'fixture-notion-only','NOVA_NOTION_ENDPOINT':f'http://127.0.0.1:{server.server_port}/v1','NOVA_CALLS_ENABLED':'0'}
def run(request):
    result=subprocess.run([binary],input=json.dumps(request),capture_output=True,text=True,encoding='utf-8',env=env,timeout=8)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)

try:
    before=len(calls)
    missing=run({'operation':'notion.read','target':'a'*32,'query':'data_source'})
    assert missing['http_status']==404 and len(calls)==before+1,(missing,calls[before:])
    assert calls[-1]['path']=='/v1/data_sources/'+'a'*32
    schema=run({'operation':'notion.read','target':schema_id.upper(),'query':'data_source'})
    assert schema['success'] and schema['resource_phase']=='schema' and schema['source_id']==schema_id
    assert schema['data']['properties']['任意の期日']['type']=='date'
    wrong=run({'operation':'notion.read','target':'c'*32,'query':'data_source'})
    assert not wrong['success'] and wrong['category']=='invalid_response' and wrong['data']['object']=='database'
    query={'filter':{'property':'任意の期日','date':{'equals':'2040-02-29'}}}
    first=run({'operation':'notion.query','target':schema_id,'content':json.dumps(query)})
    assert first['resource_phase']=='records' and first['data']['has_more']
    assert first['requested_filter']==query['filter'] and first['requested_cursor']==''
    assert calls[-1]['body']=={**query,'page_size':100}
    second=run({'operation':'notion.query','target':schema_id,'content':json.dumps(query),'offset':first['data']['next_cursor']})
    assert not second['data']['has_more'] and second['requested_cursor']=='continuation & cursor'
    assert calls[-1]['body']['filter']==query['filter'] and calls[-1]['body']['start_cursor']=='continuation & cursor'
    children=run({'operation':'notion.children','target':'e'*32,'offset':'child & continuation'})
    assert children['success'] and 'start_cursor=child%20%26%20continuation' in calls[-1]['path']
    page=run({'operation':'notion.read','target':'f'*32,'query':'page'})
    assert page['success'] and not page['page_content']['success'] and page['page_content']['http_status']==403
    assert not any('/Calls' in call['path'] for call in calls)
    print(f'Notion discovery HTTP: 7 checks passed, {len(calls)} local requests; explicit schema/record routes, Unicode filter, cursor, body permission preserved.')
finally:
    server.shutdown();server.server_close()
