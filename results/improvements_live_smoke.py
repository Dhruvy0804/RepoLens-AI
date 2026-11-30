import json,time
from pathlib import Path
import httpx
out=Path('../results/improvements-live-smoke.json')
result={'started':time.strftime('%Y-%m-%dT%H:%M:%S'),'checks':[]}
def save():out.write_text(json.dumps(result,indent=2),encoding='utf-8')
with httpx.Client(timeout=600) as c:
 for url in ['http://127.0.0.1:5173/pr-review','http://127.0.0.1:8000/api/health','http://127.0.0.1:11434/api/tags']:
  try:
   r=c.get(url);r.raise_for_status();result['checks'].append({'url':url,'http':r.status_code});print(url,r.status_code,flush=True)
  except Exception as e:result['checks'].append({'url':url,'error':str(e)})
 save()
 payload={'repo_url':'https://github.com/CodeYourFuture/debugging-js-exercises','issue_description':'Constructing a bicycle with a colour argument raises ReferenceError: color is not defined. The supplied colour should be stored on the instance. For yellow, the colour property should be yellow.','run_verification':False,'use_memory':True}
 for label in ['analysis','repeat_analysis']:
  t=time.perf_counter()
  try:
   r=c.post('http://127.0.0.1:8000/api/repositories/analyze',json=payload)
   data=r.json();result[label]={'http':r.status_code,'elapsed_seconds':round(time.perf_counter()-t,2),'result':data}
   print(label,r.status_code,data.get('status'),data.get('error'),'memory reused=',data.get('memory',{}).get('reused'),flush=True)
  except Exception as e:result[label]={'error':str(e)};print(label,'ERROR',str(e),flush=True)
  save()
 try:
  t=time.perf_counter();r=c.post('http://127.0.0.1:8000/api/pull-requests/review',json={'pr_url':'https://github.com/qxf2/wtfiswronghere/pull/71'})
  data=r.json();result['pr_review']={'http':r.status_code,'elapsed_seconds':round(time.perf_counter()-t,2),'result':data}
  print('pr_review',r.status_code,'findings',len(data.get('findings',[])),'error',data.get('detail'),flush=True)
 except Exception as e:result['pr_review']={'error':str(e)};print('pr_review ERROR',str(e),flush=True)
 save()
