/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CanalEnum } from './CanalEnum';
/**
 * Cobrança de carteira móvel. Omita canal para o provedor deduzir a carteira.
 */
export type CriarCobranca = {
    canal?: CanalEnum;
    /**
     * Número de quem paga. Com ou sem 258, tanto faz.
     */
    msisdn: string;
    /**
     * Montante positivo em MZN. Envie texto decimal sem arredondar ou converter em float.
     */
    valor: string;
    /**
     * A sua chave para esta cobrança. Repetir o pedido com a mesma chave devolve a mesma cobrança, sem cobrar outra vez.
     */
    idempotency_key: string;
    /**
     * A sua referência, para reconciliar do seu lado.
     */
    referencia?: string;
    descricao?: string;
    metadata?: Record<string, any>;
};

