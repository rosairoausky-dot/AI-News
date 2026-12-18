"""Search public social indexes for every project; record gaps, never fake login access."""
import concurrent.futures
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import quote, urlsplit
from urllib.request import Request
from agent import ROOT, CST, atomic, clean, timestamp, safe_url
from public_fetch import urlopen

PLATFORMS={'X/Twitter':('x.com','twitter.com'),'微信公众号':('mp.weixin.qq.com',),'小红书':('xiaohongshu.com','xhslink.com')}

def relevant(item,p):
    text=clean(item.get('title','')+' '+item.get('summary','')).lower()
    # A search query is not evidence of relevance: verify an explicit project mention.
    names=[s.strip() for s in re.split(r'[/／]',p['project'])]
    names=[re.sub(r'\s*[（(].*','',n).strip() for n in names]
    names=[n for n in names if len(n)>=3 and n not in ['o 系列','RT 系列']]
    if not names:return False
    if re.search(r'\(@[\w]+\)\s*-\s*X$',item.get('title','')):return False
    def found(name):
        n=name.lower()
        return bool(re.search(r'(?<![a-z0-9])'+re.escape(n)+r'(?![a-z0-9])',text)) if re.fullmatch(r'[a-z0-9 -]+',n) else n in text
    return any(found(n) for n in names)

def projects():
    app=(ROOT/'workbench/ai-frontier-atlas.html').read_text(encoding='utf-8')
    base=app[app.index('const DATA = ['):app.index('DATA.push(')]
    rows=[]
    for block in re.split(r'\n\s*\{\s*\n\s*id:',base)[1:]:
        def field(name):
            m=re.search((r'^' if name=='id' else r'\b'+name+r':')+r'\s*"([^"]+)"',block)
            return m.group(1) if m else ''
        rows.append({'id':field('id'),'domain':field('domain'),'company':field('company'),'project':field('project')})
    rows+=json.loads((ROOT/'reports/catalog.json').read_text(encoding='utf-8'))['projects']
    return list({p['id']:p for p in rows}.values())

def host_matches(url,domains):
    try:
        h=(urlsplit(url).hostname or '').lower()
        return any(h==d or h.endswith('.'+d) for d in domains)
    except ValueError:return False

def deduplicate(rows):
    seen={}
    for item in rows:
        key=(item['channel'],item['title'],item['publishedAt'])
        if key in seen:
            previous=seen[key]
            previous['projectIds']=sorted(set(previous['projectIds']+item['projectIds']))
            previous['domains']=sorted(set(previous['domains']+item['domains']))
        else:seen[key]=item
    return list(seen.values())

def parse(raw,p,platform,query,checked):
    domains=PLATFORMS[platform];items=[];rejected=0
    for node in ET.fromstring(raw).iter('item'):
        title=clean(node.findtext('title'));url=node.findtext('link') or ''
        source=node.find('source');source_url=source.get('url','') if source is not None else ''
        publisher=source.text if source is not None else ''
        # Search providers can ignore site:; platform provenance must be explicit.
        if not host_matches(source_url,domains):rejected+=1;continue
        if len(title)<9 or title.startswith('- '):rejected+=1;continue
        if not safe_url(url):rejected+=1;continue
        dt=timestamp(node.findtext('pubDate'))
        if not dt or not checked-timedelta(days=30)<dt<=checked:rejected+=1;continue
        summary=clean(node.findtext('description'))
        items.append({'id':'social-'+hashlib.sha256(url.encode()).hexdigest()[:24],
          'title':title,'summary':summary or '搜索索引未提供额外摘要。',
          'url':url,'sourceUrl':source_url,'source':publisher or platform,'channel':platform,
          'publishedAt':dt.isoformat(),'retrievedAt':checked.isoformat(),'domains':[p['domain']],
          'projectIds':[p['id']],'category':'社媒公开索引','evidence':'discovery',
          'verification':'搜索索引收录摘录，未读取登录后原帖全文；发布账号及官方身份尚未核验',
          'summaryOrigin':'Google News RSS 搜索索引','query':query,'accountVerified':False,
          'associationBasis':'以项目名进行站点检索；关联为检索线索，非官方账号发布认定'})
    return items,rejected

def search(task):
    p,platform,checked=task;domains=PLATFORMS[platform]
    terms=p['project'].split('/')[0].strip()
    aliases={'GPT / o 系列':'OpenAI','GPT':'OpenAI','Vidu':'Vidu','Kling':'可灵','Sora':'Sora','Genie':'DeepMind Genie'}
    terms=aliases.get(terms,terms)
    query='('+' OR '.join('site:'+d for d in domains)+') "'+terms+'" when:30d'
    url='https://news.google.com/rss/search?q='+quote(query)+'&hl=zh-CN&gl=CN&ceid=CN:zh-Hans'
    status={'projectId':p['id'],'project':p['project'],'domain':p['domain'],'platform':platform,
      'query':query,'searchUrl':url,'checkedAt':checked.isoformat(),'mode':'public_search_index',
      'ok':False,'count':0,'note':'公开搜索索引不覆盖登录后全部帖子，不代表账号持续采集。'}
    for attempt in range(2):
        try:
            with urlopen(Request(url,headers={'User-Agent':'AI-Frontier-Public-Research/1.0'}),timeout=16) as response:raw=response.read(4000000)
            items,rejected=parse(raw,p,platform,query,checked)
            relevant_items=[i for i in items if relevant(i,p)]
            rejected+=len(items)-len(relevant_items);items=relevant_items
            status.update(ok=True,count=len(items),rejected=rejected,status='indexed_results' if items else 'no_indexed_results')
            return status,items
        except Exception as exc:status.update(error=str(exc)[:200],status='fetch_failed')
    return status,[]

def main():
    checked=datetime.now(CST);rows=projects();tasks=[(p,platform,checked) for p in rows for platform in PLATFORMS]
    statuses=[];items={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for status,found in pool.map(search,tasks):
            statuses.append(status)
            for item in found:
                if item['id'] in items:
                    item['projectIds']=sorted(set(item['projectIds']+items[item['id']]['projectIds']))
                    item['domains']=sorted(set(item['domains']+items[item['id']]['domains']))
                items[item['id']]=item
    if not any(s['ok'] for s in statuses):
        print('All social index queries failed; previous social report retained.');return 1
    items={i['id']:i for i in deduplicate(items.values())}
    for status in statuses:
        if status['ok']:
            status['count']=sum(status['projectId'] in i['projectIds'] and status['platform']==i['channel'] for i in items.values())
    report={'generatedAt':checked.isoformat(),'windowStart':(checked-timedelta(days=30)).isoformat(),
      'projectCount':len(rows),'queryCount':len(tasks),'items':sorted(items.values(),key=lambda x:x['publishedAt'],reverse=True),
      'sources':statuses,'note':'逐项目三平台公开索引检索；不等于平台全量采集或官方账号认证。无索引结果不表示没有发布。',
      'platforms':[{ 'platform':platform,'queries':sum(s['platform']==platform for s in statuses),
        'successful':sum(s['platform']==platform and s['ok'] for s in statuses),
        'queriesWithResults':sum(s['platform']==platform and s['count']>0 for s in statuses),
        'uniqueItems':sum(i['channel']==platform for i in items.values())} for platform in PLATFORMS]}
    atomic(ROOT/'reports/social.json',json.dumps(report,ensure_ascii=False,indent=2))
    lines=['# 社媒覆盖审计 · '+checked.date().isoformat(),'','本轮覆盖 '+str(len(rows))+' 个项目 × 3 个平台，共 '+str(len(tasks))+' 次站点检索。时间窗口30天；周内内容同步主时间线，其余保留在项目媒介资料中。','','索引摘录不等于原帖全文；账号身份和项目匹配未逐条人工核验。没有索引结果不能解读为没有动态。','','| 平台 | 查询数 | 成功响应 | 有结果查询 | 去重条目 |','|---|---:|---:|---:|---:|']
    for p in report['platforms']:lines.append('|'+p['platform']+'|'+str(p['queries'])+'|'+str(p['successful'])+'|'+str(p['queriesWithResults'])+'|'+str(p['uniqueItems'])+'|')
    lines+=['','## 每个项目的检索状态','','| 项目 | 平台 | 状态 | 条目 |','|---|---|---|---:|']
    for s in statuses:lines.append('|'+s['project'].replace('|','/')+'|'+s['platform']+'|'+s['status']+'|'+str(s['count'])+'|')
    atomic(ROOT/'reports/social-coverage.md','\n'.join(lines)+'\n')
    print(json.dumps({'projects':len(rows),'queries':len(tasks),'items':len(items),'platforms':report['platforms']},ensure_ascii=True));return 0

if __name__=='__main__':raise SystemExit(main())
