import json,time,os,threading,statistics,math
from urllib.request import urlopen,Request
from urllib.parse import urlsplit
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
BASE='https://contract.mexc.com/api/v1/contract/'
state={'market':0,'rows':{},'errors':{},'journal':[],'updated':0}
lock=threading.Lock()
def get(path):
 with urlopen(Request(BASE+path,headers={'User-Agent':'Mozilla/5.0'}),timeout=10) as r:
  j=json.load(r)
 if not j.get('success'):raise ValueError(str(j)[:100])
 return j['data']
def analyze(s,t,old):
 k=get('kline/'+s+'?interval=Min5')
 c=list(map(float,k['close']))[:-1]; h=list(map(float,k['high']))[:-1]; l=list(map(float,k['low']))[:-1]
 if len(c)<60:raise ValueError('Недостаточно свечей')
 p=float(t['lastPrice']); atr=statistics.mean([max(h[i]-l[i],abs(h[i]-c[i-1]),abs(l[i]-c[i-1])) for i in range(len(c)-14,len(c))])
 if p<=0 or atr<=0:raise ValueError('Некорректная цена')
 d=get('depth/'+s+'?limit=20')
 bid=sum(float(x[0])*float(x[1]) for x in d['bids']);ask=sum(float(x[0])*float(x[1]) for x in d['asks'])
 spread=(float(d['asks'][0][0])-float(d['bids'][0][0]))/p
 imbalance=(bid-ask)/max(bid+ask,1e-20)
 trades=get('deals/'+s+'?limit=100')
 buy=sum(float(x['v']) for x in trades if x['T']==1);sell=sum(float(x['v']) for x in trades if x['T']==2)
 flow=(buy-sell)/max(buy+sell,1e-20)
 oi=float(t.get('holdVol') or 0); prev=old.get('oi',0)
 change=(oi/prev-1)*100 if prev else None
 returns=[c[i]/c[i-1]-1 for i in range(1,len(c))]
 target=returns[-5:]; matches=[]
 for i in range(5,len(returns)-12,12):
  dist=sum((a-b)**2 for a,b in zip(target,returns[i-5:i]))
  matches.append((dist,c[i+12]/c[i]-1))
 analog=[x[1] for x in sorted(matches)[:20]]
 trend=(statistics.mean(c[-8:])-statistics.mean(c[-30:]))/atr
 score=math.tanh(trend)*.4+imbalance*.25+flow*.25+(sum(x>0 for x in analog)/len(analog)*2-1)*.1
 direction='LONG' if score>.45 else 'SHORT' if score<-.45 else 'WAIT'
 risk=max(atr*1.5,p*.003); sign=1 if direction=='LONG' else -1
 if spread>.002 or risk/p>.04 or not trades:direction='WAIT'
 return dict(symbol=s,price=p,score=round(score,3),side=direction,sl=p-sign*risk if direction!='WAIT' else None,tp=p+sign*risk*2.5 if direction!='WAIT' else None,rr=(risk*2.5-p*.0012)/(risk+p*.0012),oi=oi,oiChange=change,delta=buy-sell,flow=flow,imbalance=imbalance,spread=spread,analog=len(analog),analogUp=sum(x>0 for x in analog),time=time.time())
def scan():
 while True:
  try:
   tick=get('ticker'); details=get('detail')
   active={x['symbol'] for x in details if x.get('quoteCoin')=='USDT' and x.get('state')==0}
   tick=[x for x in tick if x['symbol'] in active]
   tick.sort(key=lambda x:float(x.get('amount24') or 0),reverse=True)
   with lock:state['market']=len(tick)
   for t in tick:
    s=t['symbol']
    try:
     with lock:old=state['rows'].get(s,{}).copy()
     row=analyze(s,t,old)
     with lock:
      state['rows'][s]=row;state['updated']=time.time();state['errors'].pop(s,None)
      pending=next((j for j in state['journal'] if j['symbol']==s and j['result']=='OPEN'),None)
      if pending:
       p=row['price'];sgn=1 if pending['side']=='LONG' else -1
       if (p-pending['tp'])*sgn>=0:pending['result']='TP observed'
       elif (p-pending['sl'])*sgn<=0:pending['result']='SL observed'
       elif time.time()-pending['time']>3600:pending['result']='Expired'
      elif row['side']!='WAIT' and row['rr']>1.5:
       state['journal'].append(dict(row,result='OPEN'));state['journal']=state['journal'][-1000:]
    except Exception as e:
     with lock:state['errors'][s]=str(e)[:120]
    time.sleep(.45)
  except Exception as e:
   with lock:state['errors']['market']=str(e)[:160]
  time.sleep(15)
HTML="""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MEXC FUTURES INTELLIGENCE PRO</title><style>body{background:#101827;color:#eee;font:15px system-ui;margin:auto;padding:14px;max-width:750px}article,section{background:#202d40;padding:14px;margin:10px 0;border-radius:12px}input,select{font:inherit;padding:8px;max-width:95%}small{color:#bac7d9}b{color:#67e1ab}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h2>MEXC FUTURES INTELLIGENCE PRO</h2><p id="status">Подключение...</p><section><input id="q" placeholder="Поиск SOL, XRP..."><select id="mode"><option>Все</option><option>LONG</option><option>SHORT</option><option>WAIT</option></select><p>Депозит USDT <input id="cap" type="number" value="130"></p><small>Риск 1% с условными расходами 0,12%. Анализ 5m. Только свежие сигналы (до 5 минут).</small></section><div id="rows"></div><details><summary>Журнал наблюдений</summary><pre id="journal"></pre></details><details><summary>Ошибки источников</summary><pre id="errors"></pre></details><p>Дельта последних сделок, не непрерывный CVD. Исторические аналоги — экспериментальная эвристика. TP/SL проверяются по снимкам цены, не по всем сделкам. Журнал в памяти сервера сбрасывается при перезапуске.</p><script>
const $=x=>document.getElementById(x);let data={rows:{},journal:[],errors:{}};function fmt(x){return x==null?'—':Number(x).toLocaleString('ru-RU',{maximumSignificantDigits:10})}
function render(){let all=Object.values(data.rows),fresh=all.filter(x=>Date.now()/1000-x.time<300);$('status').textContent='Рынок: '+(data.market||0)+' | Проверено: '+all.length+' | Свежие: '+fresh.length;let rows=fresh.filter(x=>x.symbol.includes($('q').value.toUpperCase())&&($('mode').value==='Все'||x.side===$('mode').value)).sort((a,b)=>Math.abs(b.score)-Math.abs(a.score));$('rows').replaceChildren();for(let x of rows.slice(0,100)){let e=document.createElement('article');let size=x.sl?Math.max(0,+$('cap').value)*.01/(Math.abs(x.price-x.sl)/x.price+.0012):0;e.textContent=x.symbol+' · '+x.side+' | '+fmt(x.price)+' | SL '+fmt(x.sl)+' | TP '+fmt(x.tp)+' | RR '+fmt(x.rr)+' | Оценка '+fmt(x.score)+' | OI '+fmt(x.oiChange)+'% | Дельта '+fmt(x.delta)+' | Стакан '+fmt(x.imbalance*100)+'% | Аналоги вверх '+x.analogUp+'/'+x.analog+' | Номинал USDT '+fmt(size);$('rows').append(e)}if(!rows.length)$('rows').textContent='Нет свежих результатов по фильтру';$('journal').textContent=data.journal.slice(-50).reverse().map(x=>x.symbol+' '+x.side+' '+x.result).join('\n');$('errors').textContent=JSON.stringify(data.errors,null,2)}
async function load(){try{let r=await fetch('/api');if(!r.ok)throw Error(r.status);data=await r.json();render()}catch(e){$('status').textContent='Ошибка: '+e.message}}for(let x of ['q','mode','cap'])$(x).oninput=render;load();setInterval(load,10000)
</script></html>"""
class H(BaseHTTPRequestHandler):
 def do_HEAD(self):self.reply(False)
 def do_GET(self):self.reply(True)
 def reply(self,body):
  p=urlsplit(self.path).path
  if p=='/':d=HTML.encode();m='text/html; charset=utf-8'
  elif p=='/api':
   with lock:d=json.dumps(state,allow_nan=False).encode()
   m='application/json'
  elif p=='/health':d=b'ok';m='text/plain'
  else:self.send_error(404);return
  self.send_response(200);self.send_header('Content-Type',m);self.send_header('Content-Length',str(len(d)));self.send_header('Cache-Control','no-store');self.end_headers()
  if body:self.wfile.write(d)
if __name__=='__main__':
 threading.Thread(target=scan,daemon=True).start()
 ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','10000'))),H).serve_forever()
