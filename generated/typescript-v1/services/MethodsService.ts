/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { PaymentMethods } from '../models/PaymentMethods';
import type { CancelablePromise } from '../core/CancelablePromise';
import { OpenAPI } from '../core/OpenAPI';
import { request as __request } from '../core/request';
export class MethodsService {
    /**
     * Listar meios de pagamento
     * Cada método traz código, nome, operadora, prefixos, se está activo, e o logotipo quando existir. O `codigo` é o que se pode enviar como `canal` numa cobrança — e, se contradisser o prefixo do número, a cobrança é recusada em vez de ir para a carteira errada.
     * @returns PaymentMethods Listar meios de pagamento — resposta do provedor.
     * @throws ApiError
     */
    public static listMethods(): CancelablePromise<PaymentMethods> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/metodos/',
            errors: {
                400: `Pedido inválido. Verifique os campos e a resposta antes de decidir se houve recusa.`,
                401: `Verifique as credenciais e o ambiente.`,
                403: `Verifique as permissões da credencial.`,
                429: `Limite de pedidos. Respeite Retry-After quando fornecido.`,
                500: `Erro interno. Preserve a tentativa e reconcilie antes de repetir.`,
                502: `Resposta inválida do serviço a montante. O débito é incerto.`,
                503: `Serviço indisponível. Reconcilie a tentativa.`,
                504: `Tempo de espera excedido. O débito é incerto.`,
            },
        });
    }
}
