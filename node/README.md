# Up4Pay node 0.3.3

Node.js 22.13+ com node:sqlite. Instale o .tgz com npm. Execute `npm test` na pasta de origem.

O cliente HTTP expõe listMethods, listCharges, listUnresolvedCharges, getCharge, createCharge. Use Payments para guardar e reconciliar as cobranças. O exemplo envia uma cobrança quando executado. Use apenas dados de teste autorizados.

Defina UP4PAY_STORAGE_KEY conforme a secção de operação. Defina UP4PAY_TOKEN no servidor, UP4PAY_BASE_URL como https://up4pay-test.updigital.co.mz/api/v1 para sandbox, UP4PAY_DB como caminho absoluto para um ficheiro SQLite persistente e UP4PAY_SCOPE como identificador estável e exclusivo da aplicação, ambiente e comerciante.

```js
import { Up4Pay } from '@up4pay/node';
import { Payments } from '@up4pay/node/payments';

const env = process.env;
const api = new Up4Pay(env.UP4PAY_TOKEN, env.UP4PAY_BASE_URL);
const payments = new Payments(api, env.UP4PAY_DB, env.UP4PAY_SCOPE);
try {
  const row = await payments.createCharge({
    msisdn: '840000001', valor: '500.00',
    referencia: 'pedido-42', idempotency_key: 'loja-42-1'
  });
  console.log(row.status);
} finally {
  await payments.close();
}
```

## Execução

Instale as dependências opcionais pg ou mysql2 se utilizar bases de servidor. Execute `node worker.js` na pasta de origem ou `npx --no-install up4pay-reconcile` após instalação. Aguarde com `await` todas as operações, incluindo `find(key)`, `history(key)`, `nextEvent()`, `ack(id)`, `redactPhone(key, before)`, `refresh(key, ref)` e `close()`.

Mantenha o processo supervisionado com o mesmo ambiente da aplicação. Em alternativa agende reconcile() periodicamente.

## Operação da versão 0.3.3

A referência comercial é obrigatória na camada Payments. Atribua uma referência única por encomenda e uma chave estável por tentativa autorizada. A mesma chave com o mesmo pedido recupera o registo. Uma nova chave não pode cobrar uma encomenda pendente ou confirmada. Nunca altere o âmbito ou a base para repetir um pedido.

Use UP4PAY_STORAGE_KEY com 32 bytes aleatórios em 64 caracteres hexadecimais. Guarde-a num gestor de segredos fora da base. Faça uma cópia de recuperação protegida. Todos os processos da integração usam a mesma chave e UP4PAY_SCOPE. A configuração inclui a URL e o identificador público da conta. Rode o segredo após os dois pontos mantendo o identificador e reinicie os processos. Apenas o domínio oficial de teste é classificado como SANDBOX. Os outros servidores são tratados como PRODUCAO.

O endereço UP4PAY_DB pode ser um caminho SQLite absoluto ou um URI postgresql:// ou mysql:// com utilizador, senha codificada, host, porta e base. Configure o certificado de confiança para servidores remotos. Para MySQL remoto use UP4PAY_DB_CA. Para PostgreSQL remoto use a raiz de confiança do driver ou UP4PAY_DB_CA em Node. Use SQLite apenas localmente e bases de servidor para várias máquinas. Evite misturar linguagens no mesmo âmbito, pois a serialização dos dados para comparar repetições pode variar.

A base 0.2.0 precisa de migração offline para outra base antes do arranque. Não comece com uma base vazia se já existem pagamentos. Consulte o guia de migração da distribuição completa.

### Confirmação e eventos

As respostas contraditórias e a indicação explícita verificacao_manual geram MANUAL_REVIEW imediato, sem evento de sucesso. Uma confirmação anterior fica no histórico. Exija phase=CONFIRMED e status=confirmed no evento e no registo actual antes de entregar. A fila assinala revisão com status=pending. Depois de investigar, use refresh para consultar a referência sem repetir o POST.

Para pendências, proxima_consulta_em tem prioridade quando indica uma data futura com fuso horário. Sem data válida, o intervalo começa em 30 segundos e aumenta até uma hora. O processo deve correr continuamente. Após 20 consultas pendentes ou sem referência, exige revisão manual.

UP4PAY_REVERSAL_WINDOW_SECONDS define quantos segundos acompanhar reversões desde a primeira confirmação local. A omissão é 86400 (24 horas). Zero desactiva o acompanhamento para novas confirmações. O processo verifica de hora a hora e no fim da janela, respeitando a data mínima indicada pelo provedor. Uma reversão posterior à janela requer refresh. As cobranças já confirmadas na 0.3.1 não são reagendadas automaticamente. Para iniciar o acompanhamento de uma operação antiga, consulte-a com refresh.

A fila de eventos tem entrega pelo menos uma vez. Obtenha o próximo evento e verifique a situação actual com find. Numa transacção da aplicação, grave event.id numa coluna única e aplique a entrega uma única vez por encomenda apenas se continuar confirmed. Trate reversed e MANUAL_REVIEW separadamente. Depois do commit chame ack com o identificador do evento. Se outro consumidor já o confirmou, ack devolve falso. Não registe objectos de pagamento, credenciais ou dados pessoais completos.

A função de remoção de telefone aceita a chave e uma data limite de criação em segundos Unix. Só actua sobre cobranças failed ou reversed. A aplicação define a política de retenção e trata as cópias de segurança.

## Licença

A [licença proprietária da Up4Pay](LICENSE) permite integrar o SDK gratuitamente em aplicações próprias ou de clientes, incluindo aplicações comerciais. Ao entregar o SDK com a aplicação, inclua o ficheiro LICENSE, mantenha os avisos de autoria e identifique as alterações. A redistribuição independente exige autorização escrita da Up4Pay. As tarifas dos serviços continuam a aplicar-se.
