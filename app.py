"""Expedição Francisco: isolated demo, sandbox and production."""
import os, json, sqlite3, secrets, hmac, hashlib, time, re, uuid, csv, io, tempfile
from urllib.parse import urlparse
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from contextlib import contextmanager
import base64, binascii, unicodedata
import qrcode
import qrcode.image.svg
import requests
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

ROOT=Path(__file__).parent
BASE=json.loads((ROOT/'catalogo.json').read_text())
VOLUME=os.getenv('RAILWAY_VOLUME_MOUNT_PATH','')
if os.getenv('RAILWAY_ENVIRONMENT_ID') and not VOLUME: raise RuntimeError('Anexe um volume persistente antes de iniciar o servidor Railway.')
DB=Path(os.getenv('EXP_DB', str((Path(VOLUME) if VOLUME else ROOT)/('expedicao-'+os.getenv('EXP_MODE','demo')+'.sqlite3'))))
MODE=os.getenv('EXP_MODE','demo')
PIX_KEY=os.getenv('EXP_PIX_KEY','').strip()
PIX_NAME=os.getenv('EXP_PIX_NAME','').strip()
PIX_CITY=os.getenv('EXP_PIX_CITY','Porto Alegre').strip()
PIX_ENABLED=bool(PIX_KEY and PIX_NAME) and MODE=='mp_live'
PASSWORD=os.getenv('EXP_ADMIN_PASSWORD','')
SECRET=os.getenv('EXP_SESSION_SECRET','')
URL=(os.getenv('EXP_PUBLIC_URL') or ('https://'+os.environ['RAILWAY_PUBLIC_DOMAIN'] if os.getenv('RAILWAY_PUBLIC_DOMAIN') else '')).rstrip('/')
TOKEN=os.getenv('MP_PROD_ACCESS_TOKEN' if MODE=='mp_live' else 'MP_TEST_ACCESS_TOKEN','')
WEBHOOK=os.getenv('MP_PROD_WEBHOOK_SECRET' if MODE=='mp_live' else 'MP_WEBHOOK_SECRET','')
if MODE not in ('demo','mp_test','mp_live'): raise RuntimeError('Modo inválido.')
if MODE=='mp_live' and (not TOKEN.startswith('APP_USR-') or not URL.startswith('https://') or not WEBHOOK or os.getenv('EXP_ENABLE_LIVE')!='yes' or TOKEN==os.getenv('MP_TEST_ACCESS_TOKEN')): raise RuntimeError('Produção exige credenciais próprias, HTTPS e EXP_ENABLE_LIVE=yes.')
if MODE=='mp_live' and os.getenv('EXP_DB') and not DB.name.startswith('expedicao-mp_live'): raise RuntimeError('Use um banco exclusivo de produção.')
if len(PASSWORD)<12 or len(SECRET)<32: raise RuntimeError('Configure EXP_ADMIN_PASSWORD (12+ caracteres) e EXP_SESSION_SECRET (32+).')
if MODE=='mp_test' and (not TOKEN.startswith(('TEST-','APP_USR-')) or not URL.startswith('https://') or not WEBHOOK): raise RuntimeError('Modo de teste exige credencial de teste, URL HTTPS e segredo de webhook.')
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.mount('/assets', StaticFiles(directory=ROOT/'assets'), name='assets')
RESOURCES={i['resource'] for i in BASE}
@contextmanager
def db():
    c=sqlite3.connect(DB,timeout=15);c.row_factory=sqlite3.Row
    try:
        c.execute('BEGIN IMMEDIATE');yield c;c.commit()
    except BaseException:c.rollback();raise
    finally:c.close()
DB.parent.mkdir(parents=True,exist_ok=True)
with db() as c:
    c.execute('CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO state VALUES(1,0,?)',(json.dumps({'edits':{},'messages':[],'posts':[]}),))
    c.execute('CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, status TEXT NOT NULL, amount INTEGER NOT NULL, payload TEXT NOT NULL, payment_id TEXT UNIQUE, created INTEGER NOT NULL, preference_id TEXT, message_sent INTEGER DEFAULT 0)')
    c.execute('CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, expires INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS message_limits(ip TEXT PRIMARY KEY,count INTEGER,expires INTEGER)')
    c.execute('CREATE TABLE IF NOT EXISTS attempts(ip TEXT PRIMARY KEY, count INTEGER, expires INTEGER)')

def fail(s,code=400):raise HTTPException(code,s)
def dump(o):return json.dumps(o,ensure_ascii=False)
def state(c):
    r=c.execute('SELECT revision,payload FROM state WHERE id=1').fetchone();return r['revision'],json.loads(r['payload'])
def write_state(c,rev,s):c.execute('UPDATE state SET revision=?,payload=? WHERE id=1',(rev+1,dump(s)));return rev+1
def catalog(s):
    edits=s['edits'];return {i['id']:{**i,**edits.get(str(i['id']),{})} for i in BASE}|{int(k):v for k,v in edits.items() if int(k) not in {i['id'] for i in BASE}}
def aggregate(c):
    q={};r={}
    for row in c.execute("SELECT payload FROM orders WHERE status='approved'"):
        d=json.loads(row[0]);
        for k,v in d['resources'].items():
            k={'conhecimento':'aprendizado','habilidades':'aprendizado','supervisoras':'cumplicidade'}.get(k,k);r[k]=r.get(k,0)+v
        for k,v in d['quotas'].items():q[k]=q.get(k,0)+v
    return q,r
def held(c):
    q={}
    for row in c.execute("SELECT payload FROM orders WHERE status IN ('approved','pending','creating')"):
        for k,v in json.loads(row[0])['quotas'].items():q[k]=q.get(k,0)+v
    return q

def csrf(req):
    if req.headers.get('x-expedicao')!='1':fail('Requisição inválida.',403)
    origin=req.headers.get('origin')
    if origin and origin.rstrip('/') not in {URL,str(req.base_url).rstrip('/')}:fail('Origem inválida.',403)
def hash_token(t):return hmac.new(SECRET.encode(),t.encode(),hashlib.sha256).hexdigest()
def auth(req,c):
    t=req.cookies.get('exp_admin','');r=c.execute('SELECT expires FROM sessions WHERE token_hash=?',(hash_token(t),)).fetchone()
    if not t or not r or r[0]<time.time():fail('Acesso administrativo necessário.',401)
def text(v,n,required=False):
    if not isinstance(v,str) or len(v)>n or (required and not v.strip()):fail('Texto inválido.')
    return v.strip()
def integer(v,lo,hi):
    if type(v)!=int or not lo<=v<=hi:fail('Quantidade inválida.')
    return v
def cents(v,lo=0,hi=10000000):
    try:
        if isinstance(v,bool):raise ValueError()
        a=Decimal(str(v))*100
        if not a.is_finite() or a!=a.to_integral_value() or not lo<=a<=hi:raise ValueError()
        return int(a)
    except (ValueError,InvalidOperation):fail('Valor inválido.')
def now():return datetime.now(timezone.utc).isoformat()
def mp(method,path,**kw):
    headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/json',**kw.pop('headers',{})}
    r=requests.request(method,'https://api.mercadopago.com'+path,headers=headers,timeout=15,**kw);r.raise_for_status();return r.json()
def test_order_id(v):
    return isinstance(v,str) and bool(re.fullmatch(r'ORDTST[A-Z0-9]{8,60}',v.upper()))
def valid_order_id(v):
    if MODE=='mp_test':return test_order_id(v)
    return MODE=='mp_live' and isinstance(v,str) and bool(re.fullmatch(r'ORD(?!TST)[A-Z0-9]{8,60}',v.upper()))
def decimal_amount(n):return f'{Decimal(n)/100:.2f}'
def pix_field(tag,value):
    raw=value.encode('ascii')
    if len(raw)>99:raise ValueError('Campo Pix muito longo')
    return f'{tag}{len(raw):02d}{value}'
def pix_label(value,limit):
    normalized=unicodedata.normalize('NFKD',value).encode('ascii','ignore').decode().upper()
    return re.sub(r' +',' ',re.sub(r'[^A-Z0-9 ]',' ',normalized)).strip()[:limit].rstrip()
def pix_txid(oid):
    return 'EF'+hashlib.sha256(oid.encode()).hexdigest()[:23].upper()
def pix_details(oid,amount):
    # Static BR Code, generated from the server-calculated amount, never a browser amount.
    details={'key':PIX_KEY,'name':PIX_NAME}
    try:
        key=PIX_KEY
        if not key.isascii() or not 1<=len(key)<=77 or any(ch.isspace() or ord(ch)<33 or ord(ch)>126 for ch in key):raise ValueError('Chave incompatível')
        name=pix_label(PIX_NAME,25);city=pix_label(PIX_CITY,15)
        if not name or not city:raise ValueError('Nome ou cidade inválidos')
        txid=pix_txid(oid)
        payload=''.join([pix_field('00','01'),pix_field('26',pix_field('00','br.gov.bcb.pix')+pix_field('01',key)),pix_field('52','0000'),pix_field('53','986'),pix_field('54',decimal_amount(amount)),pix_field('58','BR'),pix_field('59',name),pix_field('60',city),pix_field('62',pix_field('05',txid))])+'6304'
        payload+=f'{binascii.crc_hqx(payload.encode("ascii"),0xffff):04X}'
        qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=6,border=4,image_factory=qrcode.image.svg.SvgPathFillImage)
        qr.add_data(payload);qr.make(fit=True)
        svg=qr.make_image().to_string()
        details.update({'payload':payload,'qr':'data:image/svg+xml;base64,'+base64.b64encode(svg).decode('ascii'),'txid':txid})
    except (ValueError,UnicodeError):
        # Existing key-only method remains usable if configuration cannot be encoded.
        pass
    return details

def public_order(row):
    d=json.loads(row['payload']);return {'id':row['id'],'status':row['status'],'receipt':{'amount':row['amount']/100,'name':d['name'],'method':d.get('actual_method') or ('Não informado' if MODE!='demo' else d['method']),'resources':d['resources'],'gifts':d['gifts']} if row['status']=='approved' else None}

@app.middleware('http')
async def headers(req,call_next):
    if int(req.headers.get('content-length','0') or 0)>25_000_000:return JSONResponse({'detail':'Arquivo muito grande.'},413)
    r=await call_next(req);r.headers['Cache-Control']='public, max-age=31536000, immutable' if req.url.path.startswith('/assets/') and r.status_code==200 else 'no-store';r.headers['X-Content-Type-Options']='nosniff';r.headers['Referrer-Policy']='no-referrer';r.headers['X-Frame-Options']='DENY';return r
@app.get('/health')
def health():return {'ok':True}
@app.get('/')
def index():return FileResponse(ROOT/'index.html')
@app.get('/api/public')
def public():
    with db() as c:
        _,s=state(c);q,r=aggregate(c)
        return {'mode':MODE,'pix':{'key':PIX_KEY,'name':PIX_NAME} if PIX_ENABLED else None,'edits':s['edits'],'messages':[m for m in s['messages'] if m.get('consent') and m.get('state')=='approved'],'posts':[p for p in s['posts'] if p.get('published')],'completed':q,'mission':r}
@app.post('/api/admin/login')
def login(req:Request,data:dict):
    csrf(req);ip=req.client.host if req.client else 'unknown';t=secrets.token_urlsafe(32);ts=int(time.time());valid=False;blocked=False
    with db() as c:
        a=c.execute('SELECT count,expires FROM attempts WHERE ip=?',(ip,)).fetchone();n=a[0] if a and a[1]>ts else 0
        if n>=8:blocked=True
        elif hmac.compare_digest(str(data.get('password','')).encode(),PASSWORD.encode()):
            valid=True;c.execute('DELETE FROM attempts WHERE ip=?',(ip,));c.execute('INSERT INTO sessions VALUES(?,?)',(hash_token(t),ts+8*3600))
        else:c.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?)',(ip,n+1,ts+900))
    if blocked:fail('Muitas tentativas. Tente mais tarde.',429)
    if not valid:fail('Senha incorreta.',401)
    r=JSONResponse({'ok':True});r.set_cookie('exp_admin',t,httponly=True,samesite='strict',secure=URL.startswith('https://'),max_age=8*3600);return r
@app.post('/api/admin/logout')
def logout(req:Request):
    csrf(req)
    with db() as c:c.execute('DELETE FROM sessions WHERE token_hash=?',(hash_token(req.cookies.get('exp_admin','')),))
    r=JSONResponse({'ok':True});r.delete_cookie('exp_admin');return r
@app.get('/api/admin/state')
def admin(req:Request):
    with db() as c:
        auth(req,c);rev,s=state(c);return {'revision':rev,**s}
@app.put('/api/admin/state')
def save(req:Request,data:dict):
    csrf(req)
    with db() as c:
        auth(req,c);rev,s=state(c)
        if data.get('revision')!=rev:fail('Os dados mudaram em outro dispositivo. Reabra a administração.',409)
        edits=data.get('edits');msgs=data.get('messages');posts=data.get('posts')
        if not isinstance(edits,dict) or len(edits)>500 or not isinstance(msgs,list) or not isinstance(posts,list):fail('Dados inválidos.')
        q=held(c);verified={}
        for k,i in edits.items():
            if not re.fullmatch(r'[1-9][0-9]{0,5}',k) or not isinstance(i,dict) or i.get('id')!=int(k):fail('Ficha inválida.')
            x={f:text(i.get(f,''),n,f in ('title','cat','desc')) for f,n in [('title',150),('name',120),('cat',80),('desc',1000),('skill',120),('bonus',150),('art',40)]};x.update(id=int(k),price=cents(i.get('price'),1)/100,points=integer(i.get('points'),0,100000),quotaCount=1)
            x['quota']=False;x['archived']=bool(i.get('archived',False))
            for f,allowed in [('kind',{'real','symbol'}),('phase',{'I','II','III','IV'}),('resource',RESOURCES)]:
                if i.get(f) not in allowed:fail('Ficha inválida.')
                x[f]=i[f]
            if q.get(k,0) and (not x['quota'] or x['quotaCount']<q[k]):fail('Cotas já registradas ou reservadas.')
            photo=i.get('photo','');
            if photo and (not isinstance(photo,str) or len(photo)>700000 or not re.fullmatch(r'data:image/(webp|jpeg|png);base64,[A-Za-z0-9+/=]+',photo)):fail('Foto inválida.')
            x['photo']=photo;verified[k]=x
        old={m['id']:m for m in s['messages']};new=[];seen=set()
        for m in msgs:
            if not isinstance(m,dict) or m.get('id') not in old or m['id'] in seen:fail('Recado inválido.')
            seen.add(m['id']);x=dict(old[m['id']]);x['state']=m.get('state') if x['consent'] and m.get('state') in ('pending','approved','hidden') else 'pending';new.append(x)
        pp=[]
        for p in posts:
            pp.append({'id':integer(p.get('id'),1,10**16),'title':text(p.get('title'),100,True),'text':text(p.get('text'),5000,True),'date':text(p.get('date'),40),'published':bool(p.get('published'))})
        return {'revision':write_state(c,rev,{'edits':verified,'messages':new,'posts':pp})}
@app.post('/api/orders')
def create_order(req:Request,data:dict):
    csrf(req);cart=data.get('cart');free=cents(data.get('free',0));name=text(data.get('name',''),80);method=text(data.get('method',''),20)
    if not isinstance(cart,dict) or len(cart)>150:fail('Mochila inválida.')
    direct=method=='Pix direto'
    if direct and not PIX_ENABLED:fail('Pix direto ainda não está disponível.',409)
    if MODE!='demo' and not direct and method!='Cartão':fail('Escolha cartão de crédito ou Pix direto.')
    oid=secrets.token_urlsafe(24);amount=free;resources={};quotas={};gifts=[];lines=[]
    with db() as c:
        _,s=state(c);cat=catalog(s);reserved=held(c)
        for key,v in cart.items():
            if not key.isdigit():fail('Item inválido.')
            n=integer(v,1,100);i=cat.get(int(key))
            if not i or i.get('archived'):fail('Presente indisponível.',409)
            if i.get('quota'):
                if n+reserved.get(key,0)>i['quotaCount']:fail('Cotas insuficientes. Atualize o catálogo.',409)
                quotas[key]=n
            amount+=cents(i['price'],1)*n;resources[i['resource']]=resources.get(i['resource'],0)+i['points']*n;gifts.append(i['title']);lines.append({'id':key,'title':i['title'],'quantity':n,'currency_id':'BRL','unit_price':i['price']})
        if not 100<=amount<=1000000:fail('Contribuição deve estar entre R$ 1 e R$ 10.000.')
        if free:lines.append({'title':'Apoio livre','quantity':1,'currency_id':'BRL','unit_price':free/100})
        d={'name':name,'method':method,'resources':resources,'quotas':quotas,'gifts':gifts,'lines':lines}
        if direct:d['pix_txid']=pix_txid(oid)
        c.execute('INSERT INTO orders(id,status,amount,payload,created) VALUES(?,?,?,?,?)',(oid,'approved' if MODE=='demo' else 'pix_pending' if direct else 'creating',amount,dump(d),int(time.time())))
        row=c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
    if MODE=='demo':return public_order(row)
    if direct:return {'id':oid,'status':'pix_pending','amount':amount/100,'pix':pix_details(oid,amount)}
    try:
        back=URL+'/?pedido='+oid
        payload={'type':'online','processing_mode':'manual','total_amount':decimal_amount(amount),'external_reference':oid,'items':[{'title':i['title'],'quantity':i['quantity'],'unit_price':decimal_amount(cents(i['unit_price']))} for i in lines],'config':{'online':{'success_url':back,'pending_url':back,'failure_url':back,'auto_return':'all'}}}
        methods=mp('GET','/v1/payment_methods')
        if not isinstance(methods,list) or not any(m.get('payment_type_id')=='credit_card' for m in methods):raise ValueError('Cartão indisponível')
        excluded={m['payment_type_id'] for m in methods if m.get('payment_type_id') and m['payment_type_id']!='credit_card'}
        excluded={('wallet' if t=='digital_wallet' else t) for t in excluded}
        payload['config']['payment_method']={'not_allowed_types':sorted(excluded | {'bank_transfer','ticket','account_money','wallet'})}
        order=mp('POST','/v1/orders',headers={'X-Idempotency-Key':str(uuid.uuid4())},json=payload)
        link=order.get('checkout_url','');pid=order.get('id');u=urlparse(link)
        if not valid_order_id(pid) or u.scheme!='https' or u.hostname not in ('mercadopago.com.br','www.mercadopago.com.br') or order.get('external_reference')!=oid or order.get('currency')!='BRL' or cents(order.get('total_amount'))!=amount:raise ValueError('Order inválida')
        with db() as c:c.execute("UPDATE orders SET status='pending',preference_id=? WHERE id=? AND status='creating'",(pid,oid))
        return {'id':oid,'status':'pending','checkout_url':link}
    except Exception:
        with db() as c:c.execute("UPDATE orders SET status='failed' WHERE id=? AND status='creating'",(oid,))
        fail('Não foi possível iniciar o checkout. Confira as credenciais e os registros do Mercado Pago.',502)

def reconcile(order):
    oid=order.get('external_reference');pid=order.get('id')
    if not isinstance(oid,str) or not valid_order_id(pid) or order.get('currency')!='BRL' or order.get('type')!='online':return
    with db() as c:
        row=c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
        if not row or row['preference_id']!=pid or cents(order.get('total_amount'))!=row['amount']:return
        status=order.get('status');detail=order.get('status_detail')
        if status=='processed' and detail=='accredited' and cents(order.get('total_paid_amount'))==row['amount']:
            d=json.loads(row['payload']); methods=sorted({str(p.get('payment_method',{}).get('id') or p.get('payment_method',{}).get('type') or '') for p in order.get('transactions',{}).get('payments',[]) if isinstance(p,dict) and isinstance(p.get('payment_method',{}),dict)}- {''});d['actual_method']=', '.join(methods)
            c.execute("UPDATE orders SET status='approved',payment_id=?,payload=? WHERE id=? AND status!='reversed'",(pid,dump(d),oid))
        elif status=='refunded' or detail=='partially_refunded':
            c.execute("UPDATE orders SET status='reversed' WHERE id=?",(oid,))
        elif status in ('failed','canceled','expired'):
            c.execute("UPDATE orders SET status='failed' WHERE id=? AND status IN ('pending','creating')",(oid,))
@app.get('/api/orders/{oid}')
def get_order(oid:str):
    with db() as c:row=c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
    if not row:fail('Contribuição não encontrada.',404)
    if MODE in ('mp_test','mp_live') and row['status'] in ('creating','pending') and valid_order_id(row['preference_id']):
        try:reconcile(mp('GET','/v1/orders/'+row['preference_id']))
        except Exception:pass
    with db() as c:return public_order(c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone())
@app.post('/api/mp/webhook')
def webhook(req:Request):
    if MODE not in ('mp_test','mp_live'):fail('Desativado.',404)
    pid=req.query_params.get('data.id','');rid=req.headers.get('x-request-id','');sig=dict(x.strip().split('=',1) for x in req.headers.get('x-signature','').split(',') if '=' in x);ts=sig.get('ts','');v=sig.get('v1','')
    if not valid_order_id(pid) or not rid or not ts.isdigit():fail('Notificação inválida.',403)
    expected=hmac.new(WEBHOOK.encode(),f'id:{pid.lower()};request-id:{rid};ts:{ts};'.encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,v):fail('Assinatura inválida.',403)
    with db() as c:known=c.execute('SELECT 1 FROM orders WHERE preference_id=?',(pid.upper(),)).fetchone()
    if not known:
        try:
            remote=mp('GET','/v1/orders/'+pid.upper())
            with db() as c: pending=c.execute("SELECT 1 FROM orders WHERE id=? AND status='creating'",(remote.get('external_reference'),)).fetchone()
            if pending:fail('Order ainda sendo registrada.',503)
        except HTTPException:raise
        except Exception:fail('Consulta indisponível.',503)
        return {'ok':True}
    try:reconcile(mp('GET','/v1/orders/'+pid.upper()))
    except Exception:fail('Consulta indisponível.',503)
    return {'ok':True}
@app.post('/api/orders/{oid}/message')
def message(oid:str,req:Request,data:dict):
    csrf(req);name=text(data.get('name',''),80);msg=text(data.get('text'),500,True);consent=data.get('consent') is True
    with db() as c:
        row=c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
        if not row or row['status']!='approved' or row['message_sent']:fail('Recado indisponível ou já registrado.',409)
        rev,s=state(c);s['messages'].insert(0,{'id':secrets.randbelow(10**14)+1,'name':name,'text':msg,'consent':consent,'state':'pending','date':now(),'gifts':json.loads(row['payload'])['gifts']});write_state(c,rev,s);c.execute('UPDATE orders SET message_sent=1 WHERE id=?',(oid,))
    return {'ok':True}



@app.post('/api/messages')
def public_message(req:Request,data:dict):
    csrf(req);name=text(data.get('name',''),80);msg=text(data.get('text'),500,True);consent=data.get('consent') is True
    if data.get('website'):fail('Requisição inválida.')
    ip=req.client.host if req.client else 'unknown';ts=int(time.time())
    with db() as c:
        c.execute('DELETE FROM message_limits WHERE expires<=?',(ts,))
        a=c.execute('SELECT count,expires FROM message_limits WHERE ip=?',(ip,)).fetchone()
        if a and a[0]>=20:fail('Muitos recados. Tente mais tarde.',429)
        c.execute('INSERT OR REPLACE INTO message_limits VALUES(?,?,?)',(ip,(a[0]+1) if a else 1,a[1] if a else ts+600))
        rev,s=state(c);s['messages'].insert(0,{'id':secrets.randbelow(10**14)+1,'name':name,'text':msg,'consent':consent,'state':'pending','date':now(),'gifts':[]});write_state(c,rev,s)
    return {'ok':True}

@app.get('/api/admin/pix')
def admin_pix(req:Request):
    with db() as c:
        auth(req,c);rows=c.execute("SELECT * FROM orders WHERE status='pix_pending' OR payment_id LIKE 'pix:%' ORDER BY created DESC").fetchall()
        return [{'id':r['id'],'status':r['status'],'amount':r['amount']/100,'name':json.loads(r['payload']).get('name',''),'gifts':json.loads(r['payload']).get('gifts',[]),'txid':json.loads(r['payload']).get('pix_txid',''),'created':datetime.fromtimestamp(r['created'],timezone.utc).isoformat()} for r in rows]

@app.post('/api/admin/pix/{oid}')
def confirm_pix(oid:str,req:Request,data:dict):
    csrf(req)
    with db() as c:
        auth(req,c);r=c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
        if not r or r['status']!='pix_pending':fail('Registro indisponível ou já confirmado.',409)
        if data.get('action')=='cancel':
            c.execute("UPDATE orders SET status='failed' WHERE id=?",(oid,));return {'ok':True}
        if data.get('action')!='approve':fail('Ação inválida.')
        # The parent verifies the actual bank receipt. A bank E2E reference is optional.
        # If omitted, a unique internal reference makes this order idempotent, not the
        # underlying bank transfer. Never reuse one transfer to approve two different orders.
        ref=text(data.get('reference') or '',100)
        if ref and not re.fullmatch(r'[A-Za-z0-9-]{8,100}',ref):fail('Identificador da transação inválido.')
        if cents(data.get('amount'))!=r['amount']:fail('O valor recebido precisa corresponder ao registro.')
        pid='pix:'+ref.upper() if ref else 'pix:manual:'+oid
        if c.execute('SELECT 1 FROM orders WHERE payment_id=?',(pid,)).fetchone():fail('Pix já contabilizado.',409)
        d=json.loads(r['payload']);d['actual_method']='Pix direto';d['confirmed_at']=now();d['confirmation_method']='bank_reference' if ref else 'manual_order'
        c.execute("UPDATE orders SET status='approved',payment_id=?,payload=? WHERE id=?",(pid,dump(d),oid))
    return {'ok':True}

@app.get('/api/admin/backup')
def download_backup(req:Request):
    with db() as c:auth(req,c)
    fd,path=tempfile.mkstemp(prefix='expedicao-',suffix='.sqlite3');os.close(fd)
    try:
        src=sqlite3.connect(DB,timeout=15);dst=sqlite3.connect(path)
        try:
            src.backup(dst)
            # Session tokens and login throttling are transient, not campaign records.
            dst.execute('DELETE FROM sessions');dst.execute('DELETE FROM attempts');dst.execute('DELETE FROM message_limits')
            dst.execute('CREATE TABLE IF NOT EXISTS backup_metadata (mode TEXT NOT NULL, created TEXT NOT NULL, version INTEGER NOT NULL)')
            dst.execute('DELETE FROM backup_metadata');dst.execute('INSERT INTO backup_metadata VALUES(?,?,?)',(MODE,now(),23));dst.commit()
            dst.execute('VACUUM')
            if dst.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Backup inválido')
        finally:src.close();dst.close()
        return FileResponse(path,media_type='application/octet-stream',filename=f'expedicao-{MODE}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.sqlite3',background=BackgroundTask(os.unlink,path))
    except BaseException:
        Path(path).unlink(missing_ok=True);raise

def csv_safe(v):
    s=str(v if v is not None else '')
    return "'"+s if s.lstrip().startswith(('=','+','-','@')) or s.startswith(('\t','\r','\n')) else s

@app.get('/api/admin/contributions.csv')
def export_contributions(req:Request):
    with db() as c:
        auth(req,c);rows=c.execute('SELECT * FROM orders ORDER BY created,id').fetchall()
    f=io.StringIO();w=csv.writer(f,delimiter=';',lineterminator='\r\n')
    w.writerow(['ambiente','criado_utc','referencia','order_mp','status','valor_original_brl','nome','presentes','meio_confirmado','recado_enviado'])
    for r in rows:
        d=json.loads(r['payload']);w.writerow([csv_safe(v) for v in (MODE,datetime.fromtimestamp(r['created'],timezone.utc).isoformat(),r['id'],r['preference_id'] or r['payment_id'],r['status'],decimal_amount(r['amount']).replace('.',','),d.get('name',''),', '.join(d.get('gifts',[])),d.get('actual_method','') or ('Pix direto (não confirmado)' if d.get('method')=='Pix direto' else ''),r['message_sent'])])
    return Response('\ufeff'+f.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="contribuicoes-{MODE}.csv"'})
