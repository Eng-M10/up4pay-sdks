# Up4Pay • contrato dos SDKs

Use [openapi.yaml](openapi.yaml) como entrada do gerador. O servidor é a raiz HTTPS da sandbox. Os caminhos já incluem /api/v1. O [original](openapi.upstream.yaml) inclui o portal e fica guardado apenas para comparação.

| Operação | Entrada | Resultado |
|---|---|---|
| createCharge | msisdn, valor em texto, idempotency_key e campos opcionais | Cobranca, HTTP 201 ou 200 na repetição |
| getCharge | referencia emitida pela Up4Pay | CobrancaDetalhe |
| listCharges | desde, estado e limite opcionais | ChargePage |
| listUnresolvedCharges | Nenhuma | ChargePage |
| listMethods | Nenhuma | PaymentMethods |

## Exemplo TypeScript no servidor

```ts
import { ChargesService, MethodsService, OpenAPI } from './generated/typescript-v1';

async function consultar(token: string, referencia: string) {
  OpenAPI.TOKEN = token; // chave_publica:segredo, sem Bearer
  const { metodos } = await MethodsService.listMethods();
  const pagamento = await ChargesService.getCharge({ referencia });
  return { metodos, pagamento };
}
```

Esta configuração global serve apenas para um processo com uma única credencial. Para múltiplos comerciantes, gere instâncias isoladas com a opção --name Up4PayClient e configure o token por instância.

## Camada de integração

O contrato gera transporte e modelos. Implemente no consumidor as garantias de negócio que o SDK Django oferece através da base de dados, transacções e sinais.

1. Antes de enviar, persista a autorização, o valor, a moeda, a referência comercial e uma chave única por tentativa. Mantenha a chave e os dados em repetições.
2. Use um cliente HTTP com limite de tempo, sem redireccionamentos nem repetição automática do POST. O exemplo gerado precisa destas políticas antes de produção. Preserve o estado HTTP e não registe credenciais nem dados pessoais.
3. Guarde a referencia da resposta. Use getCharge para reconciliar. Sem referência, verifique listCharges e os registos locais antes de decidir repetir. Nunca crie outra chave para contornar um timeout.
4. CRIADO, PENDENTE, AMBIGUO, um estado desconhecido ou uma resposta ilegível não autorizam entrega. Consulte listUnresolvedCharges para acompanhar casos ambíguos.
5. Ao receber CONFIRMADO, confira referência, valor e moeda. Aplique a entrega uma única vez em transacção. Registe FALHADO e EXPIRADO como falha e trate REVERTIDO separadamente.

## Diferenças em relação ao original

O perfil selecciona apenas JSON nas operações públicas v1 e acrescenta autenticação Bearer, nomes de operações e descrições de erro. O corpo dos erros é aberto. O envelope metodos segue a validação do SDK Django. Os atributos de cada método permanecem flexíveis. Estes complementos não estão totalmente especificados na fonte.

O modelo Confirmacao descreve os campos de diagnóstico, de agendamento e de revisão manual. O canal é opcional. Omita-o em vez de enviar texto vazio. Os montantes de entrada usam um formato decimal positivo mais restrito. O mapeamento x-sdk-status documenta a política Django. Geradores podem ignorar extensões, expressões regulares e limites. Valide também no cliente. Os clientes 0.3.2 expõem as cinco operações. A classe Payments adiciona SQLite, PostgreSQL, MySQL e reconciliação por processo separado. Consulte o README de cada linguagem.

## Reconstrução

Compare a nova versão de https://up4pay-test.updigital.co.mz/api/schema/ com openapi.upstream.yaml antes de substituir a cópia de origem. Execute na pasta deste guia com Python, PyYAML, Node.js e npm disponíveis.

```sh
python build_openapi.py
npx --yes openapi-typescript-codegen@0.29.0 --input openapi.yaml --output generated/typescript-v1 --client fetch --useOptions --useUnionTypes
```

Para outros geradores, use o mesmo openapi.yaml e preserve os nomes JSON. Confirme os modelos e teste as respostas simuladas e a sandbox antes da publicação.
