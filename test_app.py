import os,tempfile,unittest
from pathlib import Path
T=tempfile.TemporaryDirectory();os.environ.update(EXP_DB=str(Path(T.name)/'test.db'),EXP_ADMIN_PASSWORD='senha-de-teste-nao-publicar',EXP_SESSION_SECRET='x'*64,EXP_MODE='demo',EXP_PUBLIC_URL='')
from fastapi.testclient import TestClient
from app import app,BASE
class Test(unittest.TestCase):
 def test_flow(self):
  guest=TestClient(app);admin=TestClient(app);h={'X-Expedicao':'1'}
  self.assertEqual(guest.get('/').status_code,200)
  self.assertEqual(guest.get('/api/admin/state').status_code,401)
  self.assertEqual(guest.post('/api/orders',json={'cart':{},'free':1}).status_code,403)
  self.assertEqual(len(BASE),80);self.assertFalse(any(x.get('quota') for x in BASE))
  i=BASE[0];id=str(i['id'])
  self.assertEqual(guest.post('/api/orders',headers=h,json={'cart':{'999999':1},'free':0}).status_code,409)
  o=guest.post('/api/orders',headers=h,json={'cart':{id:1},'free':5,'name':'Teste','method':'Pix','amount':0.01}).json();self.assertEqual(o['status'],'approved');self.assertEqual(o['receipt']['amount'],i['price']+5)
  self.assertEqual(TestClient(app).get('/api/public').json()['mission'][i['resource']],i['points'])
  self.assertEqual(guest.get('/api/orders/'+o['id']).json()['receipt']['resources'][i['resource']],i['points'])
  self.assertEqual(guest.post('/api/orders/'+o['id']+'/message',headers=h,json={'name':'Visitante','text':'Mensagem privada','consent':False}).status_code,200)
  self.assertEqual(guest.post('/api/orders/'+o['id']+'/message',headers=h,json={'name':'Visitante','text':'Duplicada','consent':True}).status_code,409)
  self.assertEqual(guest.get('/api/public').json()['messages'],[])
  self.assertEqual(admin.post('/api/admin/login',headers=h,json={'password':os.environ['EXP_ADMIN_PASSWORD']}).status_code,200)
  s=admin.get('/api/admin/state').json();self.assertEqual(len(s['messages']),1);s['messages'][0]['state']='approved'
  x=next(x for x in BASE if not x.get('quota'));s['edits'][str(x['id'])]={**x,'price':12.34};s['posts']=[{'id':1,'title':'Registro','text':'Aventura','date':'2026-12-14','published':True}]
  result=admin.put('/api/admin/state',headers=h,json=s);self.assertEqual(result.status_code,200,result.text)
  p=guest.get('/api/public').json();self.assertEqual(p['messages'],[]);self.assertEqual(p['edits'][str(x['id'])]['price'],12.34);self.assertEqual(len(p['posts']),1)
  self.assertEqual(admin.put('/api/admin/state',headers=h,json=s).status_code,409)
  o2=guest.post('/api/orders',headers=h,json={'cart':{str(x['id']):2},'free':0,'method':'Pix'}).json();self.assertEqual(o2['receipt']['amount'],24.68)
  guest.post('/api/orders/'+o2['id']+'/message',headers=h,json={'name':'Teste','text':'Recado público','consent':True})
  s=admin.get('/api/admin/state').json();s['messages'][0]['state']='approved';self.assertEqual(admin.put('/api/admin/state',headers=h,json=s).status_code,200)
  self.assertEqual(len(guest.get('/api/public').json()['messages']),1)
  self.assertEqual(admin.post('/api/admin/logout',headers=h,json={}).status_code,200);self.assertEqual(admin.get('/api/admin/state').status_code,401)
if __name__=='__main__':unittest.main()
