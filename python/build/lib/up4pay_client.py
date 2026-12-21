import re
import hashlib
from urllib.parse import urlencode
from urllib.parse import urlsplit

import requests


class Up4PayError(Exception):
    def __init__(self, status=None):
        self.status = status
        super().__init__(f"Up4Pay HTTP {status}" if status else "Resposta inconclusiva")


class ChargeRejected(Up4PayError):
    pass


class Up4Pay:
    def __init__(self, token, base_url="https://up4pay-test.updigital.co.mz/api/v1"):
        url = urlsplit(base_url)
        if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment:
            raise ValueError("URL HTTPS inválido")
        self._environment = "SANDBOX" if url.hostname == "up4pay-test.updigital.co.mz" else "PRODUCAO"
        self._url = base_url.rstrip("/")
        self._token = re.sub(r"(?i)^Bearer +", "", token.strip())
        if not self._token or re.search(r"\s", self._token):
            raise ValueError("Token inválido")

    @property
    def storage_identity(self):
        parts = self._token.split(":", 1)
        return self._url + "|" + (parts[0] if len(parts) == 2 else hashlib.sha256(self._token.encode()).hexdigest())

    def _request(self, path, data=None):
        try:
            response = requests.request(
                "GET" if data is None else "POST", self._url + path,
                headers={"Authorization": "Bearer " + self._token, "Accept": "application/json"},
                json=data, timeout=30, allow_redirects=False,
            )
            if data is not None and response.status_code == 400:
                details = response.json()
                if isinstance(details, dict):
                    error = details.get("erro")
                    if isinstance(error, dict) and error.get("codigo") == "recusado":
                        raise ChargeRejected(400)
            if not 200 <= response.status_code < 300:
                raise Up4PayError(response.status_code)
            result = response.json()
        except (requests.RequestException, ValueError):
            raise Up4PayError() from None
        expected = list if path.startswith("/cobrancas/?") or path == "/cobrancas/por-esclarecer/" else dict
        if expected is list and isinstance(result, dict):
            result = result.get("resultados")
        if not isinstance(result, expected) or (path == "/metodos/" and not isinstance(result.get("metodos"), list)):
            raise Up4PayError()
        if expected is dict and path.startswith("/cobrancas/"):
            if (data is None or "ambiente" in result) and result.get("ambiente") != self._environment:
                raise Up4PayError()
        return result

    def methods(self):
        return self._request("/metodos/")

    list_methods = methods

    def list_charges(self, *, desde=None, estado=None, limite=50):
        if not 1 <= limite <= 200:
            raise ValueError("Limite inválido")
        params = dict(desde=desde, estado=estado, limite=limite)
        return self._request("/cobrancas/?" + urlencode({k: v for k, v in params.items() if v is not None}))

    def list_unresolved_charges(self):
        return self._request("/cobrancas/por-esclarecer/")

    def get_charge(self, reference):
        if reference in (".", "..", "por-esclarecer") or not re.fullmatch(r"[a-zA-Z0-9._-]+", reference):
            raise ValueError("Referência inválida")
        return self._request(f"/cobrancas/{reference}/")

    def create_charge(self, **kwargs):
        return self._request("/cobrancas/", prepare_charge(**kwargs))


def prepare_charge(*, canal=None, msisdn, valor, idempotency_key,
                  referencia="", descricao="Pagamento", metadata=None):
    phone = re.sub(r"^258", "", re.sub(r"[\s()+-]", "", msisdn))
    if canal not in (None, "MPESA", "EMOLA", "MKESH", "CARTAO") or not re.fullmatch(r"8[2-8][0-9]{7}", phone):
        raise ValueError("Canal ou telefone inválido")
    if not re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,2})?", valor) or not re.search("[1-9]", valor):
        raise ValueError("Valor inválido")
    if len(idempotency_key) > 128 or not idempotency_key.strip() or len(referencia) > 80 or len(descricao) > 160:
        raise ValueError("Dados de cobrança inválidos")
    data = dict(canal=canal, msisdn=phone, valor=valor, idempotency_key=idempotency_key,
                referencia=referencia, descricao=descricao)
    if metadata is not None and not isinstance(metadata, dict):
        raise ValueError("Metadata inválida")
    if metadata is not None:
        data["metadata"] = metadata
    if canal is None:
        del data["canal"]
    return data
