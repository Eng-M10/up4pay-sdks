/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ChargePage } from '../models/ChargePage';
import type { Cobranca } from '../models/Cobranca';
import type { CobrancaDetalhe } from '../models/CobrancaDetalhe';
import type { CriarCobranca } from '../models/CriarCobranca';
import type { EstadoEnum } from '../models/EstadoEnum';
import type { CancelablePromise } from '../core/CancelablePromise';
import { OpenAPI } from '../core/OpenAPI';
import { request as __request } from '../core/request';
export class ChargesService {
    /**
     * Listar cobranças
     * @returns ChargePage Listar cobranças — resposta do provedor.
     * @throws ApiError
     */
    public static listCharges({
        desde,
        estado,
        limite = 50,
    }: {
        /**
         * Data ISO, inclusive.
         */
        desde?: string,
        /**
         * Filtrar por estado.
         */
        estado?: EstadoEnum,
        /**
         * Máximo 200 (omissão: 50).
         */
        limite?: number,
    }): CancelablePromise<ChargePage> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/cobrancas/',
            query: {
                'desde': desde,
                'estado': estado,
                'limite': limite,
            },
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
    /**
     * Criar uma cobrança
     * Pede dinheiro a um número. O canal (M-Pesa, e-Mola, mKesh) é deduzido do prefixo — não precisa de o indicar.
     *
     * A `idempotency_key` é sua e obrigatória: repetir o pedido com a mesma chave devolve a mesma cobrança, sem cobrar outra vez. Use-a sempre que repetir por timeout.
     * @returns Cobranca Cobrança existente para a mesma chave de idempotência.
     * @throws ApiError
     */
    public static createCharge({
        requestBody,
    }: {
        requestBody: CriarCobranca,
    }): CancelablePromise<Cobranca> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/cobrancas/',
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                400: `Pedido inválido. Verifique os campos e a resposta antes de decidir se houve recusa.`,
                401: `Verifique as credenciais e o ambiente.`,
                403: `Verifique as permissões da credencial.`,
                409: `Conflito. Confira a chave e os dados da tentativa original.`,
                429: `Limite de pedidos. Respeite Retry-After quando fornecido.`,
                500: `Erro interno. Preserve a tentativa e reconcilie antes de repetir.`,
                502: `Resposta inválida do serviço a montante. O débito é incerto.`,
                503: `Serviço indisponível. Reconcilie a tentativa.`,
                504: `Tempo de espera excedido. O débito é incerto.`,
            },
        });
    }
    /**
     * Consultar a referência devolvida pela Up4Pay
     * Devolve o que sabemos. Se a cobrança ainda estiver por fechar, perguntamos à operadora antes de responder — por isso esta chamada pode demorar alguns segundos.
     *
     * Atenção ao estado `AMBIGUO`: quer dizer que **pode** ter havido débito. Não entregue o produto nem devolva dinheiro; volte a consultar.
     * @returns CobrancaDetalhe Consultar a referência devolvida pela Up4Pay — resposta do provedor.
     * @throws ApiError
     */
    public static getCharge({
        referencia,
    }: {
        /**
         * Use referencia da resposta, não referencia_do_cliente ou referencia_do_provedor.
         */
        referencia: string,
    }): CancelablePromise<CobrancaDetalhe> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/cobrancas/{referencia}/',
            path: {
                'referencia': referencia,
            },
            errors: {
                400: `Pedido inválido. Verifique os campos e a resposta antes de decidir se houve recusa.`,
                401: `Verifique as credenciais e o ambiente.`,
                403: `Verifique as permissões da credencial.`,
                404: `Recurso não encontrado. Verifique a referência e o ambiente.`,
                429: `Limite de pedidos. Respeite Retry-After quando fornecido.`,
                500: `Erro interno. Preserve a tentativa e reconcilie antes de repetir.`,
                502: `Resposta inválida do serviço a montante. O débito é incerto.`,
                503: `Serviço indisponível. Reconcilie a tentativa.`,
                504: `Tempo de espera excedido. O débito é incerto.`,
            },
        });
    }
    /**
     * Listar cobranças por esclarecer
     * Pode ter ocorrido débito. Consulte cada referência antes de iniciar outra tentativa.
     * @returns ChargePage Listar cobranças por esclarecer — resposta do provedor.
     * @throws ApiError
     */
    public static listUnresolvedCharges(): CancelablePromise<ChargePage> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/cobrancas/por-esclarecer/',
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
