"""Replace published news independently of optional ranking/media refreshes."""
import json
import re
import html
from datetime import datetime

def with_social(snapshot,root):
    path=root/'reports/social.json'
    if not path.exists():return snapshot
    social=json.loads(path.read_text(encoding='utf-8'));snapshot['social']=social
    def merged(old,added):return list({i['id']:i for i in old+added}.values())
    # The post's published date determines weekly membership; never use fetch time.
    start=datetime.fromisoformat(snapshot['news']['windowStart'])
    end=datetime.fromisoformat(snapshot['news']['windowEnd'])
    weekly=[i for i in social['items'] if start<datetime.fromisoformat(i['publishedAt'])<=end]
    snapshot['news']={**snapshot['news'],'items':merged(snapshot['news']['items'],weekly)}
    snapshot['media']={**snapshot['media'],'items':merged(snapshot['media'].get('items',[]),social['items'])}
    return snapshot

def sync(app, report, root):
    catalog_path=root/'reports/catalog.json'
    if catalog_path.exists():
        catalog=json.loads(catalog_path.read_text(encoding='utf-8'))
        encoded_projects=json.dumps(catalog['projects'],ensure_ascii=False).replace('<','\\u003c')
        app,count=re.subn(r'DATA.push\(\.\.\.\[.*?\]\);',lambda _: 'DATA.push(...'+encoded_projects+');',app,count=1,flags=re.S)
        if count!=1:raise ValueError('Missing catalog insertion point')
    pattern=r'(<script id="researchSnapshot" type="application/json">)(.*?)(</script>)'
    match=re.search(pattern,app,re.S)
    if not match:
        raise ValueError('Missing workbench research snapshot; refusing stale deployment')
    snapshot=json.loads(match.group(2))
    if catalog_path.exists():
        snapshot['catalog']={'generatedAt':catalog.get('generatedAt'),'note':catalog.get('note')}
    snapshot['news']=report
    for key,filename in [('media','media.json'),('rankings','rankings.json')]:
        path=root/'reports'/filename
        if path.exists():snapshot[key]=json.loads(path.read_text(encoding='utf-8'))
    snapshot=with_social(snapshot,root)
    if snapshot.get('social'):
        social=snapshot['social']
        counts=' · '.join(p['platform']+' '+str(p['uniqueItems'])+' 条' for p in social['platforms'])
        rows=''.join('<tr><td>'+html.escape(p['platform'])+'</td><td>'+str(p['queries'])+'</td><td>'+str(p['queriesWithResults'])+'</td><td>'+str(p['uniqueItems'])+'</td></tr>' for p in social['platforms'])
        panel='<section class="coverage-note" id="socialCoverage"><h2>社媒检索覆盖 · '+str(social['projectCount'])+' 项目</h2><p>'+html.escape(counts)+'</p><p>近30天公开索引；周内条目进入下方时间线，其余进入项目媒介页。账号身份、观点真伪与原帖全文未核验。公众号/小红书无有效索引结果，不表示没有动态或已完成账号采集。</p><details><summary>查看平台覆盖与缺口</summary><table><thead><tr><th>平台</th><th>查询数</th><th>有相关结果查询</th><th>去重摘录</th></tr></thead><tbody>'+rows+'</tbody></table><p>搜索时间 '+html.escape(social['generatedAt'])+' · <a href="../reports/social-coverage.md" target="_blank">逐项目检索审计 ↗</a></p></details></section>'
        app=app.replace('      <section class="ticker">',panel+'\n      <section class="ticker">',1)
        app=app.replace('X、小红书和公众号当前没有经验证的自动采集结果；这里不会用账号主','公开索引摘录已单列展示；未验证登录后采集或账号官方身份。这里不会用账号主')
        app=app.replace('尚未取得 X / 小红书 / 公众号的自动抓取结果。','X 仅有公开索引线索；公众号、小红书没有有效条目。完整覆盖见社媒检索状态。')
        app=app.replace("x.evidence==='discovery'?'媒体收录摘要，待原文核验'", "x.evidence==='discovery'?(x.category==='社媒公开索引'?'社媒搜索索引；账号身份、观点和原帖全文未核验':'媒体收录摘要，待原文核验')")
        # Put the provenance next to each excerpt, including third-party opinions.
        app=app.replace("${originalEvidence(x)}<div class=\"sub\">", "${originalEvidence(x)}${x.channel==='X/Twitter'||x.channel==='微信公众号'||x.channel==='小红书'?'<p class=\"coverage-note\">社媒搜索索引摘录；账号身份与原帖全文未核验。项目匹配为线索。</p>':''}<div class=\"sub\">")
    encoded=json.dumps(snapshot,ensure_ascii=False).replace('<','\\u003c')
    match=re.search(pattern,app,re.S)
    app=app[:match.start(2)]+encoded+app[match.end(2):]
    # Existing installations may have no optional published ranking/media files.
    start="    document.getElementById('reloadSnapshot').onclick="
    end="    document.getElementById('sourceStatuses').innerHTML="
    a=app.index(start);b=app.index(end,a)
    app=app[:a]+'''    async function refreshPublishedNews(manual=false){
      const status=document.getElementById('snapshotStatus');
      if(manual)status.textContent='正在读取已发布行业动态…';
      try{
        const base=new URL('../reports/',location.href);
        const r=await fetch(new URL('latest.json?v='+Date.now(),base),{cache:'no-store'});
        if(!r.ok)throw Error('周报 HTTP '+r.status);
        const news=await r.json();
        if(!Array.isArray(news.items)||!news.generatedAt)throw Error('周报格式异常');
        if(Date.parse(news.generatedAt)<Date.parse(RESEARCH.news.generatedAt)){
          status.textContent='已发布周报早于页面内置快照，保留较新内容。';return;
        }
        RESEARCH.news=news;
        const start=Date.parse(news.windowStart),end=Date.parse(news.windowEnd);
        const social=(RESEARCH.social?.items||[]).filter(i=>Date.parse(i.publishedAt)>start&&Date.parse(i.publishedAt)<=end);
        RESEARCH.news={...news,items:[...new Map([...news.items,...social].map(i=>[i.id,i])).values()]};
        generatedNews.splice(0,generatedNews.length,...RESEARCH.news.items.map(withProjects));
        document.getElementById('researchSnapshot').textContent=JSON.stringify(RESEARCH).replace(/</g,String.fromCharCode(92)+'u003c');
        renderTicker();renderDrawer();
        document.getElementById('sourceStatuses').innerHTML=news.sources.map(x=>`<div class="source-row"><strong>${escapeHtml(x.name)}</strong><span>${x.ok?'已检索':'未取回'}</span><span>${escapeHtml(x.error||'')}</span></div>`).join('');
        status.textContent='行业动态已同步 '+dateText(news.generatedAt)+'；排行榜与资料库另见各自日期。';
      }catch(e){status.textContent='未取得新周报：'+e.message+'。保留内置快照。';}
    }
    document.getElementById('reloadSnapshot').onclick=()=>refreshPublishedNews(true);
    if(/^https?:$/.test(location.protocol)&&!['localhost','127.0.0.1'].includes(location.hostname)){
      refreshPublishedNews();setInterval(()=>refreshPublishedNews(),300000);
    }
''' +app[b:]
    return app
