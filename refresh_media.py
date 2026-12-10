"""Read public source entries into an in-page publication library, not account links."""
import concurrent.futures
import json
import re
from datetime import datetime
from pathlib import Path
from html.parser import HTMLParser
from urllib.request import Request
from public_fetch import urlopen
from agent import ROOT, CST, fetch_source, classify, timestamp, atomic, clean

class MetaDescription(HTMLParser):
    def __init__(self):
        super().__init__();self.description='';self.in_article=False;self.in_p=False;self.paragraphs=[];self.current=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='meta' and (a.get('property')=='og:description' or a.get('name')=='description'):
            self.description=a.get('content','') or self.description
        if tag=='article':self.in_article=True
        if tag=='p' and self.in_article:self.in_p=True;self.current=[]
    def handle_data(self,data):
        if self.in_p:self.current.append(data)
    def handle_endtag(self,tag):
        if tag=='p' and self.in_p:
            text=' '.join(' '.join(self.current).split())
            if len(text)>90:self.paragraphs.append(text)
            self.in_p=False
        if tag=='article':self.in_article=False

def enrich(item):
    if len(item.get('summary',''))>60:return item
    try:
        with urlopen(Request(item['url'],headers={'User-Agent':'Mozilla/5.0'}),timeout=12) as r:raw=r.read(4_000_000).decode('utf-8','replace')
        p=MetaDescription();p.feed(raw)
        body=raw.split('</h1>',1)[-1]
        paragraphs=[clean(x) for x in re.findall(r'<p(?:\s[^>]*)?>(.*?)</p>',body,re.S)]
        paragraphs=[x for x in paragraphs if len(x)>100 and not any(w in x.lower() for w in ['cookie policy','privacy policy','subscribe to','sign up for','log in to'])]
        description='' if p.description.startswith('A Blog post by') else p.description
        candidates=[description]+(p.paragraphs or paragraphs)[:2]
        excerpt=' '.join(dict.fromkeys(c for c in candidates if c and 'We’re on a journey to advance' not in c))
        if excerpt:
            item['summary']=' '.join(excerpt.split()[:70])[:460];item['summaryOrigin']='原网页公开摘要 / 导言短摘录'
    except Exception as e:item['excerptError']=str(e)[:140]
    return item

def main():
    sources=json.loads((ROOT/'config/sources.json').read_text(encoding='utf-8'))
    # Library includes older official publications, explicitly separate from weekly news.
    sources=[s for s in sources if s.get('kind')=='rss' and s.get('evidence')=='primary']
    items=[];statuses=[];checked=datetime.now(CST).isoformat()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for source,rows,error in pool.map(fetch_source,sources):
            for row in rows:
                item=classify(row,source)
                if item:
                    item['retrievedAt']=checked
                    dt=timestamp(item.get('publishedAt'));item['publishedAt']=dt.isoformat() if dt else None
                    items.append(item)
            statuses.append({'name':source['name'],'ok':error is None,'error':error})
    items.sort(key=lambda x:x.get('publishedAt') or '',reverse=True)
    items=list({x['id']:x for x in items}.values())
    # A broad LLM feed should not displace all older music/world/speech sources.
    from agent import DOMAINS
    chosen=set()
    for domain in DOMAINS:
        chosen.update(x['id'] for x in [i for i in items if domain in i['domains']][:60])
    items=[x for x in items if x['id'] in chosen][:450]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        items=list(pool.map(enrich,items))
    if not items:
        print('No publication entries retrieved; kept previous library.')
        return 1
    atomic(ROOT/'reports/media.json',json.dumps({'generatedAt':checked,'items':items,'sources':statuses,'note':'官方发布资料库，可包含历史文章；不冒充本周动态。'},ensure_ascii=False,indent=2))
    print('Publication library:',len(items),'source excerpts')
    return 0

if __name__=='__main__':raise SystemExit(main())
