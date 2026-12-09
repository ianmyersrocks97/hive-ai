import json,urllib.request,collections,os,sys
SHA='04d426f094d2a77374c3f3307514343dc63d6c9b'
H={'User-Agent':'hive-sizing-metadata/1'}
def get(u):
    return urllib.request.urlopen(urllib.request.Request(u,headers=H),timeout=60).read()
t=json.loads(get(f'https://api.github.com/repos/nexu-io/opengame/git/trees/{SHA}?recursive=1'))
print('truncated',t['truncated'],'entries',len(t['tree']))
B=[e for e in t['tree'] if e['type']=='blob']
tot=sum(e['size'] for e in B); print('blobs',len(B),'bytes',tot)
d=collections.defaultdict(lambda:[0,0])
for e in B:
    top=e['path'].split('/',1)[0] if '/' in e['path'] else '(root files)'
    d[top][0]+=1; d[top][1]+=e['size']
for k,(n,b) in sorted(d.items(),key=lambda x:-x[1][1]): print(f'{k:28s} {n:6d} files {b/1e6:9.2f} MB')
ext=collections.defaultdict(lambda:[0,0])
for e in B:
    x=os.path.splitext(e['path'])[1].lower() or '(none)'; ext[x][0]+=1; ext[x][1]+=e['size']
print('top ext:',[(k,v[0],round(v[1]/1e6,1)) for k,v in sorted(ext.items(),key=lambda x:-x[1][1])[:12]])
# subdirs of studio
sd=collections.defaultdict(lambda:[0,0])
for e in B:
    p=e['path'].split('/')
    if p[0]=='studio': k='/'.join(p[:2]); sd[k][0]+=1; sd[k][1]+=e['size']
print('studio subdirs:',{k:(v[0],round(v[1]/1e6,2)) for k,v in sorted(sd.items(),key=lambda x:-x[1][1])})
json.dump({'sha':SHA,'blobs':len(B),'bytes':tot,'by_top':{k:v for k,v in d.items()},'entries':[(e['path'],e['size']) for e in B]},open('C:/hive-work/opengame-native-04d426f/_scratch/sizing/tree-sizes.json','w'))
