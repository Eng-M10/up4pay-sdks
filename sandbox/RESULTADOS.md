# Up4Pay • testes de integração em sandbox

## Nova consulta da cobrança PHP às 13h37 de Maputo

Em 16/12/2026 a Up4Pay respondeu HTTP 200 à consulta da referência
`UP4791A8A72D8448355`. A cobrança continuava em `AMBIGUO`. O diagnóstico
da operadora indicava HTTP 400, `INS-23` e `ESTADO_DESCONHECIDO`, sem
referência da operadora nem data de confirmação. O campo `verificacao_manual`
estava activo. A última consulta indicada pela Up4Pay ocorreu às 13h35m19s
e a próxima estava prevista para as 13h43m18s. A causa inicial não foi
informada. O histórico SQLite do PHP continha um único envio e nenhum
evento de confirmação. Não foi iniciada outra cobrança.

16 de Dezembro de 2026 · Africa/Maputo · M-Pesa · SDKs 0.3.1

Os pacotes 0.3.0 autenticaram-se mas recusaram a resposta de listagem. A sandbox devolve um objecto com total e resultados. Os SDKs 0.3.1 extraem resultados e continuam a aceitar listas directas. O perfil OpenAPI passou a descrever ChargePage.

Os três pacotes corrigidos passaram na consulta de métodos, listagem de cobranças, listagem de casos por esclarecer e consulta individual. A API confirmou SANDBOX. A sessão enviou uma cobrança de 30,00 MZN por linguagem. Cada SDK reabriu a sua base SQLite cifrada e executou a reconciliação. O histórico de cada tentativa registou um único DISPATCHING.

| Hora local | SDK | Referência Up4Pay | Estado observado | Evento de confirmação |
|---|---|---|---|---|
| 13:21:35 | Python | UP4F7523D5E6443C563 | CONFIRMADO | Sim |
| 13:21:49 | Node.js | UP4A10234FE340D8204 | CONFIRMADO | Sim |
| 13:21:51 | PHP | UP4791A8A72D8448355 | AMBIGUO | Não |

Às 13h25 de Maputo, a consulta autenticada da cobrança PHP continuava com confirmada=false e pede_atencao=true. O provedor tinha indicado ESTADO_DESCONHECIDO. O pedido deve permanecer pendente. Não criar uma cobrança substituta nem entregar o serviço. Para acompanhar, configure UP4PAY_TOKEN da sandbox no servidor e execute `php consultar.php UP4791A8A72D8448355` nesta pasta com PHP e cURL. O comando é apenas de leitura e não altera a base do SDK.

As verificações usaram os pacotes locais 0.3.1 e a API HTTPS da sandbox. Nenhuma operação foi enviada à produção. Os testes não validam fundos reais, desempenho sob carga, reversões reais nem a entrega de serviços no LineUp. A reconciliação foi executada em lote pelos testes. Nenhum processo de monitorização permanece activo.
