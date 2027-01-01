import os, json, re, html, time, threading, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone

REGIONS=[('SG',['singapore','新加坡',' sg ']),('US',['united states','usa','美国','virginia','oregon','california','dallas','chicago','new york',' us ']),('HK',['hong kong','香港',' hk ']),('UK',['united kingdom','london','英国','伦敦',' uk ']),('JP',['japan','tokyo','osaka','日本','东京',' jp '])]
LONG=['always free','always-free','forever free','free forever','lifetime free','permanently free','长期免费','永久免费','终身免费','no expiry','never expires']
NOCARD=['no credit card','without credit card','no card required','无需绑卡','不用绑卡','免绑卡']
CARD=['credit card required','card required','需要绑卡','需绑卡','绑定信用卡']
CURATED=[
 {'title':'Oracle Cloud Always Free','url':'https://www.oracle.com/cloud/free/','source':'Oracle 官网','text':'Always Free ARM Ampere A1 Singapore Tokyo Osaka London US regions. Long-term free tier; signup may require card verification, check official terms.','regions':['SG','JP','UK','US'],'long_term':True,'card':'可能需验证卡'},
 {'title':'Google Cloud Free Tier','url':'https://cloud.google.com/free','source':'Google Cloud 官网','text':'Free Tier e2-micro in selected US regions, long-term free limits; signup may require card.','regions':['US'],'long_term':True,'card':'可能需绑卡'},
 {'title':'AWS Free Tier','url':'https://aws.amazon.com/free/','source':'AWS 官网','text':'Free Tier EC2 in Singapore Tokyo London Hong Kong US; some offers are time-limited trials, check expiry.','regions':['SG','HK','UK','JP','US'],'long_term':False,'card':'可能需绑卡'},
 {'title':'Microsoft Azure Free Account','url':'https://azure.microsoft.com/en-us/pricing/free-services/','source':'Azure 官网','text':'Always-free services plus trial credits in Singapore Hong Kong Japan UK US regions; check terms.','regions':['SG','HK','UK','JP','US'],'long_term':True,'card':'可能需绑卡'},
 {'title':'Alibaba Cloud Free Trial','url':'https://www.alibabacloud.com/free','source':'Alibaba Cloud 官网','text':'Free trial ECS Singapore Hong Kong Japan UK US; usually time-limited, long-term only if official page says so.','regions':['SG','HK','UK','JP','US'],'long_term':False,'card':'以官网为准'},
 {'title':'Tencent Cloud Free Tier','url':'https://www.tencentcloud.com/act/pro/free','source':'Tencent Cloud 官网','text':'Free trial cloud server Singapore Hong Kong Tokyo London US; check duration and card rules.','regions':['SG','HK','UK','JP','US'],'long_term':False,'card':'以官网为准'},
]
STATE={'updated_at':None,'items':[],'errors':[],'scanning':False}
LOCK=threading.Lock()
UA={'User-Agent':'vera-vps-deals-bot/1.1 (+public free VPS scanner)'}

def fetch(url,timeout=15):
    req=urllib.request.Request(url,headers=UA)
    with urllib.request.urlopen(req,timeout=timeout) as r:
        return r.read(2000000).decode('utf-8','ignore')

def clean(s):
    return re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]+>',' ',s or ''))).strip()

def relevant(title,text=''):
    t=(title+' '+text).lower()
    strong=any(k in t for k in ['free vps','free server','free cloud','free tier','free trial','always free','always-free','免费vps','免费服务器','免费云','0元','free ecs','free ec2','free vm','free instance'])
    if not strong: return False
    if not any(k in t for k in ['vps','server','cloud','ecs','ec2','instance','服务器','云']): return False
    return True

def score(item):
    t=(' '+item.get('title','')+' '+item.get('text','')+' ').lower()
    regs=item.get('regions') or [c for c,ks in REGIONS if any(k in t for k in ks)]
    item['regions']=regs
    s=0
    if item.get('long_term') or any(k in t for k in LONG): item['long_term']=True; s+=50
    if any(k in t for k in NOCARD): item['card']='明确免绑卡'; s+=35
    elif any(k in t for k in CARD): item.setdefault('card','可能需绑卡'); s-=15
    else: item.setdefault('card','未知/以官网为准')
    for i,(c,_) in enumerate(REGIONS):
        if c in regs: s+=30-i*3
    if 'free' in t or '免费' in t: s+=20
    if 'trial' in t or '试用' in t: s-=8
    item['score']=s
    return item

def add(items,title,url,source,text='',date=''):
    if title and url and url.startswith('http') and relevant(title,text):
        items.append({'title':clean(title)[:180],'url':url,'source':source,'text':clean(text)[:600],'date':date,'long_term':False})

def scan():
    with LOCK:
        if STATE['scanning']: return
        STATE['scanning']=True
    items=[]; errors=[]
    for c in CURATED:
        it=dict(c)
        try:
            page=clean(fetch(it['url'],12)).lower()
            it['official_check']='官网可达'+('，含 free 字样' if 'free' in page else '')
        except Exception as e:
            it['official_check']='官网抓取失败，以链接为准'; errors.append(c['source']+': '+str(e)[:100])
        items.append(it)
    for name,url in [('LowEndBox RSS','https://lowendbox.com/feed/'),('LowEndTalk Offers RSS','https://lowendtalk.com/categories/offers/feed.rss')]:
        try:
            root=ET.fromstring(fetch(url))
            for node in root.iter('item'):
                add(items,node.findtext('title',''),node.findtext('link',''),name,node.findtext('description',''),node.findtext('pubDate',''))
        except Exception as e: errors.append(name+': '+str(e)[:100])
    for q in ['free VPS','always free cloud server','free tier cloud server']:
        try:
            u='https://hn.algolia.com/api/v1/search_by_date?query='+urllib.parse.quote(q)+'&tags=story&hitsPerPage=10'
            data=json.loads(fetch(u))
            for h in data.get('hits',[]):
                add(items,h.get('title'),h.get('url') or ('https://news.ycombinator.com/item?id='+str(h.get('objectID'))),'Hacker News 公开讨论','',h.get('created_at',''))
        except Exception as e: errors.append('HN '+q+': '+str(e)[:100])
    try:
        u='https://api.github.com/search/repositories?q='+urllib.parse.quote('free-vps in:name,description')+'&sort=updated&order=desc&per_page=10'
        data=json.loads(fetch(u))
        for r in data.get('items',[]):
            add(items,r.get('full_name'),r.get('html_url'),'GitHub 公开仓库',r.get('description') or '',r.get('updated_at',''))
    except Exception as e: errors.append('GitHub: '+str(e)[:100])
    seen=set(); out=[]
    for it in items:
        if it['url'] in seen: continue
        seen.add(it['url']); out.append(score(it))
    out.sort(key=lambda x:(-x['score'],x['title'].lower()))
    with LOCK:
        STATE.update(updated_at=datetime.now(timezone.utc).isoformat(),items=out[:60],errors=errors[:10],scanning=False)
    print('scan done',len(out),STATE['updated_at'],flush=True)

def loop():
    while True:
        try: scan()
        except Exception as e:
            print('scan error',e,flush=True)
            with LOCK: STATE['scanning']=False
        time.sleep(86400)  # 每日扫描一次

def page():
    rows=''
    for i,it in enumerate(STATE['items'],1):
        rows+=f"<tr><td>{i}</td><td><a href='{html.escape(it['url'])}' target='_blank' rel='noopener'>{html.escape(it['title'])}</a><br><small>{html.escape(it.get('text',''))}</small></td><td>{' '.join(it.get('regions') or ['-'])}</td><td>{'长期免费优先' if it.get('long_term') else '限时/未知'}</td><td>{html.escape(it.get('card',''))}</td><td>{it.get('score',0)}</td><td>{html.escape(it.get('source',''))}<br><small>{html.escape(it.get('official_check',''))}</small></td></tr>"
    return f"""<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>VPS 羊毛扫描机器人</title><style>body{{font-family:system-ui,sans-serif;margin:24px;line-height:1.5}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ddd;padding:8px;vertical-align:top}}th{{background:#f3f7e8}}small{{color:#555}}</style><h1>VPS 羊毛扫描机器人</h1><p>每天自动扫描公开免费 VPS 信息；优选地区顺序 SG、US、HK、UK、JP；长期免费与明确免绑卡优先。部署于 DeployVera 免费档，未绑卡。所有优惠以官网条款为准，注册前核对期限、地区库存与绑卡要求。</p><p>上次扫描（UTC）：{STATE['updated_at'] or '扫描中…'} · 结果 {len(STATE['items'])} 条 · <a href='/api/deals'>JSON API</a> · <a href='/health'>健康检查</a></p><table><tr><th>#</th><th>优惠</th><th>地区</th><th>期限</th><th>绑卡</th><th>分</th><th>来源</th></tr>{rows}</table><p><small>抓取提示：{html.escape('; '.join(STATE['errors']))}</small></p></html>"""

class H(BaseHTTPRequestHandler):
    def send_body(self,body,ctype='text/html; charset=utf-8'):
        b=body.encode() if isinstance(body,str) else body
        self.send_response(200); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path.startswith('/health'): self.send_body(json.dumps({'ok':True,'updated_at':STATE['updated_at'],'count':len(STATE['items'])}),'application/json')
        elif self.path.startswith('/api/deals'): self.send_body(json.dumps(STATE,ensure_ascii=False),'application/json; charset=utf-8')
        else: self.send_body(page())
    def log_message(self,*a): pass

if __name__=='__main__':
    threading.Thread(target=loop,daemon=True).start()
    port=int(os.environ.get('PORT','8080'))
    print('listening',port,flush=True)
    ThreadingHTTPServer(('0.0.0.0',port),H).serve_forever()
