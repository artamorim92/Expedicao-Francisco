# Expedição Francisco • versão 17 conectada

Esta é uma versão de **homologação**, não uma publicação final. O HTML mantém o visual e o catálogo revisado de 80 presentes em quatro setores concretos e duas listas simbólicas. O servidor Python/FastAPI guarda os dados em SQLite e é a autoridade para preços, recursos, pedidos e cotas. Não há modo de pagamento de produção habilitado. Não compartilhe este ambiente com convidados reais.

## 1. Rodar no computador

Instale Python 3.11+ e abra um terminal nesta pasta. Crie um ambiente virtual (opcional, recomendado):

```
python -m venv .venv
```

Ative-o com `.venv\Scripts\activate` no Windows ou `source .venv/bin/activate` no Linux/macOS. Instale:

```
python -m pip install -r requirements.txt
```

Defina as variáveis de ambiente. No Windows PowerShell:

```
$env:EXP_MODE = 'demo'
$env:EXP_ADMIN_PASSWORD = Read-Host 'Crie uma senha (12+ caracteres)'
$env:EXP_SESSION_SECRET = python -c 'import secrets; print(secrets.token_hex(32))'
```

No Linux/macOS:

```
export EXP_MODE=demo
read -rs -p 'Crie uma senha (12+ caracteres): ' EXP_ADMIN_PASSWORD; echo
export EXP_ADMIN_PASSWORD
export EXP_SESSION_SECRET=$(python -c 'import secrets; print(secrets.token_hex(32))')
```

Inicie o servidor:

```
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Abra http://127.0.0.1:8000 no navegador. **Não abra index.html diretamente.** Na área Administração da expedição, no rodapé, entre com a senha definida. Simule contribuições, teste recados com e sem autorização, aprove um recado, edite preços e publique um registro. Reabra o site para verificar os dados. O modo demo não usa Mercado Pago; todos os pagamentos são fictícios e o progresso é persistido como teste.

## 2. O que está pronto no ambiente de homologação

- Catálogo editável; imagens personalizadas; publicação do Caderno de Campo.
- Login administrativo por senha de ambiente, sessão HTTP-only, encerramento de sessão e limite de tentativas.
- Banco SQLite persistente; revisão otimista evita sobrescrever alterações feitas por outra sessão.
- Recados privados por padrão; somente autorizados e aprovados aparecem publicamente.
- Pedidos com preços e atributos calculados no servidor, valores em centavos.
- Progresso agregado a partir de pedidos aprovados no ambiente respectivo. Nenhum dado de cartão é coletado pelo site.
- Esqueleto do Checkout Pro de teste: cria preferência, retorna sandbox_init_point, associa external_reference, consulta pagamentos e verifica assinatura HMAC de webhook, valor, moeda e modo de teste antes de contabilizar. Não foi validado com a API real. A documentação do provedor pode mudar.

## 3. Próxima ação externa: Mercado Pago

Na conta que receberá as contribuições, acesse https://www.mercadopago.com.br/developers/panel/app e crie uma aplicação Checkout Pro. Obtenha as credenciais de teste e configure notificações de pagamentos (webhooks). Não envie senhas, tokens nem chaves secretas em conversas. A configuração depende de uma URL HTTPS de homologação.

Variáveis para homologação:

- `EXP_MODE=mp_test`
- `EXP_PUBLIC_URL=https://SEU-ENDERECO-DE-TESTE` (sem barra no fim)
- `MP_TEST_ACCESS_TOKEN` (token de teste, começando por TEST-; se a conta usar outro formato, será necessário revisar a configuração com a documentação e a conta)
- `MP_WEBHOOK_SECRET` (chave secreta da notificação)
- `EXP_ADMIN_PASSWORD`, `EXP_SESSION_SECRET` (segredos exclusivos deste ambiente)
- `EXP_DB` (caminho para o banco de homologação num disco persistente; use um banco distinto do demo)

Webhook: `https://SEU-ENDERECO-DE-TESTE/api/mp/webhook`. Habilite eventos de pagamento. Teste usando somente contas e cartões de teste. Não há suporte a token de produção nesta versão.

Referências oficiais:
- https://www.mercadopago.com.br/developers/pt/reference/online-payments/checkout-pro-preferences/create-preference/post
- https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-preferences/payment-notifications
- https://www.mercadopago.com.br/developers/pt/reference/online-payments/checkout-pro-preferences/get-payment/get

## 4. Hospedagem e pré-lançamento

Sugestão técnica: serviço de hospedagem Python com HTTPS e volume persistente para SQLite, uma única instância inicialmente. Não use hospedagem estática para este pacote. Custos e provedor ainda não definidos. Antes de liberar aos convidados: confirmar taxas/recebimento na conta; validar Pix e cartão em sandbox; testar pagamentos pendentes, repetidos, recusados e estornos; conciliação e revisão de pedidos; reforçar proteção contra abuso e revisar segurança/privacidade; implementar backups automatizados e restauração testada; criar ambiente de produção separado com banco limpo; remover avisos demo somente depois dos testes; validar fotos, preços e conteúdo. As reservas de checkout de teste abandonado continuam bloqueadas por segurança; ainda não existe ferramenta administrativa de cancelamento/expiração. Não há painel financeiro completo, política de privacidade definitiva, nem monitoramento. A configuração atual não constitui auditoria de segurança.

Para backup completo, pare o servidor e copie o arquivo SQLite para um local protegido. A exportação administrativa do navegador não contém todos os pedidos. Não publique o banco nem arquivos de segredos. O app serve o HTML, os arquivos públicos da pasta assets/ e as rotas definidas, não o diretório de trabalho.

## 5. Testes automatizados

`python -m unittest test_app.py` (requer `httpx`; instale `python -m pip install httpx` se necessário). Os testes usam um banco temporário e credenciais fictícias. Cobrem fluxo de pedido de demonstração, preço calculado pelo servidor, persistência compartilhada, autenticação, recado privado, aprovação, conflito de revisão e logout. Não são testes de integração com Mercado Pago.


## V20
80 presentes, sem cotas. Quatro capas felinas personalizadas e duas capas simbólicas lado a lado, com listas alternadas em largura total. Use banco novo para evitar reintroduzir presentes removidos. A prévia HTML separada funciona sem servidor. O modo conectado é somente de testes; não divulgar aos convidados antes de configurar e homologar pagamentos reais.


## Atualização do site já hospedado
Substitua os arquivos do repositório pelos deste pacote e envie também a pasta assets/ completa. Mantenha o volume /data e as variáveis do Railway. O modo demo não cobra pagamentos. Confira o catálogo, o login administrativo e a atualização dos dados entre dois navegadores antes de ativar o checkout de teste.
