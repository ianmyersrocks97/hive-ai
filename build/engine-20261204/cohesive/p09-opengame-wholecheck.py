"""Whole-result check: fresh-process native reopen vs pre-reopen on-disk manifest and write-time native receipts. Writes p09-opengame-acceptance-result.json."""
import json,hashlib
L='C:/hive-work/cmp/build/engine-20261204/cohesive/p09-opengame-logs/'
J=lambda f: json.load(open(L+f,encoding='utf-8'))
w,d,man=J('native-write1.json'),J('native-reopen1.json'),J('12-project-manifest-before-reopen.json')
sc=lambda s:s['response']['result']['structuredContent']
W=lambda i: w['steps'][i]; D=lambda i: d['steps'][i]
write_receipt=json.loads(W(4)['response']['result']['content'][0]['text'])   # native receipt of the write (project record after write)
reopen_get=sc(D(2)) if 'structuredContent' in D(2)['response']['result'] else json.loads(D(2)['response']['result']['content'][0]['text'])
exp="HIVE P09 laneD native acceptance edit v1\nwritten through opendesign_file_write\n"; sha=lambda b:hashlib.sha256(b).hexdigest()
chk={}
chk['project_record_equal_write_receipt']={k:(reopen_get.get(k)==write_receipt.get(k)) for k in set(write_receipt)|set(reopen_get)}
chk['project_record_all_fields_equal']=all(chk['project_record_equal_write_receipt'].values())
lst_re=sc(D(3))['files']; lst_w=sc(W(6))['files']
chk['file_inventory_equal_write_time']=lst_re==lst_w
disk={k:v for k,v in man.items() if k!='game.json'}
chk['inventory_matches_disk']=sorted((f['path'],f['bytes']) for f in lst_re)==sorted((k,v[0]) for k,v in disk.items())
txt=sc(D(4))['content']; chk['p09_text_exact']=txt==exp; chk['p09_sha_matches_disk']=sha(txt.encode())==man['p09-acceptance.txt'][1]
html=sc(D(5))['content']; chk['index_html_sha_matches_disk']=sha(html.encode())==man['index.html'][1]
h1,h2=D(6),D(7); chk['http_index_ok']=(h1.get('status'),h1.get('bytes'),h1.get('sha256'))==(200,man['index.html'][0],man['index.html'][1])
chk['http_p09_ok']=(h2.get('status'),h2.get('bytes'),h2.get('sha256'))==(200,man['p09-acceptance.txt'][0],man['p09-acceptance.txt'][1])
chk['fresh_process']={'write_mcp_pid':w['pid'],'reopen_mcp_pid':d['pid'],'different':w['pid']!=d['pid'],'write_service_stopped':[c['pid'] for c in w['children_stopped_by_token']],'reopen_service_stopped':[c['pid'] for c in d['children_stopped_by_token']],'services_differ':w['children_stopped_by_token'][0]['pid']!=d['children_stopped_by_token'][0]['pid'],'leftover_after':[w['children_after_stop'],d['children_after_stop']]}
chk['all_pass']=all(v for k,v in chk.items() if isinstance(v,bool))
json.dump(chk,open('C:/hive-work/cmp/build/engine-20261204/cohesive/p09-opengame-acceptance-result.json','w'),indent=1)
print(json.dumps({k:v for k,v in chk.items() if k!='project_record_equal_write_receipt'},indent=1)); print('mismatched fields:',[k for k,v in chk['project_record_equal_write_receipt'].items() if not v])
