"""Verify family catalog against public model cards and paper metadata, preserving evidence."""
import concurrent.futures
import hashlib
import json
from html.parser import HTMLParser
from html import unescape
from urllib.request import Request
from public_fetch import urlopen
from datetime import datetime
from agent import ROOT, CST, atomic

class PaperMeta(HTMLParser):
    def __init__(self):super().__init__();self.meta={}
    def handle_starttag(self,tag,attrs):
        if tag!='meta':return
        a=dict(attrs);key=a.get('name') or a.get('property')
        if key:self.meta.setdefault(key,[]).append(a.get('content',''))

def read(url):
    try:
        with urlopen(Request(url,headers={'User-Agent':'Mozilla/5.0 (AI Frontier Research)'}),timeout=22) as r:raw=r.read(6000000)
        data={'url':url,'ok':True,'hash':hashlib.sha256(raw).hexdigest()}
        if 'huggingface.co/api/models/' in url:
            card=json.loads(raw);data.update(modelId=card.get('id'),lastModified=card.get('lastModified'),tags=card.get('tags',[]),license=(card.get('cardData') or {}).get('license'),pipeline=card.get('pipeline_tag'))
        else:
            p=PaperMeta();p.feed(raw.decode('utf-8','replace'));m=p.meta
            data.update(title=(m.get('citation_title') or m.get('og:title') or [''])[0],authors=m.get('citation_author',[]),published=(m.get('citation_date') or [''])[0],excerpt=(m.get('og:description') or m.get('description') or [''])[0][:650])
        return data
    except Exception as e:
        if 'arxiv.org/abs/' in url:
            mirror='https://huggingface.co/api/papers/'+url.rsplit('/',1)[-1]
            try:
                with urlopen(Request(mirror,headers={'User-Agent':'AI-Frontier-Research'}),timeout=18) as r:raw=r.read(4000000)
                p=json.loads(raw)
                return {'url':url,'ok':True,'metadataUrl':mirror,'metadataSource':'Hugging Face Papers 收录的 arXiv 元数据（原站本次不可访问）','originalError':str(e)[:140],'hash':hashlib.sha256(raw).hexdigest(),'title':p['title'],'authors':[a['name'] for a in p.get('authors',[])],'published':p.get('publishedAt'),'excerpt':p.get('summary','')[:650]}
            except Exception as fallback:return {'url':url,'ok':False,'error':str(e)[:110]+'; metadata: '+str(fallback)[:100]}
        return {'url':url,'ok':False,'error':str(e)[:180]}

def main():
    seeds=json.loads((ROOT/'config/projects.json').read_text(encoding='utf-8'))['projects']
    urls=set()
    for p in seeds:
        if p['hf']:urls.add('https://huggingface.co/api/models/'+p['hf'])
        if p['paper']:urls.add('https://arxiv.org/abs/'+p['paper'])
        if p['official']:urls.add(p['official'])
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:evidence={x['url']:x for x in pool.map(read,sorted(urls))}
    checked=datetime.now(CST).isoformat();projects=[]
    oldpath=ROOT/'reports/catalog.json'
    old={p['id']:p for p in json.loads(oldpath.read_text(encoding='utf-8')).get('projects',[])} if oldpath.exists() else {}
    if old and not any(x['ok'] for x in evidence.values()):
        print('No public evidence source responded; preserved previous catalog.')
        return 1
    for seed in seeds:
        p=dict(seed);links=[];sources=[];paper={}
        if p['paper']:
            u='https://arxiv.org/abs/'+p['paper'];paper=evidence[u];sources.append(paper)
            links.append([('论文 · '+paper['title']) if paper.get('title') else '论文 · arXiv:'+p['paper']+'（元数据未取回）',u])
        if p['hf']:
            u='https://huggingface.co/api/models/'+p['hf'];sources.append(evidence[u]);links.append(['模型卡 · '+p['hf'],'https://huggingface.co/'+p['hf']])
        if p['official']:sources.append(evidence[p['official']]);links.append(['官方研究 / 产品入口',p['official']])
        authors=paper.get('authors',[])
        if not authors and p['paper'] and p['id'] in old and any(e.get('url')=='https://arxiv.org/abs/'+p['paper'] for e in old[p['id']].get('sourceEvidence',[])):
            authors=old[p['id']].get('paperAuthors',[])
        if p['id'] in old:
            prior=old[p['id']]
            for src in sources:
                if not src['ok']:
                    previous=next((v for v in prior.get('sourceEvidence',[]) if v['url']==src['url'] and v.get('ok')),None)
                    if previous:sources[sources.index(src)]=previous
            if not authors:authors=prior.get('paperAuthors',[])
        projects.append(dict(id=p['id'],domain=p['domain'],company=p['company'],project=p['project'],region=p['region'],maturity='open' if p['hf'] else 'research' if p['id'] in ('google-rt2','octo-policy') else 'product',updated=checked[:10],products=p['products'],algorithmLead='项目级现任算法负责人未单独核验。下列人员仅为所引论文署名作者；历史研究贡献不等于现任职位。',corePeople=[a+'（所引论文作者）' for a in authors[:5]] or ['未取得可核验的个人署名名单；不以公司管理层替代'],algorithm=p['description'],papers=links,media=[],notes='关注 '+ '、'.join(p['capabilities'])+'。所列型号是研究参考基线，非最新版本承诺。',capabilities=p['capabilities'],paperAuthors=authors,sourceEvidence=sources,retrievedAt=checked,coverageNote='人物为论文署名关系，非现任团队名录。'+(' 公开来源部分未取回，见证据状态。' if any(not x['ok'] for x in sources) else ' 已读取公开来源；内容仍需按版本理解。')))
    report={'generatedAt':checked,'projects':projects,'sources':list(evidence.values()),'note':'人物列表来自论文 citation_author；不据此推断当前负责人或任职。'}
    atomic(oldpath,json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({'projects':len(projects),'sources':len(evidence),'retrieved':sum(x['ok'] for x in evidence.values()),'failed':[{ 'url':x['url'],'error':x['error']} for x in evidence.values() if not x['ok']]},ensure_ascii=False))
    return 0 if any(x['ok'] for x in evidence.values()) else 1

if __name__=='__main__':raise SystemExit(main())
