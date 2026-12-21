import unittest
from unittest.mock import patch

import requests

from up4pay_client import Up4Pay, Up4PayError


class ClientTests(unittest.TestCase):
    @patch("up4pay_client.requests.request")
    def test_flow(self, send):
        api = Up4Pay("Bearer teste")
        send.return_value.status_code = 201
        send.return_value.json.return_value = {"referencia": "abc", "ambiente": "SANDBOX"}
        data = dict(canal="EMOLA", msisdn="+258 860000001", valor="1.00", idempotency_key="abc")
        result = api.create_charge(**data)
        self.assertEqual(send.call_args.kwargs["json"]["msisdn"], "860000001")
        self.assertEqual(send.call_args.kwargs["json"]["idempotency_key"], "abc")
        self.assertFalse(send.call_args.kwargs["allow_redirects"])
        self.assertEqual(send.call_args.kwargs["headers"]["Authorization"], "Bearer teste")
        api.get_charge(result["referencia"])
        self.assertTrue(send.call_args.args[1].endswith("/cobrancas/abc/"))
        self.assertIsNone(send.call_args.kwargs["json"])
        for invalid in ({"valor": "1.001"}, {"idempotency_key": ""}):
            with self.assertRaises(ValueError):
                api.create_charge(**(data | invalid))
        send.return_value.json.return_value = {"ambiente": "PRODUCAO"}
        with self.assertRaises(Up4PayError):
            api.get_charge("abc")
        send.return_value.status_code = 503
        with self.assertRaises(Up4PayError) as error:
            api.methods()
        self.assertEqual(error.exception.status, 503)
        send.side_effect = requests.Timeout()
        with self.assertRaises(Up4PayError):
            api.create_charge(**data)
        self.assertEqual(send.call_count, 5)
