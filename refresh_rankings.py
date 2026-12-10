"""Fetch source-published ranking tables; never infer missing scores."""
import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request
from public_fetch import urlopen

ROOT=Path(__file__).resolve().parent
VIDEO_URL='https://artificialanalysis.ai/video/leaderboard/text-to-video'
MUSIC_URL='https://www.music-arena.org/leaderboard'
WORLD_URL='https://huggingface.co/spaces/Howieeeee/WorldScore_Leaderboard/raw/main/leaderboard.csv'
LLM_URL='https://artificialanalysis.ai/leaderboards/models'
IMAGE_URL='https://artificialanalysis.ai/image/leaderboard/text-to-image'

class Tables(HTMLParser):
    def __init__(self):
        super().__init__();self.tables=[];self.depth=0;self.row=None;self.cell=None;self.href=''
    def handle_starttag(self,tag,attrs):
        if tag=='table':
            if not self.depth:self.tables.append([])
            self.depth+=1
        if not self.depth:return
        if tag=='tr':self.row=[]
        if tag in ('td','th'):self.cell=[];self.href=''
        if tag=='a' and self.cell is not None:
            self.href=dict(attrs).get('href','') or self.href
    def handle_data(self,data):
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None:
            self.row.append({'text':re.sub(r'\s+',' ',' '.join(self.cell)).strip(),'url':self.href});self.cell=None
        if tag=='tr' and self.row is not None:
            if self.row and self.depth:self.tables[-1].append(self.row)
            self.row=None
        if tag=='table':self.depth=max(0,self.depth-1)

def parse_video(raw):
    parser=Tables();parser.feed(raw)
    rows=[]
    for table in parser.tables:
        if not table or not any(c['text']=='Elo' for c in table[0]):continue
        for r in table[1:]:
            if len(r)<6:continue
            score=re.match(r'(\d+(?:\.\d+)?)',r[3]['text'])
            rank=re.search(r'\d+',r[0]['text'])
            if not score or not rank:continue
            rows.append({'rank':int(rank[0]),'model':r[2]['text'],'score':float(score[1]),'interval':r[3]['text'],'votes':r[4]['text'],'release':r[5]['text'],'url':urljoin(VIDEO_URL,r[2]['url']) if r[2]['url'] else VIDEO_URL})
    if not rows:raise ValueError('视频表结构变化，未提取到分数')
    return [{'id':'aa-video','domain':'video','title':'Artificial Analysis · 文生视频','publisher':'Artificial Analysis（独立第三方评测）','metric':'Elo','sourceUrl':VIDEO_URL,'method':'AA-Video-T2V v2.1：同提示词生成视频，盲测配对偏好投票。分数来自此榜自身尺度，不可与其他 Elo 榜直接比较。','sourceUpdatedAt':None,'asOfNote':'原网页未提供统一更新时间；显示本次取回的 Overall 榜，保留区间和样本数。','rows':rows}]

def parse_music(raw):
    marker='window.gradio_config = '
    if marker not in raw:raise ValueError('Music Arena 数据配置缺失')
    config=json.JSONDecoder().raw_decode(raw.split(marker,1)[1])[0]
    components=config['components'];boards=[];label='';cutoff=None
    for c in components:
        props=c.get('props',{})
        if c['type']=='markdown':
            found=re.search(r'votes through (\d{4}-\d{2}-\d{2})',str(props.get('value','')))
            if found:cutoff=found[1]
    for c in components:
        props=c.get('props',{})
        if c['type']=='tabitem':label=props.get('label','')
        if c['type']!='dataframe':continue
        value=props.get('value',{});headers=value.get('headers',[])
        if 'Arena Score' not in headers:continue
        vocal='Vocal' in label
        rows=[]
        for values in value['data']:
            r=dict(zip(headers,values))
            rows.append({'rank':r['Rank'],'model':r['Model'],'score':r['Arena Score'],'interval':r.get('95% CI',''),'votes':r.get('# Votes',''),'organization':r.get('Organization',''),'url':MUSIC_URL,'access':r.get('Access','')})
        boards.append({'id':'music-vocal' if vocal else 'music-instrumental','domain':'music','title':'Music Arena · '+('人声歌曲' if vocal else '纯音乐'),'publisher':'Music Arena / CMU G-clef 研究团队','metric':'Arena Score','sourceUrl':MUSIC_URL,'paperUrl':'https://arxiv.org/abs/2507.20900','method':'Bradley–Terry 人类偏好模型；至少 30 票；bootstrap 95% 置信区间。人声和纯音乐分别排行。','sourceUpdatedAt':cutoff,'asOfNote':'官网注明投票截止日期，抓取时间不代表投票截止时间；与视频 Elo 不可直接比较。','rows':rows})
    if not boards:raise ValueError('Music Arena 未读取到排行榜')
    return boards

def parse_llm(raw):
    parser=Tables();parser.feed(raw);rows=[]
    for table in parser.tables:
        # The published header has grouped rows; identify the actual metric row.
        for i,header in enumerate(table):
            labels=[c['text'] for c in header]
            if 'Artificial Analysis Intelligence Index' not in labels or 'Model' not in labels:continue
            model=labels.index('Model');scorecol=labels.index('Artificial Analysis Intelligence Index')
            for cells in table[i+1:]:
                if len(cells)<=max(model,scorecol):continue
                match=re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*',cells[scorecol]['text'])
                if not match:continue
                rows.append({'model':cells[model]['text'],'score':float(match[1]),'url':urljoin(LLM_URL,cells[model]['url']) if cells[model]['url'] else LLM_URL})
    if not rows:raise ValueError('LLM Intelligence Index 表结构变化，无可核验数值')
    rows.sort(key=lambda r:r['score'],reverse=True)
    for i,r in enumerate(rows):r['rank']=i+1
    return [{'id':'aa-llm','domain':'llm','title':'Artificial Analysis · LLM Intelligence Index','publisher':'Artificial Analysis（独立第三方评测）','metric':'Intelligence Index','sourceUrl':LLM_URL,'sourceUpdatedAt':None,'method':'原榜 Intelligence Index 多项能力综合指标；按页面公开数值排序。推理档位属于模型配置的一部分，不与视频/图像偏好 Elo 混比。','asOfNote':'展示抓取时原榜综合指数；评测集版本、推理预算和运行成本请同时查原榜。无样本或置信区间时不补写。','rows':rows}]

def parse_image(raw):
    # Same source table schema as its video preference leaderboard.
    b=parse_video(raw)[0]
    for r in b['rows']:
        if r['url'].startswith(VIDEO_URL):r['url']=IMAGE_URL
        elif r['url'].startswith('https://artificialanalysis.ai/'):
            r['url']=r['url'].replace('/video/','/image/')
    b.update(id='aa-image',domain='image',title='Artificial Analysis · 文生图偏好榜',sourceUrl=IMAGE_URL,metric='Elo',publisher='Artificial Analysis（独立第三方评测）',method='按原榜公开人类配对偏好 Elo、置信区间和样本量展示。图像模型的推理档位和定价会影响比较；不等于编辑、OCR 或所有视觉能力总榜。',asOfNote='抓取时的文生图 Overall 榜；不同能力榜、Elo 与 LLM Intelligence Index 不可合并比较。')
    return [b]

def parse_world(raw):
    rows=list(csv.DictReader(io.StringIO(raw)));boards=[]
    for suffix,metric in [('static','WorldScore-Static'),('dynamic','WorldScore-Dynamic')]:
        ranked=[]
        for row in rows:
            try:score=float(row[metric])
            except (ValueError,KeyError):continue
            name=row.get('Model Name','');link=re.match(r'\[(.*?)\]\((.*?)\)',name)
            ranked.append({'model':link[1] if link else name,'url':link[2] if link else 'https://haoyi-duan.github.io/WorldScore/','score':score,'evaluatedBy':row.get('Evaluated by',''),'sampledBy':row.get('Sampled by',''),'reportedDate':row.get('Date',''),'modelType':row.get('Model Type',''),'access':row.get('Accessibility','')})
        ranked.sort(key=lambda r:r['score'],reverse=True)
        for i,row in enumerate(ranked):row['rank']=i+1
        boards.append({'id':'worldscore-'+suffix,'domain':'world','title':'WorldScore · '+('静态世界' if suffix=='static' else '动态世界'),'publisher':'WorldScore 原论文团队（Stanford 等）','metric':metric,'sourceUrl':'https://huggingface.co/spaces/Howieeeee/WorldScore_Leaderboard','dataUrl':WORLD_URL,'paperUrl':'https://arxiv.org/abs/2504.00983','method':'按原始 CSV 的 '+metric+' 分数降序。评测世界生成的控制、质量与一致性；不代表所有世界模型/机器人能力的统一排名。保留自报团队，不能把团队提交等同于独立复测。','sourceUpdatedAt':max((r['reportedDate'] for r in ranked),default=None),'asOfNote':'条目日期为原榜报告日期；CSV 存在少量额外列，本页面仅读取明确命名的指标列。','rows':ranked})
    if not any(b['rows'] for b in boards):raise ValueError('WorldScore 无有效数值')
    return boards

def main():
    target=ROOT/'reports/rankings.json';old=json.loads(target.read_text(encoding='utf-8')) if target.exists() else {'boards':[]}
    boards=[];sources=[];checked=datetime.now(timezone(timedelta(hours=8))).isoformat()
    for name,url,parser,ids in [('Artificial Analysis',VIDEO_URL,parse_video,['aa-video']),('Music Arena',MUSIC_URL,parse_music,['music-vocal','music-instrumental']),('WorldScore',WORLD_URL,parse_world,['worldscore-static','worldscore-dynamic']),('Artificial Analysis LLM',LLM_URL,parse_llm,['aa-llm']),('Artificial Analysis Image',IMAGE_URL,parse_image,['aa-image'])]:
        try:
            with urlopen(Request(url,headers={'User-Agent':'Mozilla/5.0 (AI Research Reader)'}),timeout=35) as r:raw=r.read(15_000_000)
            parsed=parser(raw.decode('utf-8-sig'));digest=hashlib.sha256(raw).hexdigest()
            for b in parsed:b.update(retrievedAt=checked,contentHash=digest,status='ok')
            boards.extend(parsed);sources.append({'name':name,'ok':True,'retrievedAt':checked,'rows':sum(len(b['rows']) for b in parsed)})
        except Exception as e:
            kept=[{**b,'status':'stale','refreshError':str(e)} for b in old['boards'] if b['id'] in ids];boards.extend(kept)
            sources.append({'name':name,'ok':False,'retrievedAt':checked,'error':str(e),'preservedPrevious':bool(kept)})
    result={'generatedAt':checked,'boards':boards,'sources':sources}
    target.parent.mkdir(exist_ok=True);tmp=target.with_suffix('.tmp');tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(target)
    print(json.dumps(sources,ensure_ascii=False))
    return 0 if boards else 1

if __name__=='__main__':raise SystemExit(main())
