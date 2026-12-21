# SDKs Up4Pay 0.3.3

[Python](python/README.md) · [Node.js](node/README.md) · [PHP](php/README.md) · [Perfil OpenAPI](openapi.yaml)

A API HTTP permanece na versão v1. A camada Payments acrescenta reserva transaccional, controlo da transição de estados, histórico e entrega de eventos. O cliente HTTP directo continua disponível sem persistência.

## Antes da actualização

1. Pare os processos da versão antiga, bloqueie novos pagamentos e faça uma cópia protegida da base. Inventarie todos os âmbitos e as operações por esclarecer. Não execute 0.2 e 0.3 simultaneamente na mesma integração.
2. Prepare uma base vazia separada. Escolha SQLite local, PostgreSQL ou MySQL com InnoDB. Guarde no gestor de segredos uma chave aleatória de 32 bytes em hexadecimal, por exemplo gerada com `openssl rand -hex 32`. Nunca use o token do provedor como chave de armazenamento.
3. Defina UP4PAY_STORAGE_KEY, UP4PAY_SCOPE, UP4PAY_TOKEN, UP4PAY_BASE_URL e UP4PAY_DB. O âmbito deve identificar uma única aplicação, comerciante e ambiente. Para importar a versão 0.2 mantenha exactamente o âmbito antigo. Use o endereço completo da API, terminando em /api/v1.
4. Para cada âmbito da versão 0.2, configure UP4PAY_LEGACY_DB com o caminho do ficheiro de origem e UP4PAY_DB com o destino. Instale o pacote Python 0.3.3 com o driver necessário e execute `python -m up4pay_migrate`. O utilitário offline serve também para os ficheiros SQLite 0.2 de PHP e Node.js. Não é exigido Python para o funcionamento normal destes dois clientes.
5. Compare as contagens, confirme o estado das encomendas e teste a leitura com find. A importação não reproduz confirmações antigas. As chaves antigas ficam reservadas e devem ser consultadas por find. Um POST com a mesma chave antiga é recusado. Referências vazias e conflitos interrompem a importação do âmbito. Investigue antes de continuar.
6. Após a criação das tabelas, o administrador deve aplicar [PostgreSQL 16](audit/postgresql.sql) ou [MySQL 8.4](audit/mysql.sql) para bloquear alterações e remoções no histórico. O SQLite instala os gatilhos automaticamente. Separe as permissões de administração e de operação, restrinja DDL e TRUNCATE e exporte o histórico para um arquivo externo protegido. Um administrador com controlo da base pode contornar gatilhos. Os SDKs executam CREATE TABLE IF NOT EXISTS no arranque, portanto valide as permissões de inicialização.
7. Inicie o processo de reconciliação e o consumidor da fila antes de reabrir o checkout. Em caso de rollback após novas cobranças, reconcilie primeiro as operações posteriores à migração. Restaurar um snapshot antigo sem esta verificação pode causar um segundo débito.

## Como funciona a reserva

Uma transacção curta por âmbito bloqueia o registo de coordenação (BEGIN IMMEDIATE em SQLite e SELECT FOR UPDATE nos servidores). Grava RESERVED e DISPATCHING antes do POST. As chamadas externas decorrem fora do bloqueio. Uma tentativa interrompida sem referência aguarda revisão, mesmo se o processo tiver parado antes de transmitir o pedido. A mesma chave não dispara outro POST.

O histórico up4pay_events regista fases, sequência e instantes. As consultas têm uma reserva temporária de 120 segundos. Uma resposta tardia com uma reserva expirada e substituída não pode alterar a cobrança. As consultas automáticas têm espera crescente e terminam em MANUAL_REVIEW após 20 tentativas pendentes. Uma recusa explícita HTTP 400 com erro.codigo igual a recusado é classificada como falha. Outros erros de comunicação não provam ausência de débito. 

As respostas contraditórias e a indicação explícita verificacao_manual geram MANUAL_REVIEW imediato, sem evento de sucesso. Uma confirmação anterior fica no histórico. Exija phase=CONFIRMED e status=confirmed no evento e no registo actual antes de entregar. A fila assinala revisão com status=pending. Depois de investigar, use refresh para consultar a referência sem repetir o POST.

Para pendências, proxima_consulta_em tem prioridade quando indica uma data futura com fuso horário. Sem data válida, o intervalo começa em 30 segundos e aumenta até uma hora. O processo deve correr continuamente. Após 20 consultas pendentes ou sem referência, exige revisão manual.

UP4PAY_REVERSAL_WINDOW_SECONDS define quantos segundos acompanhar reversões desde a primeira confirmação local. A omissão é 86400 (24 horas). Zero desactiva o acompanhamento para novas confirmações. O processo verifica de hora a hora e no fim da janela, respeitando a data mínima indicada pelo provedor. Uma reversão posterior à janela requer refresh. As cobranças já confirmadas na 0.3.1 não são reagendadas automaticamente. Para iniciar o acompanhamento de uma operação antiga, consulte-a com refresh.

A inicialização cria os índices up4pay_records_due e up4pay_events_history nas tabelas novas e existentes. Garanta permissão de criação no primeiro arranque e planeie a operação para tabelas grandes. As três suítes utilizam contracts/payment-cases.json. Execute-as a partir da distribuição completa.

## Entrega de serviço

A alteração do estado e a inserção em up4pay_outbox são atómicas. A aplicação é responsável pela autorização e pelo preço e deve correr o consumidor da fila. O exemplo em pseudocódigo assume uma restrição única para o evento e outra para cada entrega da encomenda.

```text
evento = payments.nextEvent()
se existir evento:
    actual = payments.find(evento.idem)
    iniciar transacção da aplicação
        se registar_evento_unico(evento.id):
            se evento.status == confirmed e actual.status == confirmed e evento.phase == CONFIRMED e actual.phase == CONFIRMED:
                validar encomenda, montante, moeda e titular
                entregar_uma_vez(evento.merchant_ref)
            se evento.status == reversed:
                registar_reversao(evento)
            se evento.phase == MANUAL_REVIEW:
                abrir_alerta(evento)
    confirmar transacção da aplicação
    payments.ack(evento.id)
```

Se o consumidor parar antes de ack, o mesmo evento volta a ser apresentado. Para efeitos externos, propague uma chave de idempotência. Monitorize a idade do evento mais antigo, falhas do processo e revisões manuais. Um evento por confirmar impede o avanço da fila do respectivo âmbito.

## Protecção, rotação e retenção

Os registos e eventos de entrega usam AES-256-GCM com nonce aleatório e dados associados ao âmbito e identificador. Os índices de pagamento usam HMAC-SHA256. Os tempos, fases, sequência e índices pseudonimizados são visíveis na base. Proteja o disco, a rede e os backups. Nunca escreva os registos completos em logs. Use redactPhone ou redact_phone conforme o guia da linguagem para remover telefones de pagamentos falhados ou revertidos após o prazo definido pela aplicação.

Para rodar a chave da base, suspenda os processos e faça backup. Defina UP4PAY_NEXT_STORAGE_KEY e UP4PAY_NEXT_DB com a nova chave e uma base distinta vazia. Execute `python -m up4pay_rotate` para cada âmbito com o ambiente actual. Verifique as contagens, o histórico e os eventos pendentes. Só depois altere a configuração de todos os processos para a nova base e chave. A origem permanece intacta. Retenha as chaves antigas apenas enquanto necessárias para recuperação.

## Validação e limites

A matriz local usa SQLite, PostgreSQL 16 e MySQL 8.4 com respostas simuladas em Python, Node.js e PHP. Migração e rotação foram testadas com SQLite. Teste com a sua versão de servidor e numa cópia antes de utilizar dados reais. O contrato fornecido não especifica assinatura de webhooks nem consulta directa por chave de idempotência. Não aceite uma notificação externa como prova de pagamento. Use a consulta autenticada. Falta validação integral com o provedor e os fluxos reais de entrega.

## Publicação

Distribuições experimentais independentes do LineUp. Cada directório pode ser extraído para um repositório próprio.

- [Python](python/README.md) — após validar o nome no PyPI, executar `python -m build`, `python -m twine check dist/*` e `python -m twine upload dist/*` numa pasta de distribuição limpa.
- [Node.js](node/README.md) — confirmar acesso ao âmbito @up4pay, executar `npm test`, `npm pack --dry-run` e `npm publish --access public`.
- [PHP](php/README.md) — validar com `composer validate`, testar com PHP e publicar o repositório do cliente com uma tag v0.3.3 no Packagist.

Antes de publicar, confirmar a titularidade dos nomes e testar cada pacote instalado contra a sandbox. Os exemplos usam dados fictícios. Os clientes devolvem o JSON da API e não guardam transacções localmente.
