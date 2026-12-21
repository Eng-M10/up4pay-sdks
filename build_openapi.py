"""Generate the SDK profile from the unmodified Up4Pay schema. Requires PyYAML."""
from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parent
source = yaml.safe_load((ROOT / "openapi.upstream.yaml").read_text(encoding="utf8"))
schemas = source["components"]["schemas"]
models = {k: schemas[k] for k in (
    "CriarCobranca", "Cobranca", "CobrancaDetalhe", "EstadoEnum", "CanalEnum", "AmbienteEnum"
)}
paths = {p: ops for p, ops in source["paths"].items() if p.startswith("/api/v1/")}
operations = {
    "v1_cobrancas_create": ("createCharge", "Charges", "Criar uma cobrança"),
    "v1_cobrancas_list": ("listCharges", "Charges", "Listar cobranças"),
    "v1_cobrancas_retrieve": ("getCharge", "Charges", "Consultar a referência devolvida pela Up4Pay"),
    "v1_cobrancas_por_esclarecer_list": ("listUnresolvedCharges", "Charges", "Listar cobranças por esclarecer"),
    "v1_metodos_retrieve": ("listMethods", "Methods", "Listar meios de pagamento"),
}
errors = {
    "400": "Pedido inválido. Verifique os campos e a resposta antes de decidir se houve recusa.",
    "401": "Verifique as credenciais e o ambiente.",
    "403": "Verifique as permissões da credencial.",
    "404": "Recurso não encontrado. Verifique a referência e o ambiente.",
    "409": "Conflito. Confira a chave e os dados da tentativa original.",
    "429": "Limite de pedidos. Respeite Retry-After quando fornecido.",
    "500": "Erro interno. Preserve a tentativa e reconcilie antes de repetir.",
    "502": "Resposta inválida do serviço a montante. O débito é incerto.",
    "503": "Serviço indisponível. Reconcilie a tentativa.",
    "504": "Tempo de espera excedido. O débito é incerto.",
}
doc = {
    "openapi": source["openapi"],
    "info": {
        "title": "Up4Pay • SDKs de pagamentos",
        "version": source["info"]["version"],
        "description": (
            "Perfil JSON para clientes de servidor. Use a credencial do ambiente sem o prefixo Bearer "
            "ao configurar o cliente gerado. Mantenha os segredos no servidor. "
            "Os erros são orientações de integração e o seu formato pode variar. "
            "HTTP 200 ou 201 não confirma débito. Verifique estado, referência, valor e moeda. "
            "Guarde a chave antes do envio. Em caso de timeout, preserve os dados e a chave original. "
            "Não siga redireccionamentos nem repita cobranças automaticamente."
        ),
        "x-sdk-profile": "1.1.0",
    },
    "externalDocs": {"url": "https://up4pay-test.updigital.co.mz/api/schema/"},
    "servers": [{"url": "https://up4pay-test.updigital.co.mz", "description": "Sandbox"}],
    "security": [{"Up4PayBearer": []}],
    "tags": [{"name": "Charges", "description": "Cobranças e reconciliação"},
             {"name": "Methods", "description": "Meios de pagamento disponíveis"}],
    "paths": paths,
    "components": {
        "securitySchemes": {"Up4PayBearer": {
            "type": "http", "scheme": "bearer", "bearerFormat": "chave_publica:segredo",
            "description": "Credencial privada da API Up4Pay. O JWT do portal não é válido aqui."
        }},
        "schemas": models,
        "responses": {f"Error{code}": {
            "description": message,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Up4PayErrorBody"}}}
        } for code, message in errors.items()},
    },
}
models["Up4PayErrorBody"] = {
    "type": "object", "additionalProperties": True,
    "description": "Objecto de erro aberto. Preserve o código HTTP mesmo sem JSON válido.",
}
models["PaymentMethods"] = {
    "type": "object", "required": ["metodos"],
    "description": "Envelope observado pelo SDK Django. Os atributos de cada método podem variar.",
    "properties": {"metodos": {"type": "array", "items": {"$ref": "#/components/schemas/PaymentMethod"}}},
    "additionalProperties": True,
}
models["PaymentMethod"] = {
    "type": "object", "properties": {"codigo": {"type": "string", "example": "MPESA"}},
    "additionalProperties": True,
}
request = models["CriarCobranca"]
request["description"] = "Cobrança de carteira móvel. Omita canal para o provedor deduzir a carteira."
fields = request["properties"]
fields["canal"] = {"$ref": "#/components/schemas/CanalEnum"}
fields["idempotency_key"].update(minLength=1, pattern=r"\S")
fields["msisdn"].update(minLength=1, example="840000001")
fields["valor"] = {
    "type": "string", "pattern": r"^(?:[1-9][0-9]{0,9}(?:\.[0-9]{1,2})?|0\.(?:[1-9][0-9]?|0[1-9]))$",
    "description": "Montante positivo em MZN. Envie texto decimal sem arredondar ou converter em float.",
    "example": "500.00",
}
for model in ("Cobranca", "CobrancaDetalhe"):
    props = models[model]["properties"]
    props["referencia"]["description"] = "Referência Up4Pay para getCharge. Guarde-a junto à chave de idempotência."
    for key in ("valor", "liquido", "comissao_valor"):
        props[key].pop("format", None)
        props[key]["description"] = "Decimal em texto. Preserve a precisão."
    for key, prop in list(props.items()):
        if "allOf" in prop:
            props[key] = prop["allOf"][0]
models["EstadoEnum"]["x-sdk-status"] = {
    "CRIADO": "pending", "PENDENTE": "pending", "AMBIGUO": "pending",
    "CONFIRMADO": "confirmed", "FALHADO": "failed", "EXPIRADO": "failed", "REVERTIDO": "reversed",
}
assert set(models["EstadoEnum"]["enum"]) == set(models["EstadoEnum"]["x-sdk-status"])
models["Confirmacao"] = {
    "type": "object",
    "properties": {
        "confirmada": {"type": "boolean"},
        "motivo": {"type": "string"},
        "codigo_operadora": {"type": "string", "nullable": True},
        "http_status": {"type": "integer", "nullable": True},
        "ultima_consulta_em": {"type": "string", "format": "date-time", "nullable": True},
        "proxima_consulta_em": {"type": "string", "format": "date-time", "nullable": True},
        "verificacao_manual": {"type": "boolean"},
    },
}
models["CobrancaDetalhe"]["properties"]["confirmacao"] = {"$ref": "#/components/schemas/Confirmacao"}
models["ChargePage"] = {
    "type": "object", "required": ["total", "resultados"],
    "properties": {"total": {"type": "integer"}, "resultados": {
        "type": "array", "items": {"$ref": "#/components/schemas/Cobranca"}}},
}
seen = set()
for path, methods in paths.items():
    for method, op in methods.items():
        original = op["operationId"]
        name, tag, summary = operations[original]
        seen.add(original)
        op.update(operationId=name, tags=[tag], summary=summary)
        responses = op["responses"]
        responses["200"]["description"] = summary + " — resposta do provedor."
        if name == "createCharge":
            example = {"msisdn": "840000001", "valor": "500.00", "idempotency_key": "pedido-42-tentativa-1",
                       "referencia": "pedido-42", "descricao": "Pagamento do pedido 42"}
            content = op["requestBody"]["content"]["application/json"]
            content["example"] = example
            op["requestBody"]["content"] = {"application/json": content}
            responses["200"]["description"] = "Cobrança existente para a mesma chave de idempotência."
            responses["201"]["description"] = "Cobrança criada. A confirmação pode ser assíncrona."
        elif name == "listCharges":
            for param in op["parameters"]:
                if param["name"] == "limite":
                    param["schema"].update(default=50, maximum=200)
                if param["name"] == "estado":
                    param["schema"] = {"$ref": "#/components/schemas/EstadoEnum"}
        elif name == "getCharge":
            op["parameters"][0]["description"] = "Use referencia da resposta, não referencia_do_cliente ou referencia_do_provedor."
        elif name == "listUnresolvedCharges":
            op["description"] = "Pode ter ocorrido débito. Consulte cada referência antes de iniciar outra tentativa."
        elif name == "listMethods":
            responses["200"]["content"] = {"application/json": {"schema": {"$ref": "#/components/schemas/PaymentMethods"}}}
        if name in ("listCharges", "listUnresolvedCharges"):
            responses["200"]["content"]["application/json"]["schema"] = {"$ref": "#/components/schemas/ChargePage"}
        for code in errors:
            if code in ("404", "409") and name != {"404": "getCharge", "409": "createCharge"}[code]:
                continue
            responses.setdefault(code, {"$ref": f"#/components/responses/Error{code}"})
assert seen == operations.keys()
text = yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=100)
for ref in re.findall(r"#/components/(\w+)/(\w+)", text):
    assert ref[1] in doc["components"][ref[0]], ref
(ROOT / "openapi.yaml").write_text(text, encoding="utf8")
